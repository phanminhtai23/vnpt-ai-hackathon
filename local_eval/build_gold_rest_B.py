"""Đáp án tham khảo nhóm B (d2, d4). Ghi chú, thư và ảnh được đọc bằng mắt; ghi chú lạ thì dừng."""
import json, re
from collections import defaultdict
from datetime import date, datetime, timedelta
from fractions import Fraction as F
from pathlib import Path
import openpyxl
H = Path(__file__).parent; T = H.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
load = lambda t, f="data": openpyxl.load_workbook(T / t / f"environment/files/{f}.xlsx")
code = lambda s: re.sub(r"[\s-]", "", str(s)).upper()
tron = lambda x: int(x + F(1, 2)) if x >= 0 else 0
def money(v):
    if v is None or str(v).strip() in ("", "-"): return 0
    return v if isinstance(v, (int, float)) else int(re.sub(r"[.\sđ]", "", v))
def day(v):
    if isinstance(v, datetime): return v
    v = v.strip().replace("-", "/")
    return datetime.strptime(v, "%Y/%m/%d" if re.match(r"\d{4}/", v) else "%d/%m/%Y")
gold = {}
def put(task, cells, sheet, **kw): gold[task] = {"xlsx": {"file": "data.xlsx", "source": "data.xlsx", "sheet": sheet, "cells": cells, **kw}}

# bảng lương 09/2026: lễ 01/09 và 02/09; phụ cấp trách nhiệm 800.000
t = "d2.bang-cong-luong.s0101"; b = load(t, "cham_cong"); N = 30; le = {1, 2}
ot = {r[0]: r[2:2 + N] for r in b["Làm thêm giờ"].iter_rows(min_row=3, values_only=True)}
chuan = sum(date(2026, 9, d).weekday() < 5 for d in range(1, N + 1)); rows = []
for r in b["Chấm công"].iter_rows(min_row=3, values_only=True):
    nv, ten, chuc, loai, lcb, phu = r[:6]; cc = r[6:6 + N]; muon = r[6 + N]; thu = loai == "Thử việc"
    assert set(cc) <= {"X", "P", "L", "KL", None} and loai in ("Thử việc", "Chính thức")
    assert all((c is None) == (date(2026, 9, d).weekday() > 4) for d, c in enumerate(cc, 1))
    x, p, l = (cc.count(k) for k in ("X", "P", "L")); hs = F(85, 100) if thu else 1
    luong = tron(F(lcb * (x + p + l), chuan) * hs); gio = F(lcb, chuan * 8); g = [h or 0 for h in ot[nv]]
    he = [3 if d in le else 2 if date(2026, 9, d).weekday() > 4 else F(3, 2) for d in range(1, N + 1)]
    them = tron(gio * sum(h * k for h, k in zip(g, he)) * hs)
    tn = 800_000 if chuc == "Trưởng nhóm" and not thu and 2 * (x + p) >= chuan else 0; pc = 40_000 * x + tn
    bh = 0 if thu else tron(F(lcb * 105, 1000)); tong = luong + them + pc
    if thu: thue = tron(F(tong, 10)) if tong >= 2_000_000 else 0
    else:
        tt = max(0, luong + gio * sum(g) + tn - bh - 15_500_000 - 6_200_000 * phu); thue, duoi = F(0), 0
        for tren, ts in ((5, 5), (10, 10), (18, 15), (32, 20), (52, 25), (80, 30), (10**6, 35)):
            thue += max(0, min(tt, tren * 10**6) - duoi) * F(ts, 100); duoi = tren * 10**6
        thue = tron(thue)
    kt = 50_000 * max(0, muon - 2) + bh + thue; rows.append([nv, luong, them, pc, kt, tong - kt])
gold[t] = {"table": {"file": "bang_luong.xlsx", "header": ["Mã NV", "Lương theo công", "Làm thêm", "Phụ cấp", "Khấu trừ", "Thực lĩnh"], "rows": rows}}

# thanh toán NCC, kết luận đọc từ thư: (tạm giữ còn hiệu lực, hóa đơn thay thế, nghiệm thu bổ sung, miễn phạt hợp lệ)
# s0101: DN05 đã giải tỏa; DN08 bị thu hồi nghiệm thu; DN12 do PGĐ ký trong hạn, 50 triệu; DN06 sai người ký.
# s0102: DN02 đã giải tỏa; DN06 vượt 75 triệu; DN04 ngoài hạn ủy quyền; DN07 sai người ký.
for t, (GIU, THAY, NGHIEM, MIEN) in {"d2.duyet-thanh-toan-ncc.s0101": ({"DN01"}, {"DN11"}, {"DN03"}, {"DN12"}),
                                     "d2.duyet-thanh-toan-ncc.s0102": ({"DN05"}, {"DN03"}, {"DN08"}, set())}.items():
    b = load(t, "de_nghi_tt"); tab = lambda s: {r[0]: r[1:] for r in b[s].iter_rows(min_row=2, values_only=True)}
    hd, nt = tab("Hợp đồng"), tab("Nghiệm thu"); inv = {r[1]: r[2] for r in b["Hóa đơn"].iter_rows(min_row=2, values_only=True)}; out = []
    for dn, (h, ncc, gt, tu, _) in tab("Đề nghị").items():
        loai, han, giao = hd[h]; tre = (day(giao) - day(han)).days; assert loai in ("Vật tư phụ", "Thiết bị chính")
        phat = 0 if tre <= 3 or dn in MIEN else min(tre * 2, 10) if loai == "Vật tư phụ" else min(tre * 3, 15)
        ma = "TAM_GIU_CONG_NO" if dn in GIU else "HOA_DON_KHONG_HOP_LE" if inv[h] != "Hợp lệ" and dn not in THAY else "THIEU_NGHIEM_THU" if nt[h][0] != "Đủ" and dn not in NGHIEM else None
        out.append([dn, "TU_CHOI", "0", ma] if ma else [dn, "DUYET", str(max(0, gt * (100 - phat) // 100 - tu)), "DUYET_KHAU_TRU" if phat or tu else "DUYET_DU"])
    gold[t] = {"csv": {"file": "ket_qua.csv", "rows": out, "header": ["Mã đề nghị", "Quyết định", "Số tiền duyệt", "Mã lý do"]}}

# cộng theo tháng
t = "d2.cong-theo-thang.s0101"; w = load(t).active
BO = {"Trả hộ chi nhánh bạn", "Chi hộ đối tác - sẽ thu lại", "Tạm ứng cho nhân viên, chưa quyết toán", "Ứng trước công tác phí, chờ hoàn ứng"}
CONG = {None, "Thanh toán chuyển khoản", "Hoàn ứng xong, chi phí của phòng", "Bổ sung chứng từ", "Đã duyệt", "Không phải chi hộ", "Đã quyết toán tạm ứng, tính vào chi phí"}
ds, huy, seen = [], set(), {}
for r in w.iter_rows(min_row=10, max_col=7, values_only=True):
    if r[1] is None: huy.add(code(re.search(r"PC[\s-]*\d+", r[6])[0]))
    else:
        assert r[6] in BO | CONG, r[6]; ds.append(r)
assert huy == {"PC0107", "PC0108", "PC0121", "PC0124"}
tong = defaultdict(int)
for r in ds:
    c = code(r[1]); d = day(r[0]); v = (d, [money(x) for x in r[2:6]])
    if c in seen: assert seen[c] == v, c; continue
    seen[c] = v
    if c in huy or r[6] in BO: continue
    ky = d if d.day <= 25 else d.replace(day=1) + timedelta(days=32)
    for i in range(4): tong[ky.strftime("%m/%Y"), i] += v[1][i]
put(t, {f"{'CDEF'[i]}{n}": tong[w[f"A{n}"].value, i] for n in range(2, 8) for i in range(4)}, "Sổ chi")

# lớn nhất theo nhóm
t = "d2.max-theo-nhom.s0101"; b = load(t); w = b["Doanh thu"]
TAM = {"Tạm tính", "Số tạm, chờ chốt"}; DC = {"Ghi bổ sung hóa đơn sót", "Bổ sung doanh thu ghi thiếu của tháng"}
THUONG = {None, "Đã đối chiếu", "Kế toán chi nhánh gửi", "Hết tạm tính, số chính thức"}
ym = lambda s: (lambda m: (int(m[2]), int(m[1])))(re.search(r"(\d+)/(\d{4})", s))
rate = {ym(r[0]): r[1] for r in b["Tỷ giá"].iter_rows(min_row=2, values_only=True)}
goc, dc = {}, defaultdict(int)
for n in range(2, w.max_row + 1):
    a, v, m, note = (w.cell(n, c).value for c in range(1, 5)); assert note in TAM | DC | THUONG, note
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
put(t, {f"E{n}": ghi.get(n) for n in sorted(range(2, w.max_row + 1), key=lambda n: n not in ghi)}, "Doanh thu")

# tách thành dòng
t = "d2.tach-thanh-dong.s0101"; w = load(t)["Dữ liệu"]
BO = {"hủy", "Huỷ", "khách bỏ", "không thành", "dừng theo yêu cầu KH", "KH không nhận"}
GIU = {None, "đã giao - không rút", "giao lại lần 2", "không hủy", "hủy phí ship - đơn vẫn giao"}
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
t = "d2.dien-gia-tri.s0101"; b = load(t); w = b["Bảng điểm"]
S = {r[2]: dict(a=r[3], b=r[4], c=r[5]) for r in w.iter_rows(min_row=2, values_only=True)}; assert len(S) == w.max_row - 1
S["HV-4091"]["b"] = 5
S["HV-9771"]["a"] = S["HV-1541"]["a"]
S["HV-3737"]["c"] = min(10, S["HV-3737"]["c"] + 1)
s = S["HV-8318"]; s["c"] = (s["a"] + s["b"] + 1) // 2
for s in S.values():
    if None not in s.values() and s["a"] >= 6 and s["c"] <= 3: s["c"] = s["a"]
DUYET = {"Đã duyệt áp dụng", "Chấp thuận nâng điểm theo biên bản chấm lại", "Không hủy phiếu, giữ hiệu lực điều chỉnh", "Đề nghị hủy bị bác, chấp thuận sửa điểm", "Đồng ý cập nhật, đã ký xác nhận", "Hiệu trưởng đã ký duyệt điều chỉnh"}
KHONG = {"Tạm hoãn xử lý do chưa đối chiếu bài thi", "Hủy phiếu theo đơn xin rút của học viên", "Đã rút đơn phúc khảo, không áp dụng", "Chưa duyệt - chờ phòng Đào tạo ký", "Huỷ do nộp quá thời hạn phúc khảo",
    "Trả lại hồ sơ, giữ nguyên điểm cũ", "Chưa có quyết định duyệt cuối cùng", "Đề nghị duyệt nhưng thiếu chữ ký giáo viên", "Chờ hội đồng duyệt, chưa áp dụng", "Bác yêu cầu sửa điểm, giữ nguyên bài chấm", "Từ chối, không duyệt sửa điểm"}
for d, ma, diem, tt in sorted(b["Phiếu phúc khảo"].iter_rows(min_row=2, values_only=True), key=lambda r: day(r[0])):
    assert tt in DUYET | KHONG, tt
    if tt in DUYET: S[code(ma).replace("HV", "HV-")]["b"] = diem
put(t, {f"{c}{n}": s[k] for n, s in enumerate(S.values(), 2) for c, k in zip("DEF", "abc")}, "Bảng điểm")

# đọc từ ảnh; phiếu 0568 ghi số 32.450.000 nhưng chữ là hai mươi ba triệu bốn trăm năm mươi nghìn
phieu = lambda *r: {"csv": {"file": "phieu_thu.csv", "header": ["so_phieu", "ngay", "nguoi_nop", "so_tien", "ly_do"], "rows": [list(x) for x in r]}}
gold["d4.hoa-don-viet-tay.s0102"] = phieu(("0321", "09/02/2026", "Lê Thị Ngọc Anh", "435000", "Thu tiền bán hàng hóa đơn tháng 2"),
    ("0319", "06/02/2026", "Phạm Đình Mười", "36500000", "Thu tiền bán máy in cũ"), ("0320", "09/02/2026", "Phạm Minh Long", "39800000", "Thu tiền hợp tác kinh doanh"))
gold["d4.hoa-don-viet-tay.s0104"] = phieu(("0570", "23/04/2026", "Phạm Đình Mười", "250000", "Hoàn ứng mua văn phòng phẩm"),
    ("0569", "21/04/2026", "Lê Thị Ngọc Anh", "30650000", "Nộp tiền đặt cọc mua nhà"), ("0568", "20/04/2026", "Trần Duy Tân", "23450000", "Thu tiền bán hàng hóa đơn tháng 4"))
gold["d4.xem-tim-hoa-don.s0103"] = {"form": {"ten_cua_hang": "NHÀ THUỐC Tân Sa", "dia_chi": "không đọc được", "thoi_gian": "20/10/2026 18:10", "tong_tien": 171000}, "unverified_diff": True}

if __name__ == "__main__":
    (H / "gold_rest_B.json").write_text(json.dumps(gold, ensure_ascii=False, indent=1), "utf8")
    for k, g in gold.items():
        print("##", k)
        for x in (g.get("csv") or g.get("table") or {}).get("rows", []): print("  ", *x, sep=" | ")
        if "xlsx" in g: print("  ", {a: v for a, v in g["xlsx"]["cells"].items() if v is not None})
