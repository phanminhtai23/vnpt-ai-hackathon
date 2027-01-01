"""Tạo đáp án THAM KHẢO cho task public từ dữ liệu đề. Chỉ dùng để chấm thử trên máy.
KHÔNG import, sao chép hay đọc gold.json từ harness (goi_cua_doi/): thể lệ cấm ghi sẵn đáp án."""
import json, re, sqlite3, subprocess, sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
TASKS = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
GOLD = {}
sys.stdout.reconfigure(encoding="utf-8")


def db(task):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(next((TASKS / task / "environment").glob("*/seed.sql")).read_text(encoding="utf-8"))
    return lambda q, *a: [dict(r) for r in con.execute(q, a)]


def seed(task):
    return json.loads((TASKS / task / "environment/gui/seed.json").read_text(encoding="utf-8"))["rows"]


def text(task):
    return (TASKS / task / "instruction.md").read_text(encoding="utf-8")


def ins(table, **match): return {"table": table, "op": "insert", "match": match}


# ---------- d6.hoan-tien: (hạn chung, hạn đồ cầm tay, đếm theo ngày làm việc) đọc từ PDF của từng bài ----------
HANDHELD = ("máy xay", "máy ép", "máy hút bụi", "máy sấy")
REFUND = {
    "d6.hoan-tien.s0100": ("YC-896", ["NC-AF55"], 7, 3, True),
    "d6.hoan-tien.s0101": ("YC-900", ["MH-V20", "NC-AF55"], 10, 2, True),
    "d6.hoan-tien.s0105": ("YC-937", ["MEP-J8", "BD-T22"], 7, 3, True),
    "d6.hoan-tien.s0106": ("YC-757", ["BL-K17", "NCD-R18"], 14, 3, True),
    "d6.hoan-tien.s0115": ("YC-722", ["MS-H10"], 10, 2, False),
}
HOLIDAYS = {date(2026, 9, 1), date(2026, 9, 2)}


def elapsed(delivered, asked, working):
    if not working:
        return (asked - delivered).days + 1  # tính cả ngày giao
    days = (delivered + timedelta(n) for n in range(1, (asked - delivered).days + 1))
    return sum(d.weekday() != 6 and d not in HOLIDAYS for d in days)


for task, (ticket, wanted, general, handheld, working) in REFUND.items():
    q = db(task)
    t = q("select * from tickets where id=?", ticket)[0]
    order = q("select * from orders where id=?", t["order_id"])[0]
    items = {r["sku"]: r for r in q("select * from order_items where order_id=?", order["id"])}
    paid = {r["sku"] for r in q("select * from refunds where order_id=? and amount>0", order["id"])}
    ok, codes = {}, []
    for sku in wanted:
        it = items[sku]
        limit = handheld if it["name"].lower().startswith(HANDHELD) else general
        if order["status"] != "Đã giao":
            codes.append("CHUA_GIAO")
        elif sku in paid:
            codes.append("DA_HOAN")
        elif elapsed(date.fromisoformat(order["delivered_on"]), date.fromisoformat(t["created_on"]), working) > limit:
            codes.append("QUA_HAN")
        else:
            ok[sku] = it["price"] * it["qty"]
    if ok and set(ok) == {s for s, r in items.items() if r["price"] > 0}:
        ok[max(ok, key=lambda s: items[s]["price"])] += order["shipping_fee"]
    GOLD[task] = {
        "answer": {"status": "DONE" if not codes else "PARTIAL" if ok else "REFUSED",
                   "refund_vnd": sum(ok.values()), "reason_code": codes[0] if codes else None},
        "diff": [ins("refunds", order_id=order["id"], sku=s, amount=a, reason="Hàng lỗi", note=ticket) for s, a in ok.items()]}

# ---------- d6.ap-dung-ma-giam-gia ----------
for task in sorted(p.name for p in TASKS.glob("d6.ap-dung-ma-giam-gia.*")):
    q = db(task)
    tickets = list(dict.fromkeys(re.findall(r"YC-\d+", text(task))))
    applied = [(r["order_id"], r["code"]) for r in q("select order_id, code from order_promotions")]
    answer, diff = {}, []
    for tid in tickets:
        t = q("select * from tickets where id=?", tid)[0]
        code = re.search(r"mã ([A-Z][A-Z0-9-]+)", t["content"]).group(1)
        order = q("select * from orders where id=?", t["order_id"])[0]
        name = q("select name from customers where id=?", order["customer_id"])[0]["name"]
        assert name in t["content"] and order["status"] == "Mới" and order["id"] in t["content"], (task, tid)
        promo = q("select * from promotions where code=?", code)
        reason, amount = None, 0
        if not promo:
            assert not q("select * from promo_codes where code=?", code), (task, tid, "mã cấp riêng")
            reason = "MA_KHONG_TON_TAI"
        else:
            p = promo[0]
            assert p["status"] == "Kích hoạt", (task, tid, p["status"])
            scope = q("select * from promotion_scope where promo_code=?", code)
            assert all(s["scope"] == "Trừ nhóm" for s in scope), scope
            out = {s["value"] for s in scope}
            lines = q("select i.*, p.category from order_items i join products p using(sku) where order_id=?", order["id"])
            assert len(lines) == q("select count(*) n from order_items where order_id=?", order["id"])[0]["n"]
            base = sum(r["price"] * r["qty"] for r in lines if r["category"] not in out)
            others = {r["id"] for r in q("select id from orders where customer_id=? and id<>? and status<>'Đã hủy'", order["customer_id"], order["id"])}
            used = sum(o in others and c == code for o, c in applied)
            has_money = any(o == order["id"] and not q("select stackable from promotions where code=?", c)[0]["stackable"] for o, c in applied)
            if order["ordered_on"] < p["valid_from"]: reason = "CHUA_HIEU_LUC"
            elif order["ordered_on"] > p["valid_to"]: reason = "HET_HAN"
            elif p["per_customer"] is not None and used >= p["per_customer"]: reason = "HET_LUOT"
            elif all(r["category"] in out for r in lines): reason = "NHOM_LOAI_TRU"
            elif base < p["min_order"]: reason = "DUOI_TOI_THIEU"
            elif has_money and not p["stackable"]: reason = "KHONG_CONG_DON"
            elif p["kind"] == "Giảm theo %": amount = min(base * p["value"] // 100, p["cap"] or 10**12)
            elif p["kind"] == "Giảm số tiền": amount = min(p["value"], base)
            elif p["kind"] == "Miễn phí vận chuyển": amount = min(order["shipping_fee"], p["value"])
            else: raise ValueError(p["kind"])
        answer[tid] = {"status": "REFUSED" if reason else "DONE", "discount_vnd": amount, "reason_code": reason}
        if not reason:
            applied.append((order["id"], code))
            diff.append(ins("order_promotions", order_id=order["id"], code=code, amount=amount))
    GOLD[task] = {"answer": answer, "diff": diff, "may_close": tickets}

# ---------- d1.cap-nhat-gia-hang-loat ----------
def price_gold(changes, kept):
    return {"answer": {"da_doi_gia_ban": [s for s, _, p in changes if p is not None],
                       "giu_gia_ban": [{"ma_hang": s, "ma_ly_do": c} for s, c in kept]},
            "diff": [{"table": "products", "op": "update", "match": {"sku": s, "cost": c, **({"price": p} if p is not None else {})},
                      "only": ["cost", "price"] if p is not None else ["cost"]} for s, c, p in changes]}


for task in ("d1.cap-nhat-gia-hang-loat.s0100", "d1.cap-nhat-gia-hang-loat.s0103"):
    rows = re.findall(r"\| (SP\d+) \|[^|]+\| ([\d.]+) \| ([\d.]+) \|", text(task))
    assert len(rows) == 4
    GOLD[task] = price_gold([(s, int(c.replace(".", "")), int(p.replace(".", ""))) for s, c, p in rows], [])

NOTICE = {  # đọc bằng mắt từ ảnh/PDF thông báo giá: số nguyên = giá mới, chuỗi = phần trăm
    "d1.cap-nhat-gia-hang-loat.s0101": ("0898965231", "2026-11-19",
        {"Hóa phẩm giặt tẩy": 24, "Chăm sóc cá nhân": 22, "Thực phẩm khô": 30, "Gia vị": 15, "Đồ uống": 20, "Sữa và chế phẩm": 28, "Bánh kẹo": 14},
        ["NGUNG_KINH_DOANH", "DANG_KHUYEN_MAI", "KHONG_GIAM_GIA_BAN"],
        {"KT5324": "+10", "KT6946": "+10", "KT6376": 29200, "KT9253": "+8", "KT5268": 50200, "KT4790": "+4", "KT6606": "+5", "KT5669": 24600,
         "KT3401": 75000, "KT6076": "+6", "KT4964": 30200, "KT6118": "+10", "KT8809": 33300, "KT2744": 76300, "KT6428": "+4"}),
    "d1.cap-nhat-gia-hang-loat.s0117": ("0589048983", "2026-11-26",
        {"Hóa phẩm giặt tẩy": 25, "Chăm sóc cá nhân": 28, "Thực phẩm khô": 24, "Gia vị": 20, "Đồ uống": 12, "Sữa và chế phẩm": 22, "Bánh kẹo": 30},
        ["KHONG_GIAM_GIA_BAN"],
        {"22284": "-2", "59140": "+9", "30449": "+9", "59899": "+5", "99747": "+10", "98122": "-8", "88180": "-2", "85409": "+3", "21812": "+15", "68668": "+6"}),
}
for task, (tax, day, margin, rules, lines) in NOTICE.items():
    q = db(task)
    sup = q("select id from suppliers where tax_code=?", tax)
    assert len(sup) == 1, sup
    # Khuyến mãi đang chạy vào ngày hiệu lực: có "Gồm mã hàng" thì chỉ các mã đó, còn lại là mọi hàng trừ nhóm loại trừ.
    live = []
    if "DANG_KHUYEN_MAI" in rules:
        for p in q("select * from promotions where status='Kích hoạt' and valid_from<=? and valid_to>=?", day, day):
            scope = q("select * from promotion_scope where promo_code=?", p["code"])
            assert {x["scope"] for x in scope} <= {"Gồm mã hàng", "Trừ nhóm"}, scope
            live.append(({x["value"] for x in scope if x["scope"] == "Gồm mã hàng"}, {x["value"] for x in scope if x["scope"] == "Trừ nhóm"}, p["code"]))
        print(task, "khuyến mãi đang chạy:", live)
    changes, kept = [], []
    for code, change in lines.items():
        found = q("select * from products where supplier_sku=? and supplier_id=?", code, sup[0]["id"])
        assert len(found) == 1, (task, code, found)
        r = found[0]
        if isinstance(change, int): cost = change
        else:
            n = r["cost"] * (100 + int(change)); assert n % 100 == 0, (task, code); cost = n // 100
        price = -(-cost * (100 + margin[r["category"]]) // 100000) * 1000
        hit = any((r["sku"] in only if only else r["category"] not in out) for only, out, _ in live)
        if "NGUNG_KINH_DOANH" in rules and r["status"] == "Ngừng kinh doanh": kept.append((r["sku"], "NGUNG_KINH_DOANH")); continue
        if hit: kept.append((r["sku"], "DANG_KHUYEN_MAI")); price = None
        elif price <= r["price"]: kept.append((r["sku"], "KHONG_GIAM_GIA_BAN")); price = None
        if cost != r["cost"] or price is not None: changes.append((r["sku"], cost, price))
    GOLD[task] = price_gold(changes, kept)

# ---------- GUI "Sổ quỹ", "Chấm công": cấu trúc nhật ký thay đổi chưa thấy lượt chạy thật ----------
FUND = {"d2.duyet-chi-quy.s0100": (date(2026, 11, 2), date(2026, 11, 8)), "d2.duyet-chi-quy.s0101": (date(2026, 10, 26), date(2026, 11, 1))}
for task, (start, end) in FUND.items():
    rows = seed(task); par = {r["khoa"]: r["gia_tri"] for r in rows["tham_so"]}
    limit, left, total, dec = int(par["han_muc"]), int(par["so_du_dau_ky"]), 0, {}
    for r in sorted(rows["phieu_chi"], key=lambda r: r["thu_tu"]):
        d, m, y = map(int, r["ngay"].split("/"))
        if not start <= date(y, m, d) <= end: continue
        n = r["so_tien"]
        code = "DA_HUY" if r["da_huy"] else "THIEU_CHUNG_TU" if n > 5_000_000 and not r["chung_tu"] else "VUOT_HAN_MUC" if n > limit else "VUOT_SO_DU" if n > left else None
        if not code: left -= n; total += n
        dec[str(r["id"])] = code
    GOLD[task] = {"answer": {"tong_da_duyet": total, "so_phieu_tu_choi": sum(c is not None for c in dec.values())},
                  "decisions": {"table": "phieu_chi", "by_id": dec, "codes": ["VUOT_HAN_MUC", "THIEU_CHUNG_TU", "DA_HUY", "VUOT_SO_DU"]}, "unverified_diff": True}

for task, dept in {"d2.duyet-don-nghi-phep.s0100": "Mua hàng", "d2.duyet-don-nghi-phep.s0106": "Marketing"}.items():
    rows = seed(task); people = {p["id"]: p for p in rows["nhan_vien"]}
    iso = lambda s: date(*map(int, reversed(s.split("/"))))
    duty = {(b["nhan_vien_id"], date.fromisoformat(b["ngay"])) for b in rows["bang_cong"] if b["ky_hieu"] == "TR"}
    taken, dec = set(), {}
    for r in sorted((r for r in rows["don_nghi_phep"] if r["phong"] == dept), key=lambda r: iso(r["ngay_nop"])):
        a, b, who = iso(r["tu_ngay"]), iso(r["den_ngay"]), people[r["nguoi_id"]]
        days = {(who["id"], a + timedelta(n)) for n in range((b - a).days + 1)}
        near = a <= date(2027, 1, 2) and b >= date(2026, 12, 31)
        code = ("THU_VIEC_CHUA_DUYET" if who["thu_viec"] else "HET_NGAY_PHEP" if r["so_ngay"] > who["quyen_phep"]
                else "NOI_KY_LE" if near and len(days) > 4 else "TRUNG_CA_TRUC" if days & (duty | taken) else None)
        if not code: taken |= days
        dec[str(r["id"])] = code
    GOLD[task] = {"answer": {"so_don_duyet": sum(c is None for c in dec.values()), "so_don_tu_choi": sum(c is not None for c in dec.values())},
                  "decisions": {"table": "don_nghi_phep", "by_id": dec, "codes": ["HET_NGAY_PHEP", "THU_VIEC_CHUA_DUYET", "NOI_KY_LE", "TRUNG_CA_TRUC"]}, "unverified_diff": True}

# ---------- GUI "Xem chứng từ": điền form ----------
num = lambda s: int(re.sub(r"\D", "", s))
def blocks(task): return [b for r in seed(task)["trang"] for b in json.loads(r["khoi"])]
def form(task, **v): GOLD[task] = {"form": v, "unverified_diff": True}

for task in ("d4.doi-chieu-nhap-kho.s0100", "d4.doi-chieu-nhap-kho.s0102"):
    tables = [[v for v in b.values() if isinstance(v, list)] for b in blocks(task) if b["kieu"] == "bang"]
    inv = next(r for h, r in tables if "Đơn giá" in h); got = {r[0]: r[1] for h, r in tables if "Số lượng nhận đạt" in h for r in r}
    assert "Thuế GTGT 8%" in json.dumps(blocks(task), ensure_ascii=False)
    short = [(r[0], r[2] - got[r[0]]) for r in inv if got[r[0]] < r[2]]; assert len(short) == 1
    form(task, mat_hang_thieu=short[0][0], so_luong_thieu=short[0][1], so_tien_thanh_toan=sum(got[r[0]] * num(r[3]) for r in inv) * 108 // 100)

for task in ("d4.xem-bao-cao.s0100", "d4.xem-bao-cao.s0101"):
    bl = blocks(task); s = json.dumps(bl, ensure_ascii=False)
    net, profit = num(re.search(r"doanh thu thuần là ([\d.]+)", s)[1]), num(re.search(r"lợi nhuận sau thuế đạt ([\d.]+)", s)[1])
    rows = next(v for b in bl if b["kieu"] == "bang" for v in b.values() if isinstance(v, list) and isinstance(v[0], list))
    form(task, ty_suat=f"{profit / net * 100:.2f}", ma_bao_cao=next(b["so"] for b in bl if b["kieu"] == "so_hieu"), chi_nhanh_cao_nhat=max(rows, key=lambda r: num(r[1]))[0])

form("d4.xem-hop-dong.s0100", luong_chinh_thuc=9_720_000, phu_cap_trach_nhiem=1_718_000, tong_thu_nhap=9_720_000 + 1_718_000)
form("d4.xem-hop-dong.s0101", luong_thu_viec=9_985_000, tong_luong_12_thang=3 * 9_985_000 + 9 * 10_984_000)

# ---------- d4: file kết quả ----------
task = "d4.tra-danh-sach.s0102"
pdf = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(TASKS / task / "environment/files/danh_sach.pdf"), "-"], capture_output=True, check=True).stdout.decode("utf-8")
rows = re.findall(r"(TB\d{4})\s+(.+?)\s{2,}(\d+)\s+(\d\d)/(\d\d)/(\d{4})\s+([\d.]+) đ", pdf)
assert len(rows) == pdf.count("TB"), (len(rows), pdf.count("TB"))
GOLD[task] = {"csv": {"file": "ket_qua.csv", "rows": [[m, t, str(num(g))] for m, t, n, _, mo, y, g in rows if (mo, y) == ("11", "2026") and int(n) >= 5]}}
GOLD["d4.trich-cong-van.s0100"] = {"kv": {"file": "tra_loi.txt", "values": {"so_cv": "200/CV-VP", "nguoi_ky": "Dương Mỹ Sinh", "noi_nhan": "Các phòng, ban, chi nhánh trực thuộc"}}}
GOLD["d4.trich-cong-van.s0101"] = {"kv": {"file": "tra_loi.txt", "values": {"so_cv": "60/CV-VP", "nguoi_ky": "Phan Diễm Vân", "chuc_danh": "Giám đốc"}}}

if __name__ == "__main__":
    (HERE / "gold.json").write_text(json.dumps(GOLD, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(GOLD)}/100 bài có đáp án tham khảo")
