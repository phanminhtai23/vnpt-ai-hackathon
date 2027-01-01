"""Read every picture of a task once, many pictures per request and several requests at a time.

A request costs about ten seconds whatever its size, so reading pictures one per
turn is what used to exhaust the time limit."""

import asyncio
import itertools
import json
import re
import shlex
import time
from collections import Counter

from .checks import readings
from .gateway import complete

SCRIPT = "/tmp/tai_lieu.py"
AREA = 11_000_000
ASK = """Có {n} ảnh theo thứ tự, mỗi ảnh có nhãn ngay trước nó. Chép NGUYÊN VĂN từng ảnh, không tóm tắt, không suy luận, không sửa lỗi của bản gốc.
Quy ước: giữ từng dòng, bảng thì các ô cách nhau bằng " | "; ô đánh dấu ghi ✓ hoặc ✗; chữ bị gạch ngang ghi [gạch]…[/gạch]; chữ hay số viết tay ghi [tay: …]; con dấu ghi [dấu: nội dung, màu]; chữ ký ghi [chữ ký: tên nếu có]; vùng bị che, nhòe hay không đọc nổi ghi [không đọc được], tuyệt đối không đoán. Số và mã chép từng ký tự. Ảnh chụp không có chữ thì tả ngắn.
Bắt đầu mỗi ảnh bằng đúng một dòng: === ẢNH k ==="""


CLOSE = """Đây là MỘT chứng từ, cắt thành {n} dải ngang phóng to từ trên xuống, có phần chồng nhau. Chép lại toàn văn, mỗi dòng in trên giấy một dòng, dòng nằm ở hai dải chỉ chép một lần, bảng thì các ô cách nhau bằng " | ".
Chữ viết tay hoặc mờ: đọc từng chữ cái, rồi chọn từ tiếng Việt có nghĩa hợp với cả câu: tên người và địa danh có thật, lý do thu chi thông thường. Dấu có thể thiếu hoặc lệch nét.
Chữ số: xét từng số một, so nét với các số khác trong cùng tờ giấy (4 và 9, 1 và 7, 5 và 8, 6 và 0). Số tiền bằng số phải khớp số tiền bằng chữ.
Chỗ bị che hay nhòe hẳn thì ghi [không đọc được], không đoán. Con dấu ghi [dấu: nội dung, màu]. Chỉ trả về phần chép."""


DIGITS = """Các ảnh là {n} dải ngang của cùng một chứng từ, từ trên xuống, có phần chồng nhau. Chỉ đọc CHỮ SỐ VIẾT TAY, bỏ qua số in sẵn.
Xét từng nét: 9 có vòng trên khép kín, 3 hở bên trái cả hai vòng, 8 có hai vòng kín, 5 có nét ngang trên và không có vòng kín nào, 4 hở trên hoặc có góc nhọn, 6 vòng kín ở dưới, 1 và 7 không có vòng.
Mỗi nhóm số một dòng, theo thứ tự từ trên xuống, từ trái sang, đúng dạng:
nhãn in đứng ngay trước nó | các chữ số viết liền
Ví dụ: Số | 0123. Không thêm lời nào khác, không ghi hai lần cùng một nhóm."""


def digits(text):
    """{printed label: digits} from one answer to DIGITS."""
    out = {}
    for line in text.splitlines():
        name, bar, value = re.sub(r"[*`]", "", line).replace(":", "|", 1 if "|" not in line else 0).partition("|")
        value = re.sub(r"[\s.,]|(?:đ|đồng|vnđ)$", "", value.split("(")[0].strip(), flags=re.I)
        name = re.sub(r"[\W_]+", " ", name).casefold().strip()
        if bar and name and re.fullmatch(r"\d{1,14}", value):
            out.setdefault(name, value)
    return out


def elected(readings):
    """One line with the digits most readings agree on, per label."""
    readings = [r for r in readings if r]
    if len(readings) < 2:
        return ""
    names = [n for r in readings for n in r]
    out = []
    for name in dict.fromkeys(names):
        counts = Counter(r[name] for r in readings if name in r)
        (value, most), *rest = counts.most_common()
        if sum(counts.values()) >= 2:
            tie = bool(rest) and rest[0][1] == most
            out.append(f"{name} = " + (" hay ".join(counts) + " (HÒA, xem lại bằng view_images)" if tie else f"{value} ({most}/{len(readings)}" + "".join(f", {n} lần đọc ra {v}" for v, n in rest) + ")"))
    return "; ".join(out)


def paper_numbers(text):
    """Numbers that stand right after the word `Số` in one reading of a paper."""
    return re.findall(r"(?m)(?:^|[^\w])Số\s*[:|]*\s*(?:\[tay:\s*)?(\d{3,8})(?![\d.,]*\d)", text)


def neighbours(readings):
    """{paper: (number, number of the paper next to it, all numbers read)}. readings = {paper: [transcripts]}. Papers of one pile carry
    consecutive numbers, so a number that only some readings have wins when it is the only one that fits the certain papers."""
    read = {paper: Counter(n for text in texts for n in set(paper_numbers(text))) for paper, texts in readings.items()}
    certain = {paper: next(iter(found)) for paper, found in read.items() if len(found) == 1}
    out = {}
    for paper, found in read.items():
        if len(found) < 2 or not certain:
            continue
        ranked = sorted((min((abs(int(number) - int(other)), other) for other in certain.values() if len(other) == len(number)), number)
                        for number in found if any(len(other) == len(number) for other in certain.values()))
        # Right next to a certain number while the other candidates are further away, and read at least half as often as they are.
        beside = len(ranked) > 1 and ranked[0][0][0] == 1 and ranked[1][0][0] >= 4 and found[ranked[0][1]] * 2 >= max(found.values())
        if ranked and 0 < ranked[0][0][0] <= 3 and (len(ranked) == 1 or ranked[1][0][0] >= 10 or beside):
            out[paper] = (ranked[0][1], ranked[0][0][1], list(found))
    return out


def votes(readings):
    """Lines on which the readings of one paper disagree, with how many of them have each number."""
    seen = [Counter(marks(text)) for text in readings]
    every = {token for counts in seen for token in counts}
    out = []
    for token in sorted(every):
        have = sum(token in counts for counts in seen)
        if have < len(readings) and len(token) > 1:
            out.append(f"{token}: {have}/{len(readings)}")
    return out[:16]


def hollow(text, name):
    """True for a "transcript" that only repeats the label of the picture. The page was not read."""
    rest = re.sub(re.escape(name), " ", text, flags=re.I)
    return bool(text.strip()) and name.lower() in text.lower() and not re.sub(r"(?i)\b(?:ảnh|trang|tr|page)\b|[\W\d_]", "", rest)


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


LETTERS = """Đọc ĐỀ rồi phân loại từng thư đến. Chưa làm gì khác.
Bước 1, "loai": liệt kê mọi LOẠI thư hoặc trường hợp mà ĐỀ nhắc tới, mỗi loại chép nguyên văn câu của đề và ghi "tra_loi":
- "co": đề bảo gửi thư trả lời cho loại này
- "tuy": đề bảo trả lời hay không tùy kết quả xử lý (ví dụ chỉ khi bị từ chối)
- "khong": đề chỉ nêu việc khác hoặc nói không làm gì với loại này. Đề nói "thư chỉ ... thì không ..." cũng là "khong".
Bước 2, "thu": với từng mã thư, chọn MỘT loại hợp nhất với mục đích chính của người viết, kèm "vi_sao" trích lời trong thư. Người viết hỏi đơn giá khác với người viết đặt hàng, khác với người viết xin tổng tiền. Thư không thuộc loại nào thì loai = 0.
Chỉ trả JSON: {"loai": [{"so": 1, "cau": "...", "tra_loi": "co"}], "thu": [{"ma": "...", "vi_sao": "...", "loai": 1}]}"""


def no_reply(text, letters):
    """{code: reason} of the letters one model puts in a class that gets no reply. ValueError without a usable answer."""
    found = re.search(r"\{.*\}", text, re.S)
    data = json.loads(found[0], strict=False) if found else {}
    if not data.get("loai") or not data.get("thu"):
        raise ValueError("thiếu loai hoặc thu")
    kinds = {str(kind["so"]): kind for kind in data["loai"]}
    out = {}
    for row in data["thu"]:
        kind = kinds.get(str(row.get("loai")))
        if row.get("ma") in letters and kind and str(kind.get("tra_loi")).strip().lower() == "khong":
            out[row["ma"]] = f"đề ghi {str(kind.get('cau'))[:200]!r}, thư viết {str(row.get('vi_sao'))[:200]!r}"
    return out


def ticked(text):
    """A tick or a cross drawn by hand is sometimes transcribed as a signature V or X."""
    text = re.sub(r"\[(?:chữ ký|dấu|tay)\s*:\s*(?:[Vv√✓]|đúng|tích|dấu tích)\s*(?:,[^\]\n]{0,20})?\]", "✓", text)
    return re.sub(r"\[(?:chữ ký|dấu|tay)\s*:\s*(?:[Xx×✗]|chéo|dấu chéo)\s*(?:,[^\]\n]{0,20})?\]", "✗", text)


def ticks(text):
    """{first cell of a table row: its marks}. A cell nobody could read counts as "?"."""
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.search(r"\d", cells[0]):
            found = "".join("✓" if re.fullmatch(r"[✓✔√Vv]", c) else "✗" if re.fullmatch(r"[✗✘×Xx]", c) else "?" if c == "[không đọc được]" else "" for c in cells[1:])
            if found:
                out[cells[0]] = found
    return out


def settled(texts):
    """The reading whose marks have two votes on every row, "" when there is none."""
    seen = [ticks(text) for text in texts]
    chosen = {}
    for row in {row for one in seen for row in one}:
        (value, most), *_ = Counter(one[row] for one in seen if "?" not in one.get(row, "?")).most_common() or [("", 0)]
        if most < 2:
            return ""
        chosen[row] = value
    return next((text for text, one in zip(texts, seen) if chosen and one == chosen), "")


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


WORDS = """Mỗi dòng dưới là MỘT dòng chữ viết tay trên chứng từ kế toán Việt Nam, được đọc ra nhiều cách khác nhau, các cách ngăn bằng dấu |. Người viết chỉ viết một câu có nghĩa. Chọn cách đọc đúng nhất:
- Câu phải là cụm từ kế toán, đời thường tự nhiên (thu tiền, nộp tiền, hoàn ứng, hoàn lại tiền, đặt cọc...). Cụm tối nghĩa là đọc sai.
- Họ tên người: chọn tên người Việt phổ biến, đúng dấu. Tên đệm phải là chữ hay dùng làm tên đệm. Hai cách đọc cùng đúng nghĩa thì chọn tên thường gặp hơn.
- Thứ tự các cách đọc là ngẫu nhiên, không nói lên cách nào đúng hơn.
- Không nghĩ ra từ mới. Được ghép từ ở cùng vị trí của các cách đọc khi ghép mới thành câu đúng.
Trả lời mỗi dòng: số thứ tự, dấu chấm, rồi NGUYÊN VĂN cách đọc được chọn. Không giải thích."""


def by_hand(text, pen=False):
    """Is this paper filled in by hand? The mark [tay: ] is often forgotten, so a task that speaks of handwriting (pen) counts as well."""
    return "[tay" in text or pen and bool(re.search(r"viết bằng chữ|người nộp|người nhận|ký tên|chữ ký", text, re.I))


def combined(values):
    """The readings of one written line, without those that skip a word most others have, and with their words voted place by place.
    "Hoàn lai tiền chi", "Hoàn lại điện chi", "Hoàn lại chi" give "Hoàn lại tiền chi" and "Hoàn lại điện chi"."""
    rows = [v.split() for v in values]
    if len(rows) < 3:
        return values
    size, count = Counter(map(len, rows)).most_common(1)[0]
    short = [r for r in rows if len(r) == size - 1]
    if count < 2 or count + len(short) < len(rows) or not short:
        return values
    full = [r for r in rows if len(r) == size]
    options = []
    for place in range(size):
        counts = Counter(r[place].casefold() for r in full)
        for r in short:
            # The skipped word is where the rest fits best.
            gap = max(range(size), key=lambda g: sum(any(w.casefold() == f[i].casefold() for f in full) for i, w in enumerate(r[:g] + [""] + r[g:])))
            word = (r[:gap] + [""] + r[gap:])[place].casefold()
            if word in counts:
                counts[word] += 1
        most = max(counts.values())
        options.append([next(r[place] for r in full if r[place].casefold() == word) for word, n in counts.items() if n == most])
    lines = [" ".join(words) for words in itertools.islice(itertools.product(*options), 9)]
    return lines if len(lines) < 9 else values


def picked(answer, values):
    """The reading that an answer names: one of the values, or their words put together place by place. "" for anything else."""
    whole = next((v for v in values if answer.casefold().endswith(v.casefold())), "")
    if whole:
        return whole
    for size in {len(v.split()) for v in values}:
        places = [{v.split()[i].casefold() for v in values if len(v.split()) == size} for i in range(size)]
        words = answer.split()[-size:]
        if len(words) == size and all(w.casefold() in p for w, p in zip(words, places)):
            return " ".join(words)
    return ""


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
        text = ticked(choice.message.content or "")
        self.calls.append({"model": model, "response_id": response.id, "images": [s["path"] + f"#{s['page']}" for s in group], "content": text, "load": round(loaded, 1), **timing,
                           "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
        parts = re.split(r"(?m)^\W*===\s*ẢNH\s*(\d+)\s*===\W*$", text)
        found = {}
        for number, body in zip(parts[1::2], parts[2::2]):
            if 1 <= int(number) <= len(group) and not hollow(body, group[int(number) - 1]["path"].rsplit("/", 1)[-1]):
                found[group[int(number) - 1]["image"]] = body.strip()
        if len(group) == 1 and not found and text.strip():
            found[group[0]["image"]] = text.strip()
        if choice.finish_reason == "length" and found:
            found.popitem()
        return found

    async def natural(self, splits):
        """The reading that makes sense, for handwritten words that the transcripts read differently. {(image, label): value}"""
        if not splits:
            return {}
        items = list(splits.items())
        names = ("v-pro", "v-swift", "v-flash")

        async def one(model):
            # Models lean to the first option, so each of them sees another order.
            turn = names.index(model)
            content = WORDS + "\n\n" + "\n".join(f"{n}. {label}: " + " | ".join(values[turn % len(values):] + values[:turn % len(values)]) for n, ((_, label), values) in enumerate(items, 1))
            timing = {}
            response, used = await complete(self.client, self.budget, self.models, [model], [{"role": "user", "content": content}], None, False, "off", 1200, timing, limit=20)
            text = response.choices[0].message.content or ""
            self.calls.append({"model": used, "response_id": response.id, "images": ["chọn cách đọc chữ viết tay"], "content": text, **timing,
                               "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
            return {int(n): " ".join(v.split()).strip(" .*\"'") for n, v in re.findall(r"(?m)^\W*(\d+)[.):]\s*(.+)$", text)}

        tasks = [asyncio.create_task(one(model)) for model in names]
        done, late = await asyncio.wait(tasks, timeout=22)
        for task in late:
            task.cancel()
        answers = [task.result() for task in done if not task.exception()]
        out = {}
        for n, (key, values) in enumerate(items, 1):
            if len(values) == 1:
                out[key] = values[0]
                continue
            voted = [picked(a.get(n, ""), values) for a in answers]
            votes = Counter(v.casefold() for v in voted if v)
            if votes and votes.most_common(1)[0][1] >= 2:
                out[key] = next(v for v in voted if v and v.casefold() == votes.most_common(1)[0][0])
        return out

    async def closer(self, shots, found, cut, pen=False):
        """Photographed papers read again in enlarged strips by two models. {image: text with the votes of all readings}"""
        async def numbers(shot, model):
            async with self.gate:
                pictures = await cut(shot, 6)
                if not pictures:
                    return ""
                content = [{"type": "text", "text": DIGITS.format(n=len(pictures))}] + [{"type": "image_url", "image_url": {"url": u}} for u in pictures]
                timing = {}
                response, name = await complete(self.client, self.budget, self.models, [model, *(m for m in ("v-flash", "v-swift", "v-pro") if m != model)],
                                                [{"role": "user", "content": content}], None, False, "off", 600, timing, limit=40)
            text = response.choices[0].message.content or ""
            self.calls.append({"model": name, "response_id": response.id, "images": [shot["path"]], "close": 6, "content": text, **timing,
                               "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
            return text

        async def one(shot, model, strips):
            async with self.gate:
                pictures = await cut(shot, strips)
                if not pictures:
                    return ""
                content = [{"type": "text", "text": CLOSE.format(n=len(pictures))}] + [{"type": "image_url", "image_url": {"url": u}} for u in pictures]
                timing = {}
                response, name = await complete(self.client, self.budget, self.models, [model, *(m for m in ("v-swift", "v-pro") if m != model)],
                                                [{"role": "user", "content": content}], None, False, "off", 3000, timing, limit=40)
            text = response.choices[0].message.content or ""
            self.calls.append({"model": name, "response_id": response.id, "images": [shot["path"]], "close": strips, "content": text, **timing,
                               "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
            return "" if response.choices[0].finish_reason == "length" else text.strip()

        jobs = {}
        for shot in shots:
            written = by_hand(found.get(shot["image"], ""), pen)
            for model in ("v-swift", "v-pro") if written else ("v-swift",):
                jobs[asyncio.create_task(one(shot, model, 3 if written else 2))] = shot["image"]
        # Digits alone, in more bands and at a moderate zoom: much steadier than digits inside a full transcript.
        counted = {asyncio.create_task(numbers(shot, model)): shot["image"] for shot in shots if by_hand(found.get(shot["image"], ""), pen) for model in ("v-flash", "v-swift", "v-pro")}
        jobs = {**{t: ("text", i) for t, i in jobs.items()}, **{t: ("digits", i) for t, i in counted.items()}}
        done, late = await asyncio.wait(jobs, timeout=75) if jobs else (set(), set())
        for task in late:
            task.cancel()
        texts, numerals = {}, {}
        for task, (kind, image) in jobs.items():
            if task in done and not task.cancelled() and not task.exception() and task.result():
                (texts if kind == "text" else numerals).setdefault(image, []).append(task.result() if kind == "text" else digits(task.result()))
        out = {}
        numbered = neighbours({image: [found.get(image, ""), *close, *("Số: " + n["số"] for n in numerals.get(image, []) if n.get("số"))] for image, close in texts.items()})
        handwritten = {(image, label): values for image, close in texts.items() if by_hand(found.get(image, ""), pen) for label, values in readings([found.get(image, ""), *close]).items()}
        spoken, handwritten = handwritten, {key: combined(values) for key, values in handwritten.items()}
        try:
            chosen = await self.natural(handwritten)
        except Exception:
            chosen = {}
        for image, close in texts.items():
            for one_reading in numerals.get(image, []) if image in numbered else ():
                if "số" in one_reading:
                    one_reading["số"] = numbered[image][0]
            before = re.sub(r"\n\[HAI LẦN ĐỌC KHÁC NHAU.*", "", found.get(image, ""), flags=re.S)
            split = votes([before, *close] if before else close)
            words = [line for line in close[1].splitlines() if line.strip() and line.strip() not in close[0]][:8] if len(close) > 1 else []
            sure = elected(numerals.get(image, []))
            if sure:
                split = []
            settled_words = "; ".join(f"{label}: {chosen[image, label]}" + f" (các lần đọc: {' | '.join(values)})" for (i, label), values in handwritten.items() if i == image and (i, label) in chosen)
            first = close[0]
            for (i, label), values in handwritten.items():
                if i == image and (i, label) in chosen:
                    # Whoever reads only the transcript must find the settled words in it.
                    first = re.sub(rf"(?mi)^(\W*{re.escape(label)}\W*?:\s*)(.+)$", lambda m: m[1] + chosen[image, label] if picked(m[2].strip(" .*]"), spoken[image, label]) else m[0], first)
            out[image] = (first + ("\n[CHỮ VIẾT TAY đọc khác nhau, đã chọn theo nghĩa, TIN HƠN bản chép ở trên, chép đúng chữ này: " + settled_words + "]" if settled_words else "") + ("\n[SỐ VIẾT TAY, đọc riêng từng nét bởi nhiều model, TIN HƠN bản chép ở trên, khác nhau thì lấy số ở đây: " + sure + "]" if sure else "") + ("\n[ĐÃ ĐỌC PHÓNG TO. Số có ở mấy lần đọc: " + ", ".join(split) + ". Lấy số có nhiều phiếu hơn, vẫn hòa thì view_images đúng vùng đó.]" if split else "")
                          + ("\n[SỐ PHIẾU: các lần đọc ra {2}. Phiếu bên cạnh trong xấp là {1}, số phiếu trong một xấp liền nhau, vậy lấy {0}.]".format(
                              *numbered[image][:2], " hay ".join(numbered[image][2])) if image in numbered else "")
                          + ("\n[Bản phóng to thứ hai đọc khác ở các dòng: " + " / ".join(words) + ". Chọn cách đọc có nghĩa. Từ đọc ra làm câu tối nghĩa là đọc sai; cùng nét chữ đó ở phiếu khác đọc rõ hơn thì lấy theo phiếu kia.]" if words else "")
                          + ("\n[Bản đọc toàn ảnh, kém chính xác hơn, dùng để biết dấu gạch, con dấu, ✓ ✗:\n" + before + "]" if re.search(r"[✓✗]|gạch|\[dấu", before) else ""))
        return out

    async def sorted_letters(self, instruction, letters):
        """Codes of the letters that the instruction gives no reply to, by the votes of three models. {code: reason}"""
        content = LETTERS + "\n\nĐỀ:\n" + instruction + "\n\nCÁC THƯ:\n" + "\n\n".join(f"[{code}] {text}" for code, text in letters.items())

        async def one(model):
            timing = {}
            response, used = await complete(self.client, self.budget, self.models, [model], [{"role": "user", "content": content}], None, False, "off", 2500, timing, limit=25)
            text = response.choices[0].message.content or ""
            self.calls.append({"model": used, "response_id": response.id, "images": ["phân loại thư " + ", ".join(letters)], "content": text, **timing,
                               "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
            return no_reply(text, letters)

        tasks = [asyncio.create_task(one(model)) for model in ("v-pro", "v-swift", "v-flash")]
        done, late = await asyncio.wait(tasks, timeout=28)
        for task in late:
            task.cancel()
        votes = [task.result() for task in done if not task.exception()]
        return {code: next(v[code] for v in votes if code in v) for code in letters if sum(code in v for v in votes) >= 2}

    async def copy(self, pictures):
        """Text of screen pictures given as data URLs, "" when no model answers in time."""
        content = [{"type": "text", "text": "Các ảnh màn hình theo thứ tự, có thể chồng nhau khi cuộn. Chép NGUYÊN VĂN nội dung nghiệp vụ: mọi điều khoản quy chế, bảng, danh sách (mỗi dòng một dòng, ô cách nhau bằng ' | '). "
                                            "Phần đã chép ở ảnh trước thì bỏ. Không chép thanh trình duyệt, menu. Số và mã chép từng ký tự, chữ bị cắt ghi '…'. Không tóm tắt, không suy luận."}]
        content += [{"type": "image_url", "image_url": {"url": url}} for url in pictures]
        timing = {}
        try:
            response, model = await asyncio.wait_for(complete(self.client, self.budget, self.models, ["v-flash", "v-swift"], [{"role": "user", "content": content}], None, False, "off", 4000, timing, limit=30), 32)
        except Exception:
            return ""
        text = (response.choices[0].message.content or "").strip()
        self.calls.append({"model": model, "response_id": response.id, "images": [f"màn hình {n + 1}" for n in range(len(pictures))], "content": text, **timing,
                           "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}})
        return text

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
                for extra in await asyncio.gather(*(group_text(missing[i:i + half], models[1:] + models[:1], depth + 1) for i in range(0, len(missing), half))):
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
        # A tick or a cross decides a whole record, so a disagreement there goes to the third model at once.
        split = [s for s in shots if ticks(first.get(s["image"], "")) != ticks(second.get(s["image"], "")) and second.get(s["image"])][:6]
        if split:
            try:
                third = await asyncio.wait_for(asyncio.gather(*(self.ask([s], ["v-pro", "v-swift"]) for s in split), return_exceptions=True), 40)
            except TimeoutError:
                third = []
            for shot, answer in zip(split, third):
                image = shot["image"]
                best = settled([first[image], second[image], answer.get(image, "")]) if isinstance(answer, dict) else ""
                if best:
                    first[image] = best + "\n[Dấu ✓ ✗ đã được 2 trên 3 model đọc giống nhau, dùng luôn, không cần xem lại ảnh.]"
                    second[image] = ""
        for image, text in first.items():
            if second.get(image):
                mine, other = differences(text, second[image])
                if mine or other:
                    first[image] += ("\n[HAI LẦN ĐỌC KHÁC NHAU: lần 1 có " + (", ".join(mine) or "không") + "; lần 2 có " + (", ".join(other) or "không")
                                     + ". Nếu ảnh hưởng kết quả thì phóng to bằng view_images.]")
        return first
