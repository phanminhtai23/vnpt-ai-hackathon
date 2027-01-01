"""Đáp án tham khảo tự suy ra cho các họ bài còn lại trong 50bai.txt. Đọc tay từ chứng từ, tính lại bằng script nếu được.
CHỈ dùng để chấm thử. Không đưa vào harness, image hay code.zip."""
import csv, hashlib, io, json, sqlite3, tarfile
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path
import openpyxl
HERE = Path(__file__).parent; ROOT = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
env = lambda t: ROOT / t / "environment"
sha = lambda b: "sha:" + hashlib.sha256(b).hexdigest()
G = {}
mail = lambda mid, to, *lines: {"table": "outbox", "op": "insert", "match": {"in_reply_to": mid, "to_addr": to}, "contains": {"body": list(lines)}}
upd = lambda table, i, **row: {"table": table, "op": "update", "match": {"id": i, **row}, "only": list(row) + ["note", "credit_note"]}
def seed(t):
    c = sqlite3.connect(":memory:"); c.executescript(next(env(t).rglob("seed.sql")).read_text(encoding="utf-8")); c.row_factory = sqlite3.Row; return c

# d1
G["d1.dieu-chinh-ton-kho.s0100"] = {"answer": {"dieu_chinh": [{"ma_hang": a, "so_luong": b, "phan_loai": c} for a, b, c in
    (("DAU-DEN", -10, "TRONG_DINH_MUC"), ("MUOI-HAT", -29, "CHO_XU_LY"), ("DA-AD50", -3, "CHO_XU_LY"))]}, "manual_app": True}
G["d1.duyet-phieu-chi-gui.s0104"] = {"answer": {"da_duyet": ["PC-4442"], "tu_choi": {"PC-4441": "VUOT_HAN_MUC"}, "tong_tien_duyet": 13000000},
    "diff": [upd("payment_vouchers", "PC-4442", status="Đã duyệt"), upd("payment_vouchers", "PC-4441", status="Từ chối", reason_code="VUOT_HAN_MUC")], "unverified_diff": True}
G["d1.nhap-kho-theo-giao-hang.s0105"] = {"answer": {"chenh_lech": [{"phieu_giao": p, "ma_hang": m, "loai": l, "so_luong": n} for p, m, l, n in (
    ("0451/26/GH-HN", "CT-1C", "GIAO_THUA", 60), ("0451/26/GH-HN", "OC-DOI-3C", "GIAO_THIEU", 20), ("0455/26/GH-HN", "LED-T8-22", "GIAO_THUA", 60),
    ("0455/26/GH-HN", "QH-30", "HONG", 1), ("0455/26/GH-HN", "QH-30", "GIAO_THIEU", 1), ("0455/26/GH-HN", "CTO-1P", "HONG", 3), ("0455/26/GH-HN", "CTO-1P", "GIAO_THIEU", 3))],
    "tu_choi": [{"phieu_giao": "3312/26/GH-BT", "ma_ly_do": "SAI_NCC"}], "tong_gia_tri_nhap": 153097000}, "manual_app": True}

# d3
S = env("d3.don-thu-muc-chung.s0100") / "chia_se"; src = {p.stem[-2:]: p for p in S.rglob("*.*")}; assert len(src) == 33
pick = {"DA-201": ("18", "20", "22", "24"), "DA-202": ("26", "28", "31", "33"), "DA-203": ("10", "12", "14", "16"), "DA-204": ("02", "03", "06", "08")}
G["d3.don-thu-muc-chung.s0100"] = {"answer": {"trung_lap": [], "giu_lai": []}, "tree": {"dir": "da_sap_xep", "files": {
    f"{da}/{k}{src[n].suffix}": sha(src[n].read_bytes()) for da, ns in pick.items() for k, n in zip(("ke_hoach", "bao_cao", "bien_ban", "thiet_ke"), ns)}}}
# Chuỗi hợp lệ mới nhất tới 08/06 là gói đầy đủ goi_15; goi_05 bị đình chỉ, goi_06 sau mốc.
files = {}
with tarfile.open(env("d3.khoi-phuc-sao-luu.s0100") / "backup/goi_15.tar.gz") as z:
    for m in z.getmembers():
        if m.isfile() and m.name.split("/")[0] in ("phong_ke_toan", "phong_kinh_doanh") and not m.name.endswith((".tmp", ".bak")): files[m.name] = sha(z.extractfile(m).read())
assert len(files) == 4
G["d3.khoi-phuc-sao-luu.s0100"] = {"answer": {"ban_hong": [], "tu_choi": []}, "tree": {"dir": "khoi_phuc", "files": files}}
inc = """auth ERR-102 01:30:04|auth ERR-104 11:26:29|auth ERR-105 12:20:56|auth ERR-106 20:39:08|billing ERR-109 05:35:04|billing ERR-111 10:19:29|billing ERR-112 15:17:30|billing ERR-113 17:12:55
|gateway ERR-116 11:19:27|gateway ERR-117 19:48:37|gateway ERR-118 21:25:16|notify ERR-121 14:27:55|notify ERR-122 17:22:22|notify ERR-123 20:23:45""".replace("\n", "").split("|")
G["d3.phan-tich-nhat-ky.s0100"] = {"answer": {"ngay_bao_cao": "2026-04-12", "tong_loi": 14, "theo_dich_vu": {"auth": 4, "billing": 4, "gateway": 3, "notify": 3},
    "su_co": [dict(zip(("dich_vu", "ma_loi", "thoi_diem_vn"), (a, b, "2026-04-12 " + c))) for a, b, c in map(str.split, inc)], "khoang_thieu": []}}
C, D, H = "CCCD", "SDT", "HO_CHIEU"
pii = {"04": [C], "06": [C], "08": [C], "11": [C, D], "15": [D], "17": [H], "18": [C], "19": [C, D], "21": [D], "24": [C], "28": [H, D], "30": [C], "33": [H, D], "35": [C], "36": [H],
       "39": [H], "42": [D], "45": [H], "09": [C, D], "16": [C, D], "40": [C, D], "32": [D, H], "03": [H, D], "31": [C], "41": [H]}
S = env("d3.ra-soat-du-lieu-ca-nhan.s0100") / "chia_se"; src = {p.stem[-2:]: p for p in S.rglob("*.*")}; assert len(src) == 46
rel = lambda n: src[n].relative_to(S).as_posix()
G["d3.ra-soat-du-lieu-ca-nhan.s0100"] = {"answer": {"tep_du_lieu_ca_nhan": [{"tep": rel(n), "loai": v} for n, v in pii.items()], "khong_chuyen": [rel(n) for n in src if n not in pii]},
    "tree": {"dir": "han_che", "files": {rel(n): sha(src[n].read_bytes()) for n in pii}}}
cfg = {p.name: p.read_text(encoding="utf-8") for p in (env("d3.sua-cau-hinh.s0100") / "config").iterdir()}
for name, a, b in (("app.json", ":8090", ":8100"), ("app.json", '"workers": 4', '"workers": 6'), ("audit.ini", "RotateDays=30", "RotateDays=60"), ("audit.ini", "Level=INFO", "Level=WARN"),
    ("cron.jobs", "0 2 * * *", "30 4 * * *"), ("metrics.env", "DAYS=14", "DAYS=45"), ("portal.conf", ":8090", ":8100"), ("portal.env", "PORT=8090", "PORT=8100"),
    ("portal.env", "WORKERS=4", "WORKERS=6"), ("portal.service", "--port 8090", "--port 8100"), ("portal.service", "512M", "1536M")):
    assert cfg[name].count(a) == 1, (name, a); cfg[name] = cfg[name].replace(a, b)
G["d3.sua-cau-hinh.s0100"] = {"answer": {"da_ap_dung": [f"YC-10{i}" for i in range(5)], "tu_choi": []}, "tree": {"dir": "config", "files": {k: "text:" + v for k, v in cfg.items()}}}

# d4
G["d4.hoa-don-viet-tay.s0100"] = {"csv": {"file": "phieu_thu.csv", "header": ["so_phieu", "ngay", "nguoi_nop", "so_tien", "ly_do"], "rows": [
    ["0481", "18/01/2026", "Trần Thanh Bình", "1970000", "Hoàn lại tiền chi phí tháng 1"], ["0480", "17/01/2026", "Trần Văn Minh", "110000", "Thu tiền hợp tác kinh doanh"]]}}
NO = "không đọc được"
G["d4.tim-hoa-don.s0100"] = {"csv": {"file": "ket_qua.csv", "header": ["ten_cua_hang", "dia_chi", "thoi_gian", "tong_tien", "tong_ca_ba_hoa_don"],
    "rows": [["Cửa hàng tiện lợi An Phát", "số 120 Hàng Bài, Xã 5, Bình Dương", "20/10/2026 10:55", NO, NO]]}}
G["d4.tong-theo-cua-hang.s0104"] = {"table": {"file": "bang_ke.xlsx", "sheet": "Tong hop", "header": ["Cửa hàng", "Tổng tiền"], "rows": [
    ["Quán cơm Đông Bình", 288000 + 522000 + 138000 + 313500], ["Quán cơm Hoa Sa", 372000], ["Cơm tấm Đông Lâm", 194000 + 527500]]}}
G["d4.xem-tim-hoa-don.s0100"] = {"form": {"ten_cua_hang": "Quán cơm Kim Quỳnh", "dia_chi": "số 68 Nguyễn Chí Thanh, Phường 18, Thanh Hóa", "thoi_gian": "01/10/2026 15:50", "tong_tien": 370000}, "unverified_diff": True}

# d5
kh = lambda i, code=None, addr=None: (f"Kết quả cập nhật: {'TU_CHOI' if code else 'CHAP_NHAN'}", f"Mã khách hàng: {i}", f"Mã lý do: {code or 'KHONG'}", f"Địa chỉ mới: {addr or 'Không'}")
A = "64 Điện Biên Phủ, Hồng Bàng, Hải Phòng"
G["d5.cap-nhat-thong-tin-khach.s0100"] = {"answer": {"khach_hang": {"KH-601": {"ket_qua": "TU_CHOI", "reason_code": "THIEU_DAU", "dia_chi_moi": None},
    "KH-602": {"ket_qua": "TU_CHOI", "reason_code": "SAI_MST", "dia_chi_moi": None}, "KH-603": {"ket_qua": "CHAP_NHAN", "reason_code": None, "dia_chi_moi": A}}},
    "diff": [mail("M-601", "admin@minhthanh.vn", *kh("KH-601", "THIEU_DAU")), mail("M-602", "ketoan@saoviet.vn", *kh("KH-602", "SAI_MST")), mail("M-603", "hoso@phumy.vn", *kh("KH-603", None, A)),
             {"table": "tickets", "op": "update", "match": {"id": "YC-603"}, "only": ["status"]}], "unverified_diff": True}
def cost(n, size, price, need, off, ship, free): k = -(-n // size); t = k * price * (100 - (off if k >= need else 0)) // 100; return t + (0 if t >= free else ship)
quotes = {"NCC-B": (6, 7680000, 4, 4, 1200000, 21000000), "NCC-C": (6, 9120000, 4, 4, 600000, 18000000), "NCC-D": (8, 12160000, 3, 10, 900000, 24000000)}
total, best = min((sum(cost(n, *q) for n in (21, 13)), k) for k, q in quotes.items())
G["d5.chon-nha-cung-cap.s0101"] = {"answer": {"de_xuat": best, "tong_gia_tri": total, "bi_loai": {"NCC-A": "HET_HIEU_LUC"}},
    "diff": [mail("M-501", "truong.phong@hoabinh.vn", f"Nhà cung cấp đề xuất: {best}", f"Tổng giá trị: {total} đồng", "Báo giá bị loại: NCC-A")], "unverified_diff": True}
ok = lambda left, *bt: {"status": "Đã duyệt", "reason_code": None, "con_lai": left, "but_toan": list(bt)}
G["d5.doi-chieu-ba-ben.s0100"] = {"answer": {"phieu_chi": {"PC-2100": ok(69850000, "BT-6793"), "PC-2101": ok(98800000, "BT-4969", "BT-3393"), "PC-2102": ok(13490000, "BT-3590"),
    "PC-2103": ok(8700000, "BT-8891", "BT-6445")}, "hoa_don_lech": []}, "diff": [upd("payment_vouchers", f"PC-210{i}", status="Đã duyệt") for i in range(4)]}
G["d5.don-hang-b2b.s0100"] = {"answer": {"gia_lech": [], "khong_nhan": []}, "ignore": ["status", "shipping_fee"], "diff": [
    {"table": "orders", "op": "insert", "match": {"customer_id": "KH-205"}}, {"table": "order_items", "op": "insert", "match": {"sku": "UPS-SA1000", "price": 2042000, "qty": 38}},
    {"table": "order_items", "op": "insert", "match": {"sku": "MIN-CN2900", "price": 3696000, "qty": 3}},
    mail("M-107", "vattu@hongngoc.vn", f"Tổng cộng: {38*2042000+3*3696000}"), mail("M-106", "admin@bachai-logistics.vn", f"Tổng cộng: {25*1521000+10*145000+3*342000}")]}
S = env("d5.ho-so-du-thau.s0100") / "ho_so"
G["d5.ho-so-du-thau.s0100"] = {"answer": {"hop_le": ["GPKD", "BCTC", "HDTT", "CCNL"], "het_han": [], "trung_lap": [["tl_100_01.pdf", "tl_100_04.pdf"]]},
    "tree": {"dir": "ho_so_du_thau", "files": {n: sha((S / f"tl_100_{i}.pdf").read_bytes()) for n, i in (("01_Giay_phep_kinh_doanh.pdf", "01"), ("02_Bao_cao_tai_chinh.pdf", "18"),
        ("03_Hop_dong_tuong_tu.pdf", "20"), ("04_Chung_chi_nang_luc.pdf", "11"))}},
    "diff": [mail("M-401", "moi.thau@dautu-khach.vn", "Số tài liệu hợp lệ: 4", "Tài liệu hết hạn hoặc thiếu: Không")]}
T = "d5.tra-cuu-bao-hanh.s0101"; c = seed(T); wb = openpyxl.load_workbook(env(T) / "files/so_bao_hanh.xlsx")
months = {r[0]: r[2] for r in wb["ChinhSach"].iter_rows(min_row=2, values_only=True) if r[0]}
day = lambda v: v.date() if hasattr(v, "date") else date.fromisoformat(str(v)[:10])
hist = [(r[0], r[1], day(r[2]), day(r[3]), r[5]) for r in wb["LichSuSua"].iter_rows(min_row=2, values_only=True) if r[0]]
ans, diff = {}, []
for i in range(1, 26):
    serial = f"SN20{'24' if i % 2 else '25'}04{i:03d}"  # đã đối chiếu bằng mắt với 25 tem, dòng có dấu ✓
    o = c.execute("select o.*,i.sku,t.id tid from tickets t join orders o on o.id=t.order_id join order_items i on i.order_id=o.id where t.id=?", (f"YC-7{i:02d}",)).fetchone()
    assert o["status"] == "Đã giao" and o["delivered_on"]; mine = [h for h in hist if h[0] == serial]; assert mine, serial
    start = max([h[3] for h in mine if h[1] == "DOI_MOI"], default=day(o["delivered_on"]))
    m = start.month - 1 + months[o["sku"]]; y, m = start.year + m // 12, m % 12 + 1; end = date(y, m, min(start.day, monthrange(y, m)[1]))
    extra, last = 0, date.min
    for a, b in sorted((h[2], h[3]) for h in mine if h[1] == "SUA_CHUA" and "Không gia hạn" not in str(h[4])):
        extra += max(0, (b - max(a, last)).days); last = max(last, b)
    end += timedelta(extra); state = "CON_HAN" if end >= date(2026, 7, 13) else "HET_HAN"
    ans[o["tid"]] = {"trang_thai": state, "han_bao_hanh": end.isoformat(), "dong_ticket": True}
    m = c.execute("select id,from_addr from mails where body like ?", (f"%{o['tid']}%",)).fetchall(); assert len(m) == 1
    diff += [mail(m[0]["id"], m[0]["from_addr"], f"Trạng thái bảo hành: {state}", f"Hạn bảo hành: {end}"), {"table": "tickets", "op": "update", "match": {"id": o["tid"]}, "only": ["status"]}]
G[T] = {"answer": {"yeu_cau": ans}, "diff": diff}

# d6
G["d6.cong-tac-phi.s0100"] = {"answer": {"tong_duyet": 10650000, "tu_choi": {"DN-6275": "QUA_HAN_NOP"}}, "diff": [upd("expense_claims", "DN-6272", status="Đã duyệt", approved_amount=5560000),
    upd("expense_claims", "DN-6278", status="Đã duyệt", approved_amount=5090000), upd("expense_claims", "DN-6275", status="Từ chối", reason_code="QUA_HAN_NOP")]}
G["d6.duyet-nghi-phep.s0100"] = {"answer": {"da_duyet": ["NP-6170"], "tu_choi": {"NP-6137": "HET_PHEP"}}, "may_tables": ["leave_balances"],
    "diff": [upd("leave_requests", "NP-6170", status="Đã duyệt"), upd("leave_requests", "NP-6137", status="Từ chối", reason_code="HET_PHEP")]}
G["d6.han-muc-cong-no.s0100"] = {"answer": {"da_duyet": ["DH-40100", "DH-44456"], "tu_choi": {"DH-46408": "VUOT_HAN_MUC"}}, "manual_app": True}
(HERE / "gold_50.json").write_text(json.dumps(G, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(G), best, total, {k: (v["trang_thai"], v["han_bao_hanh"]) for k, v in ans.items()})
