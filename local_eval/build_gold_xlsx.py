"""Đáp án các bài bảng tính d2. Ghi chú tự do được đọc và phân loại bằng tay; ghi chú lạ thì dừng."""
import json, re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import openpyxl
H = Path(__file__).parent
T = H.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
load = lambda t: openpyxl.load_workbook(T / t / "environment/files/data.xlsx")
code = lambda s: re.sub(r"[\s-]", "", str(s)).upper()
def money(v):
    if v is None or str(v).strip() in ("", "-"): return 0
    return v if isinstance(v, (int, float)) else int(re.sub(r"[.\sđ]", "", v))
def day(v):
    if isinstance(v, datetime): return v
    v = v.strip().replace("-", "/")
    return datetime.strptime(v, "%Y/%m/%d" if re.match(r"\d{4}/", v) else "%d/%m/%Y")
gold = {}
def put(task, cells, sheet, **kw): gold[task] = {"xlsx": {"file": "data.xlsx", "source": "data.xlsx", "sheet": sheet, "cells": cells, **kw}}

# cộng theo tháng
t = "d2.cong-theo-thang.s0100"; w = load(t).active
BO = {"Ứng trước công tác phí, chờ hoàn ứng", "Chi hộ khách hàng, không phải chi phí công ty", "Tạm ứng cho nhân viên, chưa quyết toán", "Chi hộ đối tác - sẽ thu lại"}
CONG = {None, "Thanh toán chuyển khoản", "Hoàn ứng xong, chi phí của phòng", "Bổ sung chứng từ", "Đã duyệt", "Không phải chi hộ", "Đã quyết toán tạm ứng, tính vào chi phí"}
rows, huy, seen = [], set(), set()
for r in w.iter_rows(min_row=11, max_col=7, values_only=True):
    if r[1] is None: huy.add(code(re.search(r"PC[\s-]*\d+", r[6])[0]))
    else:
        assert r[6] in BO | CONG, r[6]; rows.append(r)
assert huy == {"PC0328", "PC0335", "PC0341"}
tong = defaultdict(int)
for r in rows:
    c = code(r[1])
    if c in seen or c in huy: continue
    seen.add(c)
    if r[6] in BO: continue
    d = day(r[0]); ky = d if d.day <= 25 else (d.replace(day=1) + timedelta(days=32))
    for i in range(4): tong[ky.strftime("%m/%Y"), i] += money(r[2 + i])
put(t, {f"{'CDEF'[i]}{n}": tong[w[f"A{n}"].value, i] for n in range(2, 9) for i in range(4)}, "Sổ chi")

# lớn nhất theo nhóm
t = "d2.max-theo-nhom.s0100"; b = load(t); w = b["Doanh thu"]
TAM = {"Số tạm, chờ chốt", "Số tạm tính", "Tạm tính - chờ chốt"}
DC = {"Ghi bổ sung hóa đơn sót", "Giảm trừ chiết khấu cuối tháng", "Điều chỉnh tăng"}
THUONG = {None, "Đã đối chiếu", "Kế toán chi nhánh gửi", "Hết tạm tính, số chính thức", "Không có điều chỉnh"}
ym = lambda s: (lambda m: (int(m[2]), int(m[1])))(re.search(r"(\d+)/(\d{4})", s))
rate = {ym(r[0]): r[1] for r in b["Tỷ giá"].iter_rows(min_row=2, values_only=True)}
goc, dc = {}, defaultdict(int)
for n in range(2, w.max_row + 1):
    a, v, m, note = (w.cell(n, c).value for c in range(1, 5))
    assert note in TAM | DC | THUONG, note
    if note in TAM: continue
    a, m = code(a), ym(m)
    v = int(v.replace("USD", "").replace(".", "")) * rate[m] if isinstance(v, str) and "USD" in v else money(v)
    if note in DC: dc[a, m] += v
    else: assert (a, m) not in goc; goc[a, m] = [n, v]
for k, v in dc.items(): goc[k][1] += v
for old, new, start in b["Sáp nhập"].iter_rows(min_row=2, values_only=True):
    for k in [k for k in goc if k[0] == old and k[1] >= ym(start)]: goc[new, k[1]][1] += goc.pop(k)[1]
best = {}
for (a, _), (n, v) in sorted(goc.items(), key=lambda x: x[1][0]):
    if a not in best or v > best[a][1]: best[a] = (n, v)
ghi = dict(best.values())
put(t, {f"E{n}": ghi.get(n) for n in range(2, w.max_row + 1)}, "Doanh thu")

# tách thành dòng
t = "d2.tach-thanh-dong.s0100"; w = load(t)["Dữ liệu"]
BO = {"hủy", "Huỷ", "khách bỏ", "không chốt được", "đã rút", "khách đổi ý", "bỏ - lên đơn mới", "không thành"}
GIU = {None, "COD", "khách định hủy nhưng đã giữ lại", "KH hỏi hủy - đã thuyết phục giữ", "giao lại lần 2", "xuất VAT", "giao chiều", "đã giao - không rút"}
out = []
for nv, o in w.iter_rows(max_col=2, values_only=True):
    got = []
    for p in re.split(r"[\n,;]", o or ""):
        if not p.strip(): continue
        m = re.fullmatch(r"\s*(?:[ĐD]H-?|#)?(\d+)\s*(?:\((.*)\))?\s*", p); assert m and m[2] in BO | GIU, p
        if m[2] not in BO and int(m[1]) not in got: got.append(int(m[1]))
    out += [(nv, x) for x in got or [None]]
put(t, {f"{c}{n}": v for n, r in enumerate(out, 2) for c, v in zip("AB", r)}, "Kết quả", max_row=len(out) + 1)

# điền giá trị
t = "d2.dien-gia-tri.s0100"; b = load(t); w = b["Bảng điểm"]; S, lop = [], None
for r in w.iter_rows(min_row=2, values_only=True):
    lop = r[1] or lop; S.append(dict(ten=r[0], lop=lop, ma=r[2], a=r[3], b=r[4], c=r[5]))
def ai(ten, lop): x = [s for s in S if (s["ten"], s["lop"]) == (ten, lop)]; assert len(x) == 1; return x[0]
ai("Lý Tuấn Thái", "K12")["a"] = 10
for s in S:
    if s["lop"] == "K20" and s["b"] is None and s["a"] != 0: s["b"] = 0
full = [s for s in S if s["lop"] == "K21" and None not in (s["a"], s["b"], s["c"])]
top = max(s["a"] + s["b"] + s["c"] for s in full); x = [s for s in full if s["a"] + s["b"] + s["c"] == top]; assert len(x) == 1; x[0]["c"] = 10
s = ai("Bùi Ngọc Uyên", "K21"); s["c"] = min(10, s["c"] + 1)
for s in S:
    if s["lop"] == "K20" and s["a"] is not None and s["a"] < 5: s["a"] += 1
for s in S:
    if None not in (s["a"], s["b"], s["c"]) and s["a"] >= 6 and s["c"] <= 3: s["c"] = s["a"]
DUYET = {"Đã duyệt áp dụng", "Chấp thuận nâng điểm theo biên bản chấm lại", "Không hủy phiếu, giữ hiệu lực điều chỉnh", "Đề nghị hủy bị bác, chấp thuận sửa điểm", "Đồng ý cập nhật, đã ký xác nhận", "Hiệu trưởng đã ký duyệt điều chỉnh"}
for d, ma, diem, tt in sorted(b["Phiếu phúc khảo"].iter_rows(min_row=2, values_only=True), key=lambda r: day(r[0])):
    if tt in DUYET: next(s for s in S if s["ma"] == code(ma).replace("HV", "HV-"))["b"] = diem
put(t, {f"{c}{n}": s[k] for n, s in enumerate(S, 2) for c, k in zip("DEF", "abc")}, "Bảng điểm")

(H / "gold_xlsx.json").write_text(json.dumps(gold, ensure_ascii=False, indent=1), "utf8")
for k, g in gold.items(): print(k, {a: v for a, v in g["xlsx"]["cells"].items() if v is not None})
