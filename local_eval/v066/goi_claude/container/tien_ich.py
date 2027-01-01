"""Dates and numbers as Vietnamese documents write them. Available to every script as `tien_ich`, also through `web`."""

import calendar
import re
import sys
from datetime import date, datetime, timedelta


def ngay(value):
    """date from '2026-07-13', '13/07/2026', '13.07.2026', '13-07-2026 08:30', 'ngày 13 tháng 7 năm 2026', datetime, or None if empty."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date) or value is None:
        return value
    if isinstance(value, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(value))
    text = str(value).strip()
    if text in ("", "-", "–", "—", "None"):
        return None
    found = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if found:
        return date(*map(int, found.groups()))
    found = re.search(r"(\d{1,2})\s*(?:[-/.]|tháng)\s*(\d{1,2})\s*(?:[-/.]|năm)\s*(\d{4})", text, re.I)
    if found:
        day, month, year = map(int, found.groups())
        return date(year, month, day)
    raise ValueError(f"không đọc được ngày từ {value!r}")


def thang(value):
    """(year, month) from 'T03/2026', 'Tháng 3/2026', '03-2026', '2026-03', a date or datetime. Year first, so <, max and sorted follow the calendar. None if empty."""
    if isinstance(value, date) or value is None:
        return value and (value.year, value.month)
    text = str(value).strip()
    if text in ("", "-", "–", "—", "None"):
        return None
    found = re.search(r"(\d{4})[-/.](\d{1,2})(?!\d)", text)
    year, month = (found[1], found[2]) if found else (None, None)
    if not found:
        found = re.search(r"(\d{1,2})\s*(?:[-/.]|năm)\s*(\d{4})", text, re.I)
        year, month = (found[2], found[1]) if found else (0, 0)
    if not 1 <= int(month) <= 12:
        raise ValueError(f"không đọc được tháng từ {value!r}")
    return int(year), int(month)


def so(value):
    """Number from '15.000.000 đ', '1.234,5', '1,234.5', '12,5%', '(500)', '-3'. None if empty. A percent stays 12.5."""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    found = re.search(r"\d[\d.,\s\u00a0]*", text)
    if not found:
        return None
    digits = re.sub(r"[\s\u00a0]", "", found[0]).rstrip(".,")
    marks = re.findall(r"[.,]", digits)
    if len(set(marks)) == 2:
        thousands = marks[0]
        digits = digits.replace(thousands, "").replace(",", ".")
    elif marks and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", digits):
        digits = re.sub(r"[.,]", "", digits)
    else:
        digits = digits.replace(",", ".")
    number = float(digits)
    if re.search(r"[-−–(]\s*$", text[:found.start()]):
        number = -number
    return int(number) if number == int(number) else number


def cong_thang(value, months):
    """Same day `months` later, the last day of the month where that day does not exist."""
    start = ngay(value)
    index = start.year * 12 + start.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def lam_tron(value, don_vi=1, kieu="gan"):
    """Round to a unit: kieu 'gan' (half goes up, as on Vietnamese payslips, not Python's round), 'len', 'xuong'. lam_tron(1234.5) = 1235, lam_tron(12345, 1000, 'xuong') = 12000."""
    from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
    how = {"gan": ROUND_HALF_UP, "len": ROUND_CEILING, "xuong": ROUND_FLOOR}[kieu]
    unit = Decimal(str(don_vi))
    # A float such as 2.675 * 100 carries noise in its last digits, cut it before deciding on a half.
    exact = Decimal(repr(value)) if isinstance(value, float) else Decimal(str(value))
    if isinstance(value, float):
        exact = exact.quantize(Decimal("1e-6")) if abs(exact) < Decimal("1e15") else exact
    result = (exact / unit).quantize(Decimal(1), rounding=how) * unit
    return int(result) if result == int(result) else float(result)


def thue_luy_tien(thu_nhap, bac):
    """Progressive tax. bac = [(upper limit, percent), ..., (None, percent)]: every bracket taxes only its own part, the last one has no limit."""
    tax, low = 0, 0
    for limit, percent in bac:
        top = thu_nhap if limit is None else min(thu_nhap, limit)
        if top > low:
            tax += (top - low) * percent / 100
        if limit is None:
            return tax
        low = limit
    if thu_nhap > low:
        raise ValueError(f"thiếu bậc cuối cho phần trên {low}. Bậc cuối viết (None, phần trăm)")
    return tax


def la_ngay_lam_viec(value, nghi=(), lam=(), thu7=False):
    """nghi: holidays, lam: weekend days worked instead. thu7=True counts Saturday as a working day."""
    day = ngay(value)
    if day in {ngay(d) for d in lam}:
        return True
    return day.weekday() < (6 if thu7 else 5) and day not in {ngay(d) for d in nghi}


_NHAC = set()  # days already spoken of


def dem_ngay_lam_viec(tu, den, nghi=(), lam=(), thu7=False):
    """Working days from `tu` to `den`, both included. To see whether something came too late, compare its day with cong_ngay_lam_viec instead."""
    start, end = ngay(tu), ngay(den)
    if end >= start and end not in _NHAC and not la_ngay_lam_viec(end, nghi, lam, thu7):
        _NHAC.add(end)
        print(f"CHÚ Ý dem_ngay_lam_viec: {end:%d/%m/%Y} là ngày nghỉ nên KHÔNG được đếm. Nếu đang xét quá hạn thì so sai: "
              "nộp ngày nghỉ ngay sau ngày cuối của hạn vẫn đếm ra vừa đủ. Xét quá hạn bằng: ngày nộp > cong_ngay_lam_viec(ngày mốc, số ngày, nghi=...).", file=sys.stderr)
    return sum(la_ngay_lam_viec(start + timedelta(days=i), nghi, lam, thu7) for i in range((end - start).days + 1))


def cong_ngay_lam_viec(value, count, nghi=(), lam=(), thu7=False):
    """The day that lies `count` working days after `value` (the start itself is not counted). Negative goes back."""
    day, step = ngay(value), 1 if count >= 0 else -1
    while count:
        day += timedelta(days=step)
        if la_ngay_lam_viec(day, nghi, lam, thu7):
            count -= step
    return day


def van_ban(root="/app"):
    """{original path: text} of every input file: text files, Word, PDF, scans and pictures (already transcribed), all sheets of xlsx."""
    from pathlib import Path
    out, store = {}, Path("/tmp/doc/chu")
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file() or str(path).startswith("/app/output") or path.name == ".session":
            continue
        kept = store / (str(path).strip("/").replace("/", "__") + ".txt")
        if path.suffix.lower() in (".xlsx", ".xlsm"):
            from openpyxl import load_workbook
            out[str(path)] = "\n".join(f"[{s.title}]\n" + "\n".join(" | ".join("" if v is None else str(v) for v in row) for row in s.iter_rows(values_only=True))
                                       for s in load_workbook(path, data_only=True))
        elif kept.exists():
            out[str(path)] = kept.read_text("utf8")
        elif path.stat().st_size < 3_000_000:
            data = path.read_bytes()
            if b"\0" not in data[:4000]:
                out[str(path)] = data.decode("utf8", "replace")
    return out


_BO = re.compile(r"✗|☒|✘|\[gạch\]|hủy bỏ|huỷ bỏ|xóa bỏ|xoá bỏ|mẫu thử|không áp dụng", re.I)
_TICH = re.compile(r"✓|✔|☑|✅")


def bang(text):
    """Rows of a transcribed table: [{'o': [cells], 'hieu_luc': True/False/None, 'dong': line}]. ✓ ☑ is True, ✗ ☒ or struck out is False, unmarked is None."""
    out = []
    for line in str(text).splitlines():
        cells = [c.strip() for c in re.split(r"\s*\|\s*|\t|\s{3,}", line.strip().strip("|"))]
        if len(cells) < 2:
            continue
        mark = False if _BO.search(line) else True if _TICH.search(line) else None
        out.append({"o": [c for c in cells if not re.fullmatch(r"[✓✔☑✅✗☒✘☐\[\] ]*", c)], "hieu_luc": mark, "dong": line.strip()})
    return out


def _dong(path):
    """Rows of a csv file as dictionaries, [] when it is not a plain table."""
    import csv
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return [{(k or "").strip(): (v or "").strip() for k, v in row.items() if isinstance(v, (str, type(None)))} for row in csv.DictReader(f)]
    except (OSError, UnicodeDecodeError, csv.Error):
        return []


def tra_hieu_luc(rows, ngay, trang_thai="AP_DUNG", **khoa):
    """The row of a table with validity dates that applies on `ngay` (both ends count) and whose columns equal `khoa`, or None.
    Only rows with this trang_thai count. Of several, the latest tu_ngay wins, then the earliest den_ngay."""
    fit = [r for r in rows if all(str(r.get(k, "")) == str(v) for k, v in khoa.items()) and ("trang_thai" not in r or r["trang_thai"] == trang_thai)
           and (r.get("tu_ngay") or "0000") <= ngay <= (r.get("den_ngay") or "9999")]
    if not fit:
        return None
    start = max(r.get("tu_ngay") or "0000" for r in fit)
    return min((r for r in fit if (r.get("tu_ngay") or "0000") == start), key=lambda r: r.get("den_ngay") or "9999")


def du_lieu_ca_nhan(root, loai_tru=(), quy_dinh="/app/files"):
    """Numbers shaped like personal data in every file below root:
    {path relative to root: [{'loai', 'gia_tri', 'hieu_luc', 'ly_do', 'dong'}]}. Files without any have an empty list.
    CCCD: 12 digits starting 001-096. SDT: 10 digits starting 03/05/07/08/09 or +84. HO_CHIEU: one capital letter and 7 digits.
    loai_tru: values the policy exempts, in any spacing. Values printed in the rule files below `quy_dinh` are exempt too.
    Coded csv rows (a dictionary with ma_truong, tu_ngay, den_ngay, loai lies in quy_dinh) are looked up with tra_hieu_luc.
    hieu_luc=False: exempt, tax code, struck out, ✗, cancelled or a sample."""
    from pathlib import Path
    exempt = {re.sub(r"\W", "", str(v)).upper() for v in loai_tru}
    date = r"(?!\d\d[./-]\d\d[./-]\d{4})"
    shapes = (("CCCD", re.compile(r"(?<![\w.-])" + date + r"0(?:[ .-]{0,3}\d){11}(?![\w-]|[.]\d)")),
              ("SDT", re.compile(r"(?<![\w.-])" + date + r"(?:\+84|0)(?:[ .-]{0,3}\d){9}(?![\w-]|[.]\d)")),
              ("HO_CHIEU", re.compile(r"(?<![\w-])[A-Z]\d{7}(?![\w-])")))
    out = {}
    base = str(root).rstrip("/") + "/"
    codes = []
    if quy_dinh and Path(quy_dinh).is_dir() and not base.startswith(str(quy_dinh).rstrip("/") + "/"):
        for text in van_ban(quy_dinh).values():
            exempt |= {re.sub(r"[ .-]", "", m[0]).upper() for _, shape in shapes for m in shape.finditer(text)}
        for path in Path(quy_dinh).rglob("*.csv"):
            rows = _dong(path)
            if rows and {"ma_truong", "loai", "tu_ngay", "den_ngay"} <= set(rows[0]):
                codes = rows
    for path, text in van_ban(root).items():
        found = []
        # Remarks added by the picture reader are not part of the paper.
        unsure = "HAI LẦN ĐỌC KHÁC NHAU" in text
        text = re.sub(r"(?ms)^\[Bản đọc toàn ảnh.*?\]$|^\[(?:HAI LẦN ĐỌC|ĐÃ ĐỌC PHÓNG|SỐ VIẾT TAY|Bản phóng to)[^\n]*$", "", text)
        whole = re.search(r"mẫu thử|không dùng thật", text, re.I)
        lines = text.splitlines()
        head = lines[0] if lines else ""
        for row in _dong(path) if codes and path.lower().endswith(".csv") else []:
            when = next((v for k, v in row.items() if k.startswith("ngay") and re.fullmatch(r"\d{4}-\d\d-\d\d", v)), "")
            if "ma_truong" in row and when:
                keys = {k: row[k] for k in codes[0] if k in row and k not in ("tu_ngay", "den_ngay", "loai", "trang_thai")}
                rule = tra_hieu_luc(codes, when, **keys) if row.get("gia_tri") else None
                kind = rule["loai"] if rule else ""
                why = "giá trị rỗng" if not row.get("gia_tri") else "không có dòng từ điển còn hiệu lực" if not rule else "" if kind in ("CCCD", "SDT", "HO_CHIEU") else kind
                found.append({"loai": kind or "?", "gia_tri": row.get("gia_tri", ""), "hieu_luc": not why, "ly_do": why,
                              "dong": " ".join([*keys.values(), when, "khớp dòng", str(rule and rule["tu_ngay"]), str(rule and rule["den_ngay"])])})
        before_line = ""
        for line in lines:
            # The head of a sheet or a Word table: the row above the first one with values.
            if " | " in line and not re.search(r"\d{6}", line) and "✓" not in line and "✗" not in line:
                before_line = line
            elif " | " not in line:
                before_line = ""
            taken = []
            for kind, shape in shapes:
                for m in shape.finditer(line):
                    if any(m.start() < b and a < m.end() for a, b in taken):
                        continue
                    raw = re.sub(r"[ .-]", "", m[0])
                    if kind == "CCCD" and not 1 <= int(raw[:3]) <= 96:
                        taken.append(m.span())
                        continue
                    if kind == "SDT" and (raw[3] if raw.startswith("+84") else raw[1]) not in "35789":
                        continue
                    taken.append(m.span())
                    # The label of a value in a csv stands in the head line, elsewhere on the same line.
                    column = ""
                    if path.lower().endswith(".csv") and line != head:
                        names, cells = head.split(","), line.split(",")
                        spot = line[:m.start()].count(",")
                        column = names[spot] if spot < len(names) and len(cells) >= spot else ""
                    elif before_line and before_line.count(" | ") == line.count(" | ") >= 1:
                        column = before_line.split(" | ")[line[:m.start()].count(" | ")] + " " + line[:m.start()]
                    before = (column or line[:m.start()]).casefold()
                    label = re.split(r"[;,]\s|·", before)[-1]
                    why = ("được miễn trừ" if raw.upper() in exempt or raw.replace("+84", "0") in exempt
                           else "mã số thuế" if kind == "SDT" and re.search(r"mst|mã số thuế|ma_so_thue|mã số doanh nghiệp", label)
                           else "dòng bị gạch, ✗, hủy hoặc mẫu thử" if _BO.search(line) else "")
                    found.append({"loai": kind, "gia_tri": m[0], "hieu_luc": not why, "ly_do": why, "dong": line.strip()[:160]
                                  + (" (tệp có chữ MẪU THỬ, kiểm tra lại)" if whole and not why else "") + (" (hai lần đọc ảnh khác nhau, nhìn lại)" if unsure else "")})
        out[path.removeprefix(base)] = found
    return out


def sao_luu(thu_muc="/app/backup", moc=None, dinh_chi=(), bo_duoi=(".tmp", ".bak")):
    """State of a backup folder (muc_luc.csv and .tar.gz packages) at the date `moc`:
    {'ban_hong': [files whose SHA-256 differs, created up to moc], 'chuoi': [files applied, in order], 'bo': {file: reason}, 'tep': {path: bytes}}.
    Only ONE chain counts: the newest valid TOAN_PHAN up to moc, then its GIA_TANG children one after another until one is broken, suspended or later than moc.
    A broken or suspended TOAN_PHAN falls back to the TOAN_PHAN before it. .wh.<name> deletes <name>. dinh_chi: files suspended (✗) by the logs."""
    import csv
    import hashlib
    import tarfile
    from pathlib import Path
    folder, limit = Path(thu_muc), ngay(moc)
    with open(folder / "muc_luc.csv", encoding="utf-8-sig", newline="") as f:
        head = f.readline()
        f.seek(0)
        rows = list(csv.DictReader(f, delimiter=";" if ";" in head else ","))
    for row in rows:
        row["ngay"] = ngay(row["ngay_tao"])
        path = folder / row["tep"]
        row["hong"] = not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"].strip().lower()
    stop, why = {str(x).strip() for x in dinh_chi}, {}
    for row in rows:
        why[row["tep"]] = ("sau mốc" if row["ngay"] > limit else "sai SHA-256" if row["hong"] else "đình chỉ lưu hành ✗" if row["tep"] in stop or row["ma_goi"] in stop else "")
    chain = []
    for full in sorted((r for r in rows if r["loai"] == "TOAN_PHAN"), key=lambda r: r["ngay"], reverse=True):
        if not why[full["tep"]]:
            chain = [full]
            break
    while chain:
        children = sorted((r for r in rows if r["goi_cha"].strip() == chain[-1]["ma_goi"]), key=lambda r: r["ngay"])
        good = [r for r in children if not why[r["tep"]]]
        if not good:
            break
        chain.append(good[0])
    state = {}
    for row in chain:
        with tarfile.open(folder / row["tep"]) as pack:
            files = {m.name.removeprefix("./"): pack.extractfile(m).read() for m in pack.getmembers() if m.isfile()}
        for name in files:
            parent, _, last = name.rpartition("/")
            if last.startswith(".wh."):
                gone = (parent + "/" if parent else "") + last[4:]
                for old in [k for k in state if k == gone or k.startswith(gone + "/")]:
                    del state[old]
        state.update({n: d for n, d in files.items() if not n.rpartition("/")[2].startswith(".wh.")})
    used = [r["tep"] for r in chain]
    return {"ban_hong": sorted(r["tep"] for r in rows if r["hong"] and r["ngay"] <= limit), "chuoi": used,
            "bo": {t: w or "thuộc chuỗi cũ hoặc mồ côi" for t, w in why.items() if t not in used},
            "tep": {n: d for n, d in sorted(state.items()) if not n.endswith(tuple(bo_duoi))}}


_LUC = re.compile(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)|(\d\d)[/.-](\d\d)[/.-](\d{4})[T ](\d\d):(\d\d):(\d\d)")
_MUI = re.compile(r"^(?:[.,]\d+)?\s*(Z|UTC|GMT|ICT|[+-]\d\d:?\d\d)(?![\w:])|\btz\W{1,4}(Z|UTC|GMT|ICT|[+-]\d\d:?\d\d)", re.I)
_MUC = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|CRITICAL|FATAL)\b(?!-)")


def nhat_ky(root, mac_dinh=7):
    """Every record of the log files below root (also .gz and rotated ones), oldest first, repeated lines only once:
    [{'luc': datetime in UTC+7, 'muc', 'dich_vu', 'ma', 'dong', 'them': [continuation lines], 'tep', 'lan'}].
    Reads ISO, dd/mm/yyyy, JSON and key=value lines and converts every zone (Z, UTC, +0000, +07:00, tz=...). mac_dinh: hours of lines without a zone."""
    import gzip
    import json
    from pathlib import Path
    records, unread = {}, []
    files = [p for p in sorted(Path(root).rglob("*")) if p.is_file()] if Path(root).is_dir() else [Path(root)]
    for path in files:
        data = path.read_bytes()
        text = (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode("utf8", "replace")
        last = None
        for line in text.splitlines():
            if not line.strip():
                continue
            when = _LUC.search(line[:160])
            if line[:1].isspace() or not when:
                if last is not None:
                    if line not in last["them"]:
                        last["them"].append(line)
                else:
                    unread.append(f"{path.name}: {line[:90]}")
                continue
            g = when.groups()
            y, mo, d, h, mi, s = map(int, g[:6] if g[0] else (g[8], g[7], g[6], g[9], g[10], g[11]))
            zone = _MUI.search(line[when.end():])
            name = ((zone[1] or zone[2]) if zone else "").upper()
            if name in ("Z", "UTC", "GMT"):
                shift = 0
            elif name[:1] in ("+", "-"):
                digits = name[1:].replace(":", "")
                shift = (int(digits[:2]) + int(digits[2:]) / 60) * (1 if name[0] == "+" else -1)
            else:
                shift = 7 if name == "ICT" else mac_dinh
            moment = datetime(y, mo, d, h, mi, s) + timedelta(hours=7 - shift)
            fields = {}
            if line.lstrip().startswith("{"):
                try:
                    fields = json.loads(line)
                except ValueError:
                    pass
            if not fields:
                fields = {k: v.strip('"') for k, v in re.findall(r'\b(\w+)=("[^"]*"|\S+)', line)}
            low = {k.lower(): v for k, v in fields.items()}
            level = next((str(low[k]).upper() for k in ("severity", "level", "lvl", "muc") if low.get(k)), "")
            rest = line[when.end():]
            mark = _MUC.search(rest)
            level = level or (mark[1] if mark else "")
            service = next((str(low[k]) for k in ("service", "svc", "app", "component", "dich_vu") if low.get(k)), "")
            if not service and mark:
                word = re.match(r"[\s\]:|-]*\[?([\w.-]+)", rest[mark.end():])
                service = word[1] if word else ""
            code = re.search(r"\b(?:ERR|ERROR|E)-?\d{2,}\b", line)
            key = (moment, line.strip())
            if key in records:
                records[key]["lan"] += 1
                last = {"them": list(records[key]["them"])}
                continue
            last = records[key] = {"luc": moment, "muc": {"ERR": "ERROR", "WARNING": "WARN"}.get(level, level), "dich_vu": service, "ma": code[0] if code else "",
                                   "dong": line.strip(), "them": [], "tep": path.name, "lan": 1}
    if unread:
        print(f"nhat_ky: {len(unread)} dòng không đọc được, ví dụ {unread[:3]}")
    return sorted(records.values(), key=lambda r: r["luc"])


def khoang_trong(gio_co, tu=0, den=23, it_nhat=2):
    """Runs of missing hours: khoang_trong({0, 1, 5, 6}, 0, 6) = [(2, 4)]. First and last missing hour, both included, of runs of at least `it_nhat` hours."""
    out, start = [], None
    for hour in range(tu, den + 2):
        if hour <= den and hour not in gio_co:
            start = hour if start is None else start
        elif start is not None:
            if hour - start >= it_nhat:
                out.append((start, hour - 1))
            start = None
    return out


def chi_phi_noi_nhan(noi_nhan, bao_gia):
    """Tổng chi phí giao đủ cho từng nơi nhận, tính RIÊNG từng nơi: số kiện làm tròn lên, giảm giá theo số kiện của nơi đó, phí giao theo tiền hàng sau giảm của nơi đó.
    noi_nhan = {"Kho A": 21, ...} số chiếc; bao_gia = {"MÃ": dict(chiec_moi_kien=6, gia_kien=7680000, giam_tu_kien=4, giam_phan_tram=4, phi_giao=1200000, mien_phi_tu=21000000), ...}.
    In từng bước, trả về [(tổng, mã), ...] từ thấp đến cao, bằng nhau thì mã nhỏ trước."""
    from fractions import Fraction
    ket_qua = []
    bao_gia = {ma: dict(b) for ma, b in bao_gia.items()}
    for ma, b in bao_gia.items():
        ghi = str(b.get("giam_phan_tram") or 0).replace(",", ".").strip()
        muc = Fraction(ghi.rstrip("% "))
        if 0 < muc < 1 and not ghi.endswith("%"):
            # Four percent or four hundredths of a percent: only the quotation can tell.
            raise ValueError(f"{ma}: giam_phan_tram={ghi} chưa rõ. Báo giá ghi {float(muc * 100):g}% thì truyền {float(muc * 100):g}, ghi {ghi}% thì truyền '{ghi}%'")
        b["giam_phan_tram"] = str(float(muc))
        tong = 0
        for noi, chiec in noi_nhan.items():
            kien = -(-int(chiec) // int(b["chiec_moi_kien"]))
            hang = Fraction(kien * int(b["gia_kien"]))
            co_giam = bool(b.get("giam_tu_kien")) and kien >= b["giam_tu_kien"]
            if co_giam:
                hang = hang * (100 - Fraction(str(b.get("giam_phan_tram", 0)))) / 100
            mien = b.get("mien_phi_tu") is not None and hang >= b["mien_phi_tu"]
            phi = 0 if mien else int(b.get("phi_giao", 0))
            tong += hang + phi
            print(f"{ma} | {noi}: {chiec} chiếc = {kien} kiện | {'có' if co_giam else 'không'} giảm | tiền hàng {float(hang):,.0f} | phí giao {phi:,}")
        tong = int(tong) if tong == int(tong) else float(tong)
        ket_qua.append((tong, ma))
        print(f"{ma} | TỔNG {tong:,}")
    ket_qua.sort()
    print("Thấp nhất:", ket_qua[0][1], ket_qua[0][0], "(chỉ đưa báo giá HỢP LỆ vào)")
    return ket_qua


def con_giao(don_goc, ma_don, phu_luc, so_giao, ngay_xu_ly, kho_goc="TRU_SO"):
    """Phần còn giao {mã hàng: số lượng} của một đơn gốc theo phụ lục điều chỉnh và sổ giao hàng.
    don_goc = {"MÃ HÀNG": số lượng in trên đơn PDF, bỏ dòng ✗ hoặc bị gạch}, đều thuộc kho_goc. phu_luc = đường dẫn PL-*.csv (sku,kho,lan,hieu_luc,duyet,so_luong_chot).
    so_giao = đường dẫn xlsx có sheet 'Sổ giao hàng' (Đơn gốc, Mã hàng, Kho, Trạng thái, Ngày, Số lượng).
    Xét lan tăng dần, bỏ DU_THAO và dòng hiệu lực sau ngày xử lý; DA_CHOT thay số của đúng (mã, kho); HUY_DIEU_CHINH bỏ lần chốt gần nhất, quay về mức trước đó;
    chỉ trừ DA_NHAN tới ngày xử lý, khớp đúng Đơn gốc, mã và kho; không âm; rồi cộng các kho."""
    import csv
    from openpyxl import load_workbook
    han = ngay(ngay_xu_ly)
    muc = {(ma, kho_goc): [so(luong)] for ma, luong in don_goc.items()}
    with open(phu_luc, encoding="utf-8-sig", newline="") as tep:
        dong = sorted(csv.DictReader(tep), key=lambda r: int(r["lan"]))
    for r in dong:
        cap, duyet = (r["sku"].strip(), r["kho"].strip()), r["duyet"].strip()
        if duyet not in ("DA_CHOT", "HUY_DIEU_CHINH") or ngay(r["hieu_luc"]) > han:
            print(f"bỏ {cap} lần {r['lan']} {duyet} hiệu lực {r['hieu_luc']}")
            continue
        lich_su = muc.setdefault(cap, [0])
        if duyet == "DA_CHOT":
            lich_su.append(so(r["so_luong_chot"]))
        elif len(lich_su) > 1:
            lich_su.pop()
    con = {cap: lich_su[-1] for cap, lich_su in muc.items()}
    trang = load_workbook(so_giao, data_only=True)["Sổ giao hàng"]
    for don, ma, kho, trang_thai, luc, luong in (h[:6] for h in trang.iter_rows(min_row=2, values_only=True) if h[0]):
        cap = (str(ma).strip(), str(kho).strip())
        if str(don).strip() == ma_don and str(trang_thai).strip() == "DA_NHAN" and ngay(luc) <= han and cap in con:
            con[cap] -= so(luong)
        else:
            print(f"không trừ {don} {ma} {kho} {trang_thai} {luc} {luong}")
    ket_qua = {}
    for (ma, kho), luong in con.items():
        print(f"{ma} | {kho} | còn {max(0, luong)}")
        ket_qua[ma] = ket_qua.get(ma, 0) + max(0, luong)
    ket_qua = {ma: luong for ma, luong in ket_qua.items() if luong}
    print("CÒN GIAO:", ket_qua)
    return ket_qua


def gan_dung(name, space):
    """The function whose name is meant: con_gai -> con_giao."""
    from difflib import get_close_matches
    close = [] if name.startswith("_") else get_close_matches(name, [k for k, v in space.items() if callable(v) and not k.startswith("_")], 1, 0.8)
    if not close:
        raise AttributeError(f"không có hàm {name!r}. Có: " + ", ".join(sorted(k for k, v in space.items() if callable(v) and getattr(v, "__module__", "") in ("tien_ich", "web"))))
    print(f"Không có hàm {name!r}, dùng {close[0]!r}.")
    return space[close[0]]


def __getattr__(name):
    return gan_dung(name, globals())
