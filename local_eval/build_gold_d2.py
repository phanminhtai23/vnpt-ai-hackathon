"""Đáp án bảng lương và duyệt thanh toán nhà cung cấp, tính theo từng điều trong quy chế."""
import json
from datetime import date, datetime
from fractions import Fraction as F
from pathlib import Path
import openpyxl
H = Path(__file__).parent; T = H.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
tron = lambda x: int(x + F(1, 2)) if x >= 0 else 0
b = openpyxl.load_workbook(T / "d2.bang-cong-luong.s0100/environment/files/cham_cong.xlsx")
ot = {r[0]: r[2:33] for r in b["Làm thêm giờ"].iter_rows(min_row=3, values_only=True)}
chuan = sum(date(2026, 1, d).weekday() < 5 for d in range(1, 32)); le = {1}
rows = []
for r in b["Chấm công"].iter_rows(min_row=3, values_only=True):
    nv, ten, chuc, loai, lcb, phu = r[:6]; cc = r[6:37]; muon = r[37]; thu = loai == "Thử việc"
    x, p, l = (cc.count(k) for k in ("X", "P", "L")); hs = F(85, 100) if thu else 1
    luong = tron(F(lcb * (x + p + l), chuan) * hs); gio = F(lcb, chuan * 8); g = [h or 0 for h in ot[nv]]
    he = [3 if d in le else 2 if date(2026, 1, d).weekday() > 4 else F(3, 2) for d in range(1, 32)]
    them = tron(gio * sum(h * k for h, k in zip(g, he)) * hs)
    tn = 1_000_000 if chuc == "Trưởng nhóm" and not thu and 2 * (x + p) >= chuan else 0; pc = 40_000 * x + tn
    bh = 0 if thu else tron(F(lcb * 105, 1000)); tong = luong + them + pc
    if thu: thue = tron(F(tong, 10)) if tong >= 2_000_000 else 0
    else:
        tt = max(0, luong + gio * sum(g) + tn - bh - 15_500_000 - 6_200_000 * phu); thue, duoi = F(0), 0
        for tren, ts in ((5, 5), (10, 10), (18, 15), (32, 20), (52, 25), (80, 30), (10**6, 35)):
            thue += max(0, min(tt, tren * 10**6) - duoi) * F(ts, 100); duoi = tren * 10**6
        thue = tron(thue)
    kt = 50_000 * max(0, muon - 2) + bh + thue; rows.append([nv, luong, them, pc, kt, tong - kt])
gold = {"d2.bang-cong-luong.s0100": {"table": {"file": "bang_luong.xlsx", "header": ["Mã NV", "Lương theo công", "Làm thêm", "Phụ cấp", "Khấu trừ", "Thực lĩnh"], "rows": rows}}}

b = openpyxl.load_workbook(T / "d2.duyet-thanh-toan-ncc.s0100/environment/files/de_nghi_tt.xlsx")
tab = lambda s: {r[0]: r[1:] for r in b[s].iter_rows(min_row=2, values_only=True)}
hd, nt = tab("Hợp đồng"), tab("Nghiệm thu"); inv = {r[1]: r[2] for r in b["Hóa đơn"].iter_rows(min_row=2, values_only=True)}
# Kết luận đọc từ 13 thư: DN09 đã giải tỏa; DN10 có hóa đơn thay thế; DN08 nghiệm thu bổ sung do Trưởng ban QLDA;
# không có miễn phạt nào hợp lệ (DN02 ngoài hạn ủy quyền, DN07 sai người ký, DN11 vượt 75 triệu).
GIU, THAY, NGHIEM = {"DN06"}, {"DN10"}, {"DN08"}
ngay = lambda s: datetime.strptime(s, "%d/%m/%Y"); out = []
for dn, (h, ncc, gt, tu, _) in tab("Đề nghị").items():
    loai, han, giao = hd[h]; tre = (ngay(giao) - ngay(han)).days
    phat = 0 if tre <= 3 else min(tre * 2, 10) if loai == "Vật tư phụ" else min(tre * 3, 15)
    ma = "TAM_GIU_CONG_NO" if dn in GIU else "HOA_DON_KHONG_HOP_LE" if inv[h] != "Hợp lệ" and dn not in THAY else "THIEU_NGHIEM_THU" if nt[h][0] != "Đủ" and dn not in NGHIEM else None
    out.append([dn, "TU_CHOI", "0", ma] if ma else [dn, "DUYET", str(max(0, gt * (100 - phat) // 100 - tu)), "DUYET_KHAU_TRU" if phat or tu else "DUYET_DU"])
gold["d2.duyet-thanh-toan-ncc.s0100"] = {"csv": {"file": "ket_qua.csv", "rows": out, "header": ["Mã đề nghị", "Quyết định", "Số tiền duyệt", "Mã lý do"]}}
(H / "gold_d2.json").write_text(json.dumps(gold, ensure_ascii=False, indent=1), "utf8"); print(chuan); [print(*r) for r in rows + out]
