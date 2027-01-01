"""Checks that compare what the model is about to save or hand in with facts already read. Each returns text to show once, "" when all is well."""
from __future__ import annotations

import json
import re
import unicodedata

from urllib.parse import parse_qsl, unquote, urlsplit

_CODE = re.compile(r"\{mã\}|[A-ZĐ][A-Z0-9Đ]*(?:-[A-Z0-9]+)+|\d+")


class Patient:
    """The environment with a time limit reported as a failed command (code 124). Raised as an error it would end the whole task."""

    def __init__(self, env):
        self._env = env

    def __getattr__(self, name):
        return getattr(self._env, name)

    async def exec(self, command, *args, **kwargs):
        try:
            return await self._env.exec(command, *args, **kwargs)
        except (RuntimeError, TimeoutError) as exc:
            if "timed out" not in str(exc).casefold():
                raise
            return Stopped(kwargs.get("timeout_sec"))


class Stopped:
    stdout, return_code = "", 124

    def __init__(self, seconds):
        self.stderr = f"Lệnh chạy quá {seconds} giây nên bị dừng. Chia nhỏ việc hoặc giới hạn số tệp, số trang rồi chạy lại."


def _shape(name):
    """The name without its record codes: GN[SP576752] and GN[{mã}] are the same field, DC[KHO-A/SP-1] is not DC[SP-1]."""
    name = re.sub(r"\[([^\]]*(?:\d|\{mã\}|-)[^\]]*)\]", lambda m: "[" + "/".join("#" for _ in m[1].split("/")) + "]", name)
    return _CODE.sub("#", name)


def stray_fields(forms, url, fields):
    """{posted name: names the form really has} for names that no form at this address knows. The server drops them silently and still answers "saved"."""
    address = urlsplit(url)
    path, posted = _shape(unquote(address.path)).rstrip("/"), {_shape(n): n for n in fields}
    same = []
    for entry in forms:
        match = re.match(r"POST (\S+) <- (.*?)(?:   \(form ở .*)?$", entry, re.S)
        if not match or _shape(unquote(urlsplit(match[1]).path)).rstrip("/") != path:
            continue
        names, fixed = [], {}
        for part in re.split(r"; (?=[^\s;]+(?:=| \[| \(|;|$))", match[2]):
            name = re.split(r" \[(?=[^\]]*(?:/|\]$))| \(", part, maxsplit=1)[0]
            name, _, value = name.partition("=")
            names.append(name.strip())
            if value and "{" not in value:
                fixed[name] = value
        same.append((names, fixed))
    # Forms of other sections share the address and differ in a hidden value such as m=thu.
    near = [names for names, fixed in same if all(k not in fields or str(fields[k]) == v for k, v in fixed.items())]
    known = {_shape(n): n for names in near or [n for n, _ in same] for n in names}
    if not known or known == {"(không trường)": "(không trường)"}:
        return {}
    absent = [n for k, n in known.items() if k not in posted]
    return {name: absent for shape, name in posted.items() if shape not in known}


def rehome(forms, url, fields):
    """(address, fields) for a request that goes to the PAGE of a form instead of the address the form posts to. None when nothing has to change."""
    page, posted, best = urlsplit(url), {_shape(n) for n in fields}, None
    query = dict(parse_qsl(page.query, keep_blank_values=True))
    for entry in forms:
        match = re.match(r"POST (\S+) <- (.*?)   \(form ở (\S+?)\)", entry, re.S)
        if not match or match[1] == url or urlsplit(match[1]).query:
            continue
        stands = urlsplit(match[3])
        theirs = dict(parse_qsl(stands.query, keep_blank_values=True))
        if not stands.query or stands.path != page.path or set(theirs) != set(query) or any(query[k] != v and not re.search(r"\d", v) for k, v in theirs.items()):
            continue
        hidden = {}
        for part in re.split(r"; (?=[^\s;]+(?:=| \[| \(|;|$))", match[2]):
            name, equal, value = part.partition("=")
            if equal and re.fullmatch(r"[\w-]+", name):
                hidden[name] = query.get(name, "") if "{" in value else value
        if any(v == "" for v in hidden.values()):
            continue
        names = {_shape(re.split(r" \[(?=[^\]]*(?:/|\]$))| \(", p, maxsplit=1)[0].partition("=")[0].strip()) for p in re.split(r"; (?=[^\s;]+(?:=| \[| \(|;|$))", match[2])}
        score = len(posted & names)
        if score and (best is None or score > best[0]):
            best = score, match[1], hidden | fields
    return best and best[1:]


def unread(output):
    """Lines "… ngay=None" of a script whose other lines do have a value there: {name: [the first words of those lines]}."""
    empty, full = {}, {}
    for line in (output or "").splitlines():
        for name, value in re.findall(r"([^\W\d][\w ]{0,30}?)['\"]?\s*[=:]\s*(None|NaT|nan|['\"]?[^\s,;'\"}{\])]+)", line):
            (empty if value in ("None", "NaT", "nan") else full).setdefault(name.strip(), []).append(line.strip()[:70])
    return {name: lines for name, lines in empty.items() if len(lines) >= 2 and len(full.get(name, [])) >= 2}


_UNSURE = re.compile(r"cần (?:kiểm tra|xác minh|xác nhận)(?: lại)?(?: xem)? ?(?:có|xem|rằng|lại|\)|$)|chưa (?:chắc|rõ|xác minh|xác nhận|kiểm tra)|không chắc|\?\s*[-–—(]\s*(?:cần|chưa)", re.I)


def unsure(note):
    """The doubt that the model itself wrote next to an operation that cannot be taken back."""
    match = _UNSURE.search(note or "")
    return note[max(0, match.start() - 90):match.end() + 60].strip() if match else ""


def forgotten(report, words):
    """Codes that the closing words name with the same form as the codes of the report, but that the report leaves out."""
    listed = set(re.findall(r"(?<![\w-])[A-Z]{1,6}-?\d{3,}(?![\w-])", report))
    shapes = {re.sub(r"\d", "0", c) for c in listed}
    out = []
    for match in re.finditer(r"(?<![\w-])[A-Z]{1,6}-?\d{3,}(?![\w-])", words):
        code = match[0]
        # Codes named for other reasons are out of scope most of the time. An exception ("trừ SP1") is a decision the report has to show.
        if code not in listed and re.sub(r"\d", "0", code) in shapes and re.search(r"\b(?:ngoại trừ|trừ|riêng|ngoài)\s+(?:mặt hàng |đơn |phiếu |mã |dòng )?$", words[:match.start()], re.I):
            out.append(code)
    return list(dict.fromkeys(out))


FILE = r"(?<![\w./-])[\w-]+\.(?:json|env|conf|ini|service|jobs|ya?ml|toml|xml|csv|xlsx|docx|pdf|png|txt|properties|cfg)(?!\w)"


def absent(texts, names):
    """Files that a text calls optional ("nếu có app.json") and that do not exist. A rule about them then has no object."""
    have = {n.rsplit("/", 1)[-1].casefold() for n in names}
    out = []
    for text in texts:
        for match in re.finditer(FILE, text):
            near = text[max(0, match.start() - 40):match.end() + 70].split("\n\n")[0]
            if match[0].casefold() not in have and re.search(r"nếu (?:có|tồn tại)", near, re.I):
                out.append(match[0])
    return list(dict.fromkeys(out))


def misfiled(report, instruction):
    """{list: [codes]} whose prefix differs from the one the example in the instruction prints for that list ("da_ap_dung": ["YC-...", …])."""
    try:
        data = json.loads(report)
    except ValueError:
        return {}
    out = {}
    for key, values in data.items() if isinstance(data, dict) else ():
        shown = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[([^\]]*)', instruction)
        prefixes = set(re.findall(r'"([A-Z]{1,6}-)(?=[.…\dxX<{])', shown[1])) if shown else set()
        if len(prefixes) != 1 or not isinstance(values, list):
            continue
        prefix = prefixes.pop()
        codes = [c for v in values for c in (v.values() if isinstance(v, dict) else [v]) if isinstance(c, str) and re.fullmatch(r"[A-Z]{1,6}-[\w-]*\d[\w-]*", c)]
        wrong = [c for c in codes if not c.startswith(prefix)]
        if wrong:
            out[key] = [prefix, *wrong]
    return out


def claimed(report):
    """Records that the report calls done, for reports of the form {code: {"status": "DONE", ...}}."""
    try:
        data = json.loads(report)
    except ValueError:
        return []
    return [k for k, v in data.items() if isinstance(v, dict) and str(v.get("status") or "").upper() == "DONE" and re.search(r"\d", k)] if isinstance(data, dict) else []


def undone(claims, pages, log):
    """{record: codes on its page} of the records called done although no request ever touched what they are about."""
    out = {}
    for code in claims:
        about = [c for c in dict.fromkeys(re.findall(r"(?<![\w-])[A-Z]{1,6}-?\d{3,}(?![\w-])", pages.get(code, ""))) if c != code and c not in claims]
        if about and not any(c in line for line in log for c in about):
            out[code] = about
    return out


ODD = r"""
import glob, json, os, re, sys
outputs, seen, texts, dropped, came = json.loads(sys.argv[1]), set(), {}, {}, {}
def source(path):
    same = [p for p in glob.glob('/app/**/' + glob.escape(os.path.basename(path)), recursive=True) if not p.startswith('/app/output') and os.path.isfile(p)]
    return same[0] if same else ''
def when(f):
    m, h, d, mo, w = f
    part = []
    part.append(f'lúc {int(h):02}:{int(m):02}' if m.isdigit() and h.isdigit() else f'phút {m}, giờ {h}')
    part.append('mỗi ngày' if d == mo == w == '*' else ', '.join(x for x in (f'ngày {d} trong tháng' if d != '*' else '', f'tháng {mo}' if mo != '*' else '', f'thứ (0=CN) {w}' if w != '*' else '') if x))
    return ' '.join(part)
CRON = re.compile(r'\s*((?:[\d*/,-]+\s+){5})\S*/\S')
files = [p for o in outputs for p in ([o] if os.path.isfile(o) else glob.glob(o.rstrip('/') + '/**/*', recursive=True)) if os.path.isfile(p)]
for path in dict.fromkeys(files):
    before = source(path)
    if path.lower().endswith('.xlsx'):
        try:
            import openpyxl
            book = openpyxl.load_workbook(path)
        except Exception:
            continue
        old = openpyxl.load_workbook(before) if before else None
        for sheet in book.worksheets:
            rows = list(sheet.iter_rows(max_col=2, values_only=True))
            rows = [r + (None,) * (2 - len(r)) for r in rows]
            if old and sheet.title in old.sheetnames:
                was = [r + (None,) * (2 - len(r)) for r in old[sheet.title].iter_rows(max_col=2, values_only=True)]
                if was == rows:
                    continue
            holes = [i for i, r in enumerate(rows, 1) if i > 2 and r[0] in (None, '') and r[1] not in (None, '')]
            if len(holes) >= 2 and sum(r[0] not in (None, '') for r in rows) >= 3:
                print(f"@@{path} sheet '{sheet.title}': cột A để trống ở {len(holes)} dòng mà cột B có giá trị (dòng {', '.join(map(str, holes[:8]))}). Danh sách mỗi dòng một bản ghi thì cột A phải ghi lại mã ở MỌI dòng, "
                      "như ví dụ hai dòng trong đề. Chỉ để trống khi đề nói rõ chỉ ghi ở dòng đầu.")
    elif os.path.getsize(path) < 200000 and before and before != path:
        try:
            new, was = open(path, encoding='utf8').read().splitlines(), open(before, encoding='utf8').read().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        gone = [l for l in was if CRON.match(l) and l not in new]
        texts[path] = new
        if new != was:
            print('@=' + path)
        for one, two in zip([l for l in was if l not in new], [l for l in new if l not in was]):
            # A port or a host that one file gives up while another file still points to it.
            for old in set(re.findall(r'(?<![\d.])\d{4,5}(?![\d.])', one)) - set(re.findall(r'\d+', two)):
                dropped.setdefault(old, []).append((path, two.strip()))
            a, b = (re.findall(r'(?<![\d.])\d{4,5}(?![\d.])', l) for l in (one, two))
            if len(a) == len(b) and re.sub(r'\d+', '', one) == re.sub(r'\d+', '', two):
                for old, now in zip(a, b):
                    if old != now:
                        came.setdefault(now, {}).setdefault(old, []).append((path, one.strip()))
        for line in new:
            m = CRON.match(line)
            if m and line not in was:
                print(f"@@{path}: lịch '{gone.pop(0).strip() if gone else 'chưa có'}' đổi thành '{line.strip()}', nghĩa là chạy {when(m[1].split())}. Thứ tự ô cron là phút, giờ, ngày, tháng, thứ. So câu này với phiếu yêu cầu.")
for now, olds in came.items():
    # One request replaces one value. The same new value put over two different old ones means that a line of something else was changed too.
    if len(olds) > 1:
        rare = min(olds, key=lambda o: len(olds[o]))
        usual = max(olds, key=lambda o: len(olds[o]))
        if len(olds[usual]) > len(olds[rare]):
            for path, line in olds[rare]:
                print(f"@@{path}: dòng gốc '{line}' có giá trị {rare}, đã bị đổi thành {now}, trong khi các chỗ khác đổi từ {usual} sang {now}. {rare} KHÔNG phải giá trị cũ mà phiếu nêu, nhiều khả năng là tham số khác: "
                      f"trả dòng này về {rare}, trừ khi quy chế gọi đích danh nó.")
for old, places in dropped.items():
    for path, lines in texts.items():
        for line in lines:
            if re.search(r'(?<![\d.])' + old + r'(?![\d.])', line):
                print(f"@@{places[0][0]} đã đổi {old} (dòng mới: '{places[0][1]}') nhưng {path} vẫn còn {old} ở dòng '{line.strip()}'. Nếu hai chỗ là cùng một cổng hay tham số thì phải sửa cho khớp; "
                      "kiểm luôn đã sửa đúng dòng quy chế nêu chưa hay sửa nhầm dòng khác.")
"""

LEFT = r"""
import json, re, sys
from web import get, record
out = {}
def number(x):
    digits = re.sub(r'[^\d-]', '', str(x))
    return int(digits) if digits.strip('-') else None
for code, url in json.loads(sys.argv[1]).items():
    left = {}
    try:
        data = get(url) if '/api/' in url else None
        if isinstance(data, dict):
            left = {l['sku']: l['outstanding'] for l in data.get('lines') or [] if isinstance(l, dict) and 'sku' in l and 'outstanding' in l}
        else:
            head = None
            for line in '\n'.join(str(c) for _, c in record(code)[:1]).splitlines():
                cells = [c.strip() for c in line.split('|')]
                at = [i for i, c in enumerate(cells) if re.match(r'còn (?:phải giao|lại|thiếu)|chưa giao', c, re.I)]
                if at and len(cells) > 2:
                    head = (at[0], len(cells))
                elif head and len(cells) == head[1] and number(cells[head[0]]) is not None:
                    left[cells[0]] = number(cells[head[0]])
    except Exception:
        pass
    out[code] = left
print(json.dumps(out, ensure_ascii=False))
"""


def states(text):
    """{code: state} from the copied tables that have a column for the state."""
    found, column = {}, None
    for line in text.splitlines():
        cells = [c.strip(" *") for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        titled = [n for n, c in enumerate(cells) if re.fullmatch(r"TT|Trạng thái|Tình trạng", c, re.I)]
        if titled:
            column = titled[0]
        elif column is not None and column < len(cells) and re.fullmatch(r"[A-Z]{2,}-\d+", cells[0]):
            found[cells[0]] = re.sub(r"^[^\w]+", "", cells[column])
    return found


def settled_before(table):
    """(codes that wait, codes that had their result before anybody touched them). Both empty when the list does not show both kinds."""
    waiting = [c for c, s in table.items() if re.match(r"CD$|Chờ\b", s)]
    done = [c for c, s in table.items() if re.match(r"(?:DD|TC)$|Đã\b|Từ chối", s)]
    return (waiting, done) if waiting and done else ([], [])


def touched(actions, codes, press):
    """Which of these codes the batch writes to: a row filled in, or a record opened and then a button pressed on it."""
    out, last = [], None
    for action in actions:
        text = str(action.get("text") or "").strip()
        if action["type"] == "decide" and text in codes:
            out.append(text)
        elif action["type"] == "set" and text in codes and any(action.get("values") or []):
            out.append(text)
        elif action["type"] == "open":
            if re.fullmatch(r"[A-Z]{2,}-\d+", text):
                last = text
            elif last in codes and press(text):
                out.append(last)
    return list(dict.fromkeys(out))


_ORDERED = re.compile(r"[<>]=?|\bmax\(|\bmin\(|sorted\(|\.sort\(")
_MONTH_FIRST = re.compile(r"\((?:0?[1-9]|1[0-2]), (?:19|20)\d\d\)")
_MONTH_TUPLE = re.compile(r"\(\\+d\{1,2\}\)[^\n]{0,40}\(\\+d\{4\}\)[^\n]*\n(?:[^\n]*\n){0,3}?\s*return \(?int\((\w+)(?:\.group\(1\)|\[1\])\), ?int\(\1(?:\.group\(2\)|\[2\])\)")


def month_first(command, output):
    """Does a script that compares or sorts keep months as (month, year)? Then 12/2026 counts as later than 1/2027."""
    return bool(_ORDERED.search(command) and (_MONTH_FIRST.search(output or "") or _MONTH_TUPLE.search(command)))


_PRESSES = re.compile(r"b[ấa]m\s+(?:nút\s+)?['\"“]?(?:không|khong|từ chối|tu choi|chấp|chap|duyệt|duyet)", re.I)


def wrong_button(actions, used, note):
    """Window applications: `used` holds [x, y, had a reason] of earlier clicks and grows here. Why a batch must not run that has just chosen
    a reason for the open record and then presses the button that served records WITHOUT a reason, unless the note says which button it means."""
    chosen, grown = used[-1][2] if used else False, []
    for action in actions:
        if action["type"] in ("row", "pick"):
            chosen = action["type"] == "pick"
            grown.append([None, None, chosen])
        elif action["type"] == "click":
            near = [u for u in [*used, *grown] if u[0] is not None and abs(u[0] - action["x"]) <= 15 and abs(u[1] - action["y"]) <= 7]
            if chosen and near and not any(u[2] for u in near) and not _PRESSES.search(note or ""):
                near[-1][2] = True  # Said once for this button.
                return ("Chưa bấm gì. Hồ sơ đang mở vừa được chọn mã lý do, mà vị trí này lại là nút đã dùng cho hồ sơ KHÔNG có mã lý do (thường là nút duyệt). "
                        "Nhìn ảnh: muốn mở hộp mã thì bấm đúng hộp mã, từ chối thì bấm nút từ chối. Đúng là muốn bấm nút này thì gọi lại và ghi rõ trong note 'bấm nút <chữ trên nút>'.")
            grown.append([action["x"], action["y"], chosen])
    used += grown
    return ""


def blind_pick(actions, anchor):
    """Why a batch must not run that selects a list row by pointer and goes on without looking. A pointer often lands on the next row."""
    for action, after in zip(actions, actions[1:]):
        if (anchor and action["type"] in ("click", "double_click") and after["type"] in ("click", "double_click", "pick")
                and abs(action["x"] - anchor[0]) <= 77 and -48 <= action["y"] - anchor[1] <= 200):
            return ("Bấm vào danh sách theo tọa độ rất hay trúng dòng bên cạnh, mà lượt này lại bấm tiếp khi chưa nhìn thấy đang chọn dòng nào. "
                    "Chọn dòng bằng row với số thứ tự n (kèm pick mã nếu cần), look, rồi lượt SAU đối chiếu ảnh mới bấm nút.")
    return ""


def received(url, fields):
    """(order code, address of the order, {item: quantity}) of a request that books goods into a store against an order, None for others."""
    if not re.search(r"receipt|nhap-?kho|nhap_kho", url, re.I):
        return None
    items = {}
    lines = fields.get("lines")
    if isinstance(lines, str):
        try:
            lines = json.loads(lines)
        except ValueError:
            lines = None
    for line in lines if isinstance(lines, list) else []:
        if isinstance(line, dict) and line.get("sku"):
            items[str(line["sku"])] = items.get(str(line["sku"]), 0) + int(str(line.get("quantity") or 0))
    for name, value in fields.items():
        match = re.fullmatch(r"(?:nhap|sl|qty|q)[_:\[]([A-Z][\w./-]*)\]?", name)
        if match and str(value).strip().isdigit():
            items[match[1]] = int(str(value).strip())
    code = next((c for c in [*re.findall(r"[A-Z]{1,6}-\d{3,}", unquote(url)), *(str(v) for k, v in fields.items() if k in ("ma", "id", "code", "don_mua", "po_id"))] if re.fullmatch(r"[A-Z]{1,6}-\d{3,}", c)), "")
    return (code, url.rsplit("/", 1)[0], items) if code and items else None


def surplus(asked, left):
    """{order: "item: booked > outstanding"} for lines that book more than the order still expects."""
    out = {}
    for code, items in asked.items():
        over = [f"{sku}: định nhập {n} mà đơn chỉ còn phải giao {left[code][sku]}" for sku, n in items.items() if sku in left.get(code, {}) and n > left[code][sku]]
        if over:
            out[code] = "; ".join(over)
    return out


def bare(word):
    return "".join(c for c in unicodedata.normalize("NFD", word.casefold()) if not unicodedata.combining(c)).replace("đ", "d")


def readings(texts):
    """{label: [values]} of the labelled handwritten lines that the transcripts read in different words. Numbers are settled elsewhere."""
    seen = {}
    for text in texts:
        for line in re.sub(r"\[tay:\s*([^\]]*)\]", r"\1", text).splitlines():
            label, colon, value = line.partition(":")
            value = " ".join(value.split()).strip(" .*")
            if colon and value and 3 <= len(label.strip()) <= 40 and not re.search(r"\d{3}|\[", value) and len(value.split()) >= 2:
                seen.setdefault(bare(label.strip(" *-")), (label.strip(" *-"), []))[1].append(value)
    out = {}
    for label, values in seen.values():
        kinds = {}
        for v in values:
            kinds.setdefault(v.casefold(), v)
        if len(kinds) > 1:
            out[label] = [v for v in kinds.values()]
    return out


def rosters(texts):
    """Sets of short codes that stand below each other in one column of a table: the required kinds of paper, the departments."""
    out = []
    for text in texts:
        run, before = {}, []
        for line in [*(text or "").splitlines(), ""]:
            cells = [c.strip(" `*") for c in re.split(r"[|\t]| {3,}", line.strip().strip("|"))]
            if all(re.fullmatch(r":?-*:?", c) for c in cells) and any(cells):
                continue  # the rule under the head of a table
            now = {i: c for i, c in enumerate(cells) if len(cells) > 1 and re.fullmatch(r"[A-Z]{2,8}", c)}
            for i in [i for i in run if i not in now]:
                head, codes = run.pop(i)
                if len(codes) >= 3 and len(set(codes)) == len(codes) and not re.search(r"lý do|trạng thái|đơn vị|đvt|mức|hiệu lực", head, re.I):
                    out.append(codes)
            for i, code in now.items():
                run.setdefault(i, (before[i] if i < len(before) else "", []))[1].append(code)
            before = cells
    return out


def lacking(report, lists):
    """Members of a list that the report never mentions although it uses at least half of that list."""
    try:
        data = json.loads(report)
    except ValueError:
        return []
    said = set()
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                said.add(k); walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            said.add(x)
    walk(data)
    out = []
    for codes in lists:
        used = [c for c in codes if c in said]
        if len(used) >= 2 and len(used) * 2 >= len(codes):
            out += [c for c in codes if c not in said]
    return list(dict.fromkeys(out))


_TYPED = r"[A-Z]{1,6}-?\d[\w-]*"


def typed_pairs(command):
    """{record: codes typed for it} of a table that a script writes out by hand: {'DH-1': {'sku': 'TB-01'}, ...} or [('DH-1', 'TB-01'), ...]."""
    pairs = {}
    for key, body in re.findall(r"""['"]([A-Z]{1,6}-\d[\w-]*)['"]\s*[:,]\s*(\{[^{}]*\}|\[[^\[\]]*\]|\([^()]*(?:\([^()]*\)[^()]*)*\)|['"][^'"\n]*['"](?:[^()\[\]{}\n]*(?=[)\]]))?)""", command):
        codes = [c for c in re.findall(r"""['"](""" + _TYPED + r""")['"]""", body) if c.split("-")[0] != key.split("-")[0]]
        if codes:
            pairs.setdefault(key, []).extend(c for c in codes if c not in pairs.get(key, []))
    return pairs if len(pairs) >= 4 else {}


# Runs in the container: which typed codes contradict the page or the row of their record.
PAIRS = r"""
import json, re, sys, urllib.parse
from pathlib import Path
pairs = json.loads(sys.argv[1]); near = {k: [] for k in pairs}
p = Path('/tmp/web/trang.json')
for u, page in (json.loads(p.read_text('utf8')) if p.exists() else {}).items():
    if 'json' in page:
        continue
    end = re.split(r'[=/]', urllib.parse.unquote(u))[-1]
    if end in near:
        near[end].append(page.get('text') or '')
    for t in page.get('tables') or []:
        for row in t['dong']:
            if row and row[0] in near:
                near[row[0]].append(' | '.join(row))
out = []
for key, codes in pairs.items():
    text = '\n'.join(near[key])
    for code in codes:
        head = re.match(r'[A-Z]+-?', code)[0]
        if text and code not in text:
            shown = sorted(set(re.findall(r'(?<![\w-])' + re.escape(head) + r'\d[\w-]*', text)))
            if 0 < len(shown) <= 3:
                out.append([key, code, shown])
print(json.dumps(out[:12]))
"""


_NAME = r"(?:[A-ZĐÀ-Ỹ][a-zà-ỹđ]+(?: [A-ZĐÀ-Ỹ][a-zà-ỹđ]+){1,4}|[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)"
_ABSENT = (re.compile(r"(" + _NAME + r")(?: \([^)]{0,60}\))? (?:không|KHÔNG|khong) (?:có|co|thấy|nằm|xuất hiện|được liệt kê)(?: (?:tên|dòng|mặt))?(?: nào)? (?:trong|ở|tại)\b"),
           re.compile(r"(?:[Kk]hông|KHÔNG|[Kk]hong) (?:có|co|thấy|tìm thấy) (?:(?:dòng|tên|bản ghi|người|mã|hồ sơ|mục)(?: nào)? )?(?:(?:cho|của|về|tên|là) )?(" + _NAME + r")"))


def denied(text):
    """Names and codes that a statement says are missing from a document."""
    return list(dict.fromkeys(name for pattern in _ABSENT for name in pattern.findall(text)))


LOOKUP = r"""
import json, sys, unicodedata
from pathlib import Path
plain = lambda s: ' '.join(unicodedata.normalize('NFC', s).lower().split())
texts = {p.name[:-4].split('__')[-1]: p.read_text('utf8', 'replace') for p in sorted(Path('/tmp/doc/chu').glob('*.txt'))} if Path('/tmp/doc/chu').exists() else {}
out = {}
for name in json.loads(sys.argv[1]):
    out[name] = [f'{file}: {" ".join(line.split())[:220]}' for file, text in texts.items() for line in text.split('\n') if plain(name) in plain(line)][:12]
print(json.dumps(out, ensure_ascii=False))
"""


def split_lines(requests):
    """{(address, codes): numbers} for a batch that sends the same goods to the same record in several requests with different numbers."""
    groups = {}
    for request in requests:
        try:
            fields = json.loads(request["fields_json"], strict=False)
            codes = tuple(sorted(str(v) for k, v in fields.items() if re.fullmatch(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+", str(v))))
            numbers = {k: str(v) for k, v in fields.items() if re.fullmatch(r"-?\d+(?:[.,]\d+)*", str(v))}
            if codes and numbers and len(codes) + len(numbers) == len([v for v in fields.values() if str(v).strip()]):
                groups.setdefault((request["url"], codes), []).append(numbers)
        except (ValueError, AttributeError, TypeError, KeyError):
            continue
    return {key: rows for key, rows in groups.items() if len(rows) > 1 and all(set(r) == set(rows[0]) for r in rows) and any(r != rows[0] for r in rows)}


def code_pairs(requests):
    """Every two codes that one request puts together, for example a warehouse and an item."""
    out = []
    for request in requests:
        codes = list(dict.fromkeys(re.findall(r"(?<![\w-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+(?![\w-])", str(request.get("fields_json")))))
        out += [[a, b] for i, a in enumerate(codes[:8]) for b in codes[i + 1:8]]
    return [list(p) for p in dict.fromkeys(map(tuple, out))][:400]


# Runs in the container: pairs of codes that a list of the application does not hold. Only lists that are a grid (nearly every
# warehouse with nearly every item, each pair once) count. In a list of events a missing pair means nothing.
GRID = r"""
import collections, json, re, sys, urllib.parse
from pathlib import Path
pairs = json.loads(sys.argv[1]); p = Path('/tmp/web/trang.json'); lists = collections.defaultdict(list)
CODE = re.compile(r'(?<![\w-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+(?![\w-])')
for u, page in (json.loads(p.read_text('utf8')) if p.exists() else {}).items():
    for t in page.get('tables') or []:
        if t['cot']:
            path = re.sub(r'[?&](?:trang|page|p|offset|skip)=[^&]*', '', urllib.parse.unquote(u))
            lists[path, tuple(t['cot'])] += [[t.get('muc') or ''] + r for r in t['dong']]
first = lambda cell: (CODE.findall(cell[:60]) or [''])[0]
out, seen = [], set()
for (path, cols), rows in lists.items():
    rows = [[first(c) for c in r] for r in {tuple(r) for r in rows} if len(r) == len(cols) + 1]
    if len(rows) < 20: continue
    where = collections.defaultdict(set)
    for r in rows:
        for i, c in enumerate(r):
            if c: where[c].add(i)
    for a, b in pairs:
        for i in where.get(a, ()):
            for j in where.get(b, ()):
                if i == j or (a, b) in seen: continue
                both = [(r[i], r[j]) for r in rows if r[i] and r[j]]
                kinds = set(both)
                if (a, b) in kinds or len(kinds) < len(both) or len(kinds) < 0.7 * len({x for x, _ in kinds}) * len({y for _, y in kinds}): continue
                if len({x for x, _ in kinds}) < 2 or len({y for _, y in kinds}) < 2: continue
                seen.add((a, b)); out.append([a, b, path, sorted({x for x, y in kinds if y == b})[:5], sorted({y for x, y in kinds if x == a})[:3]])
print(json.dumps(out[:10], ensure_ascii=False))
"""
