"""Read every picture of a task once, many pictures per request and several requests at a time.

A request costs about ten seconds whatever its size, so reading pictures one per
turn is what used to exhaust the time limit."""

import asyncio
import json
import re
import shlex
import time
from collections import Counter

from .gateway import complete

SCRIPT = "/tmp/tai_lieu.py"
AREA = 11_000_000
ASK = """Có {n} ảnh theo thứ tự, mỗi ảnh có nhãn ngay trước nó. Chép NGUYÊN VĂN từng ảnh, không tóm tắt, không suy luận, không sửa lỗi của bản gốc.
Quy ước: giữ từng dòng, bảng thì các ô cách nhau bằng " | "; ô đánh dấu ghi ✓ hoặc ✗; chữ bị gạch ngang ghi [gạch]…[/gạch]; chữ hay số viết tay ghi [tay: …]; con dấu ghi [dấu: nội dung, màu]; chữ ký ghi [chữ ký: tên nếu có]; vùng bị che, nhòe hay không đọc nổi ghi [không đọc được], tuyệt đối không đoán. Số và mã chép từng ký tự. Ảnh chụp không có chữ thì tả ngắn.
Bắt đầu mỗi ảnh bằng đúng một dòng: === ẢNH k ==="""


def batches(shots):
    group, area = [], 0
    for shot in shots:
        size = max(shot["w"] * shot["h"], 200_000)
        if group and (area + size > AREA or len(group) >= 12):
            yield group
            group, area = [], 0
        group.append(shot)
        area += size
    if group:
        yield group


async def load(env, images):
    """data: URLs of files that tai_lieu.py rendered in the container."""
    result = await env.exec(shlex.join(["python3", SCRIPT, "show", json.dumps(images)]), timeout_sec=40)
    found = {}
    for line in (result.stdout or "").splitlines():
        if line.startswith("{"):
            item = json.loads(line)
            kind = "jpeg" if item["data"].startswith("/9j/") else "png"
            found[item["image"]] = f"data:image/{kind};base64,{item['data']}"
    return found


def marks(text):
    """Numbers, codes and check marks, the parts where a misreading changes the result."""
    tokens = re.findall(r"[A-Z]*[\d][\w./,:-]*\d|[✓✗]", text)
    return sorted(re.sub(r"[.,\s]", "", t) if re.fullmatch(r"[\d.,]+", t) else t for t in tokens)


def differences(first, second):
    a, b = marks(first), marks(second)
    only_a, only_b = list(a), []
    for token in b:
        if token in only_a:
            only_a.remove(token)
        else:
            only_b.append(token)
    return only_a[:8], only_b[:8]


def shared(records):
    """(lines repeated by most records, records without them). Labels, help texts and letterheads hide the few lines that differ."""
    def key(line):
        return re.sub(r'[\W_]+', ' ', line).casefold().strip()
    split = []
    for _, text in records:
        lines, seen = [], set()
        for line in text.splitlines():
            line = re.sub(r'^-+ trang (\d+) -+$', r'[tr.\1]', line.strip().strip('*').strip())
            # Page headings repeat inside one document too. Rows with digits or marks may be real duplicates.
            again = key(line) in seen and (len(line) > 30 and '|' not in line)
            if line and key(line + ('✓' if re.search('[✓✗]', line) else '')) and not again:
                lines.append(line)
            seen.add(key(line))
        split.append(lines)
    if len(records) < 4:
        return [], [(title, '\n'.join(lines)) for (title, _), lines in zip(records, split)]
    counts = Counter(k for lines in split for k in {key(l) for l in lines})
    # Keep short values such as a status or a check mark even when most records have them.
    def usual(line):
        few = 0.35 if len(line) > 30 else 0.7
        return counts[key(line)] >= max(3, len(records) * few) and ': ' not in line and not re.search(r'[✓✗]|gạch|dấu|\[tr', line)
    common = list({key(l): l for lines in split for l in lines if usual(l)}.values())
    return common, [(title, '\n'.join(l for l in lines if not usual(l))) for (title, _), lines in zip(records, split)]


class Reader:
    def __init__(self, env, client, budget, models):
        self.env, self.client, self.budget, self.models = env, client, budget, models
        self.gate = asyncio.Semaphore(5)
        self.calls = []

    async def ask(self, group, order):
        async with self.gate:
            began, timing = time.time(), {}
            pictures = await load(self.env, [s["image"] for s in group])
            loaded = time.time() - began
            group = [s for s in group if s["image"] in pictures]
            if not group:
                return {}
            content = [{"type": "text", "text": ASK.format(n=len(group))}]
            for number, shot in enumerate(group, 1):
                page = f" trang {shot['page']}/{shot['pages']}" if shot["pages"] > 1 else ""
                content += [{"type": "text", "text": f"ẢNH {number}: {shot['path'].rsplit('/', 1)[-1]}{page}"},
                            {"type": "image_url", "image_url": {"url": pictures[shot["image"]]}}]
            response, model = await complete(self.client, self.budget, self.models, order,
                                             [{"role": "user", "content": content}], None, False, "off", 7000, timing, limit=32)
        choice = response.choices[0]
        text = choice.message.content or ""
        self.calls.append({"model": model, "response_id": response.id, "images": [s["path"] + f"#{s['page']}" for s in group], "content": text, "load": round(loaded, 1), **timing,
                           "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
        parts = re.split(r"(?m)^\W*===\s*ẢNH\s*(\d+)\s*===\W*$", text)
        found = {}
        for number, body in zip(parts[1::2], parts[2::2]):
            if 1 <= int(number) <= len(group):
                found[group[int(number) - 1]["image"]] = body.strip()
        if len(group) == 1 and not found and text.strip():
            found[group[0]["image"]] = text.strip()
        if choice.finish_reason == "length" and found:
            found.popitem()
        return found

    async def read(self, shots, order, twice=None):
        """{image: transcript}. Pictures missing from an answer are asked again in smaller groups."""
        async def group_text(group, models, depth=0):
            try:
                found = await self.ask(group, models)
            except Exception:
                if depth >= 1:
                    return {}
                found = {}
            missing = [s for s in group if not found.get(s["image"])]
            if missing and depth < 2:
                half = max(1, len(missing) // 2)
                for extra in await asyncio.gather(*(group_text(missing[i:i + half], models, depth + 1) for i in range(0, len(missing), half))):
                    found.update(extra)
            return found

        # The three models read equally well. Spread the groups so that no single quota runs out.
        def turned(names, by):
            return names[by % len(names):] + names[:by % len(names)]
        jobs = [group_text(g, turned(order, i)) for i, g in enumerate(batches(shots))]
        again = [group_text(g, turned(twice, i)) for i, g in enumerate(batches(shots))] if twice else []
        # A held request must not eat the task. The second reading is a check only, so it gets a short extra time.
        running = [asyncio.create_task(job) for job in jobs + again]
        main, checks = running[:len(jobs)], running[len(jobs):]
        first, second = {}, {}
        try:
            if main:
                await asyncio.wait(main, timeout=110)
            if checks:
                await asyncio.wait(checks, timeout=12)
            for target, tasks in ((first, main), (second, checks)):
                for task in tasks:
                    if task.done() and not task.cancelled() and not task.exception():
                        target.update(task.result())
        finally:
            for task in running:
                task.cancel()
        for image, text in second.items():
            first.setdefault(image, text)
        for image, text in first.items():
            if second.get(image):
                mine, other = differences(text, second[image])
                if mine or other:
                    first[image] += ("\n[HAI LẦN ĐỌC KHÁC NHAU: lần 1 có " + (", ".join(mine) or "không") + "; lần 2 có " + (", ".join(other) or "không")
                                     + ". Nếu ảnh hưởng kết quả thì phóng to bằng view_images.]")
        return first
