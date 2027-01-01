"""Select a model for each turn and account for concurrent calls in the Harbor process."""

import asyncio
import base64
import json
import os
import random
import re
import struct
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal

from openai import APIConnectionError, APIStatusError, AsyncOpenAI, BadRequestError, InternalServerError, RateLimitError
from openai.types.chat import ChatCompletion

PATIENCE = 15
OUTAGE = 10  # seconds between two tries while the gateway refuses the key
PUBLIC_TPM = {"v-flash": 80_000, "v-swift": 66_700, "v-pro": 53_300}


def available_models(default: str) -> dict[str, str]:
    names = [name.strip() for name in os.getenv("VNPTAI_MODELS", "").split(",") if name.strip()]
    models = {name.rsplit("/", 1)[-1]: name for name in names or [default]}
    return {key: value for key, value in models.items() if key in PUBLIC_TPM}


def key_refused(error):
    """The gateway once called a valid key expired for some minutes. That says nothing about the question and passes by itself."""
    return isinstance(error, APIStatusError) and (error.status_code in (401, 403) or error.status_code == 400 and bool(re.search(r"\bkey\b.{0,40}(?:expired|invalid|not found|disabled|blocked)|(?:expired|invalid|unknown) (?:virtual |api )?key", str(error), re.I)))


def picture_tokens(url):
    try:
        head = base64.b64decode(url.split(",", 1)[1][:64])
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = struct.unpack(">II", head[16:24])
            return width * height // 1024 + 20
    except (IndexError, ValueError):
        pass
    return 2300


def estimated_tokens(messages: list[dict], tools: list[dict]) -> int:
    # Do not count base64 bytes as text. The models use about one token per 1024 pixels.
    chars = len(json.dumps(tools or [], ensure_ascii=False))
    image_tokens = 0
    for message in messages:
        if isinstance(message.get("content"), list):
            for part in message["content"]:
                if part["type"] == "text":
                    chars += len(part["text"])
                else:
                    image_tokens += picture_tokens(part["image_url"]["url"])
        else:
            chars += len(json.dumps(message, ensure_ascii=False))
    return int(chars / 2.6) + image_tokens + 250


@dataclass
class Budget:
    """Requests and tokens of the last 60 seconds. The gateway holds a request that exceeds the quota
    for up to a minute instead of refusing it, so staying below the limit is faster than being held."""
    private: bool = False
    used: deque = field(default_factory=deque)  # [time, model, tokens], one mutable entry per request
    blocked_until: float = 0
    # The gateway accepts at most five requests at the same time per private task.
    slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(5))

    def free_at(self, now, model, estimate):
        """Earliest time at which this request fits."""
        rpm, tpm = (30, 300_000) if self.private else (20, 200_000)
        own = tpm if self.private else PUBLIC_TPM[model]
        while self.used and self.used[0][0] <= now - 60:
            self.used.popleft()
        total, mine, count = sum(u[2] for u in self.used), sum(u[2] for u in self.used if u[1] == model), len(self.used)
        ready = now
        for started, name, tokens in self.used:
            if count < rpm and total + estimate <= tpm and mine + estimate <= own:
                break
            ready, count, total = started + 60.05, count - 1, total - tokens
            mine -= tokens if name == model else 0
        return max(ready, self.blocked_until)

    def wait(self, messages, tools, model):
        """Seconds until this request fits into the quota of that model."""
        now = time.time()
        return self.free_at(now, model, estimated_tokens(messages, tools) + 1000) - now

    async def reserve(self, order: list[str], estimate: int) -> tuple[str, list]:
        # No await between the check and reservation. Harbor runs concurrent tasks on the same event loop.
        if not order:
            raise ValueError("Thiếu model VNPT được cấp trong VNPTAI_MODELS")
        if estimate > (300_000 if self.private else max(PUBLIC_TPM[key] for key in order)):
            raise ValueError("Cần thu gọn ngữ cảnh trước khi gọi model")
        while True:
            now = time.time()
            free = {model: self.free_at(now, model, estimate) for model in order if self.private or estimate <= PUBLIC_TPM[model]}
            for model, ready in free.items():
                if ready <= now:
                    entry = [now, model, estimate]
                    self.used.append(entry)
                    return model, entry
            await asyncio.sleep(min(5, max(0.1, min(free.values()) - now)) + random.uniform(0.05, 0.3))


PUBLIC_BUDGET = Budget(slots=asyncio.Semaphore(8))
Effort = Literal["off", "low", "medium"]


def generation_options(name: str, effort: Effort, output: int = 4096) -> dict[str, Any]:
    if effort == "off":
        return {"max_tokens": output}
    if name == "v-pro":
        return {"max_tokens": 8192, "reasoning_effort": effort}
    return {"max_tokens": 8192, "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}


def note(timing, name, started, error):
    """Refused attempts belong in the trace: a hidden retry looks like a slow model."""
    if timing is not None:
        headers = dict(getattr(getattr(error, "response", None), "headers", {}) or {})
        limits = {k: v for k, v in headers.items() if "limit" in k.lower() or k.lower() == "retry-after"}
        timing.setdefault("refused", []).append([name, round(time.time() - started, 1), type(error).__name__, str(error)[:300], limits])


async def complete(
    client: AsyncOpenAI,
    budget: Budget,
    models: dict[str, str],
    order: list[str],
    messages: list[dict],
    tools: list[dict] | None,
    require_tool: bool,
    effort: Effort,
    output: int = 4096,
    timing: dict | None = None,
    patience: float | None = None,
    limit: float | None = None,
) -> tuple[ChatCompletion, str]:
    """First good answer. The gateway sometimes leaves one request hanging for a minute, so after
    `patience` seconds the same question also goes to the next model and the slower one is dropped."""
    candidates = [name for name in order if name in models]
    patience = patience or (PATIENCE if effort == "off" else PATIENCE * 2)
    # Reserve a typical answer, not the maximum. Real usage corrects the count afterwards.
    estimated = estimated_tokens(messages, tools) + (1000 if effort == "off" else 3000)
    asked = time.time()
    begun: dict[asyncio.Task, float] = {}

    async def ask(names):
        name, entry = await budget.reserve(names, estimated)
        async with budget.slots:
            started = begun[asyncio.current_task()] = time.time()
            options = generation_options(name, effort, output)
            if tools:
                options |= {"tools": tools, "tool_choice": "required" if require_tool else "auto", "parallel_tool_calls": True}
            try:
                result = await client.chat.completions.create(model=models[name], messages=messages, stream=False, **options, **({"timeout": limit} if limit else {}))
            except Exception as error:
                if isinstance(error, (RateLimitError, BadRequestError)):
                    entry[2] = 0
                note(timing, name, started, error)
                if isinstance(error, RateLimitError):
                    now = time.time()
                    try:
                        retry_after = float(error.response.headers.get("retry-after", "0"))
                    except ValueError:
                        retry_after = 0
                    budget.blocked_until = max(budget.blocked_until, now + (retry_after or 15))
                raise
        if result.usage:
            entry[2] = result.usage.total_tokens
        return result, name, started

    running: set[asyncio.Task] = set()
    attempts = 0

    def launch():
        nonlocal attempts
        names = candidates[attempts % len(candidates):] + candidates[:attempts % len(candidates)] if candidates else []
        attempts += 1
        running.add(asyncio.create_task(ask(names)))

    launch()
    try:
        while True:
            done, _ = await asyncio.wait(running, timeout=0.5, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                running.discard(task)
                error = task.exception()
                if error is None:
                    result, name, started = task.result()
                    if timing is not None:
                        timing |= {"quota_wait": round(min(begun.values()) - asked, 1), "latency": round(time.time() - min(begun.values()), 1)}
                        if attempts > 1:
                            timing["attempts"] = attempts
                    return result, models[name]
                if key_refused(error) and time.time() - asked < 400:
                    # Nothing else can be done without the gateway. The deadline of the task ends the wait.
                    if not running:
                        await asyncio.sleep(OUTAGE)
                        attempts = 0
                        launch()
                    continue
                if not isinstance(error, (RateLimitError, APIConnectionError, InternalServerError)) or (attempts >= 4 and not running):
                    raise error
                if not running:
                    if isinstance(error, InternalServerError):
                        await asyncio.sleep(attempts)
                    launch()
            waiting = [begun[t] for t in running if t in begun]
            # A duplicate that would itself break the quota only makes the gateway hold both.
            fits = min((budget.free_at(time.time(), n, estimated) for n in candidates), default=0) <= time.time()
            if fits and attempts < 3 and len(waiting) == len(running) and time.time() - max(waiting) > patience:
                launch()
    finally:
        for task in running:
            task.cancel()
