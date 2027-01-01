"""Select a model for each turn and account for concurrent calls in the Harbor process."""

import asyncio
import json
import os
import random
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from openai import APIConnectionError, AsyncOpenAI, InternalServerError, RateLimitError
from openai.types.chat import ChatCompletion

PUBLIC_TPM = {"v-flash": 80_000, "v-swift": 66_700, "v-pro": 53_300}


def available_models(default: str) -> dict[str, str]:
    names = [name.strip() for name in os.getenv("VNPTAI_MODELS", "").split(",") if name.strip()]
    models = {name.rsplit("/", 1)[-1]: name for name in names or [default]}
    return {key: value for key, value in models.items() if key in PUBLIC_TPM}


def estimated_tokens(messages: list[dict], tools: list[dict]) -> int:
    # Do not count base64 bytes as text. Images are resized to <= 1600 x 1600.
    chars = len(json.dumps(tools, ensure_ascii=False))
    image_tokens = 0
    for message in messages:
        if isinstance(message.get("content"), list):
            image_tokens += 2500
        else:
            chars += len(json.dumps(message, ensure_ascii=False))
    return chars // 2 + image_tokens + 250


@dataclass
class Budget:
    private: bool = False
    minute: int = -1
    calls: int = 0
    tokens: Counter = field(default_factory=Counter)
    blocked_until: float = 0

    def reset_if_needed(self, now: float) -> None:
        minute = int(now // 60)
        if self.minute != minute:
            self.minute = minute
            self.calls = 0
            self.tokens.clear()

    async def reserve(self, order: list[str], estimate: int) -> tuple[str, int]:
        # No await between the check and reservation. Harbor runs concurrent tasks
        # on the same event loop. A minute boundary wakes all waiting tasks.
        if not order:
            raise ValueError("Thiếu model VNPT được cấp trong VNPTAI_MODELS")
        if estimate > (300_000 if self.private else max(PUBLIC_TPM[key] for key in order)):
            raise ValueError("Cần thu gọn ngữ cảnh trước khi gọi model")
        while True:
            now = time.time()
            self.reset_if_needed(now)
            rpm, tpm = (30, 300_000) if self.private else (20, 200_000)
            if now >= self.blocked_until and self.calls < rpm and self.tokens.total() + estimate <= tpm:
                for model in order:
                    if self.private or self.tokens[model] + estimate <= PUBLIC_TPM[model]:
                        self.calls += 1
                        self.tokens[model] += estimate
                        return model, self.minute
            wake = self.blocked_until if now < self.blocked_until else (self.minute + 1) * 60
            await asyncio.sleep(max(0.1, wake - now) + random.uniform(0.1, 0.6))


PUBLIC_BUDGET = Budget()
Effort = Literal["off", "low", "medium"]


def generation_options(name: str, effort: Effort) -> dict[str, Any]:
    if effort == "off":
        return {"max_tokens": 4096}
    if name == "v-pro":
        return {"max_tokens": 8192, "reasoning_effort": effort}
    return {"max_tokens": 8192, "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}


async def complete(
    client: AsyncOpenAI,
    budget: Budget,
    models: dict[str, str],
    order: list[str],
    messages: list[dict],
    tools: list[dict],
    require_tool: bool,
    effort: Effort,
) -> tuple[ChatCompletion, str]:
    candidates = [name for name in order if name in models]
    for attempt in range(4):
        estimated = estimated_tokens(messages, tools) + (4096 if effort == "off" else 8192)
        name, minute = await budget.reserve(candidates, estimated)
        options = generation_options(name, effort)
        try:
            result = await client.chat.completions.create(
                model=models[name], messages=messages, tools=tools,
                tool_choice="required" if require_tool else "auto",
                parallel_tool_calls=False, stream=False, **options,
            )
        except RateLimitError as error:
            if attempt == 3:
                raise
            now = time.time()
            try:
                retry_after = float(error.response.headers.get("retry-after", "0"))
            except ValueError:
                retry_after = 0
            budget.blocked_until = max(budget.blocked_until, now + retry_after, (int(now // 60) + 1) * 60)
        except (APIConnectionError, InternalServerError):
            if attempt == 3:
                raise
            await asyncio.sleep(2 ** attempt)
        else:
            if result.usage and minute == budget.minute:
                budget.tokens[name] += result.usage.total_tokens - estimated
            return result, models[name]
        if minute == budget.minute:
            budget.tokens[name] -= estimated
        candidates = [other for other in candidates if other != name] + [name]
    raise RuntimeError("Gateway retries exhausted")
