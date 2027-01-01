"""Đáp án tham khảo nhóm A (kho, phiếu chi, công nợ), tính từ seed.sql; số trên ảnh chép tay. CHỈ dùng để chấm thử, không đưa vào harness.
Các chỗ tên giá trị do phần mềm đặt mà đề không cho biết thì KHÔNG đoán: xem chú thích ở từng họ."""
import json, sqlite3
from datetime import date
from pathlib import Path
HERE = Path(__file__).parent; ROOT = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
G = {}
def seed(t):
    c = sqlite3.connect(":memory:"); c.executescript(next((ROOT / t / "environment").rglob("seed.sql")).read_text(encoding="utf-8"))
    return lambda s, *a: c.execute(s, a).fetchall()
ins = lambda table, **m: {"table": table, "op": "insert", "match": m}
def upd(table, only, **m): return {"table": table, "op": "update", "match": m, "only": only}

# ---------- Điều chỉnh tồn kho: (kho, định mức gạo ‰, định mức đường ‰, có mục 5-6, các dòng biên bản; GH: = hàng giữ hộ)
# Mỗi mã là một dòng stock_slips giống hệt nhau trừ id (bộ chấm không ghép được), nên phần phiếu để may_tables; đúng/sai chấm qua tồn cuối.
KK = {"s0100": ("KHO-HK", 15, 20, False, "DAU-DEN 690 NG-HL36 55 SB-HD90 323 STM-MM50 215 MUOI-HAT 1170 DA-AD20 229 DA-AD50 279 BX-TN30 261 NRC-SV75 147 GAO-TAM 1032"),
    "s0101": ("KHO-TS", 5, 5, True, "DUONG-VANG 702 NLS-BA10 244 NGO-HAT 888 MI-AD30 135 SN-MM09 344 GH:NK-MT24 10 NXV-MM16 260 NK-MT24 282 DUONG-TL 678 DA-AD50 330 NGT-DX06 288"),
    "s0103": ("KHO-HK", 20, 20, True, "MUOI-HAT 945 NT-KN50 119 DAU-DEN 1362 NXV-MM16 234 TX-SV24 266 NM-PS50 32 NRC-SV75 233 BOT-MI 1487 CF-TT20 13 DUONG-VANG 859 KDR-NT18 92"),
    "s0105": ("KHO-LB", 15, 10, False, "NM-PS50 77 NXV-MM16 78 GAO-NEP 1190 LAC-NHAN 935 NLS-BA10 138 DA-AD20 208 TL-BM25 269 KDR-NT18 174 DG-HL34 97 XP-BM09 318"),
    "s0106": ("KHO-HM", 20, 5, True, "DAU-DEN 794 GH:GAO-TAM 15 NRC-SV75 31 STM-MM50 257 GAO-TAM 734 NT-KN50 287 KD-SH16 273 HN-TH40 79 MI-HL30 104 NM-PS50 39 BG-TA30 11")}
for s, (w, gao, duong, full, lines) in KK.items():
    t = "d1.dieu-chinh-ton-kho." + s; q = seed(t); lines = lines.split(); adj, drop, total, diff = [], [], 0, []
    for n, (sku, count) in enumerate(zip(lines[::2], map(int, lines[1::2])), 1):
        if sku.startswith("GH:"): drop.append({"dong": n, "ma_ly_do": "HANG_GIU_HO"}); continue
        now = q("select qty from stock where warehouse_id=? and sku=?", w, sku)
        if not now: drop.append({"dong": n, "ma_ly_do": "KHONG_THUOC_KHO"}); continue
        after = dict(q("select kind,sum(qty) from stock_slips s join stock_slip_items i on i.slip_id=s.id where warehouse_id=? and sku=? and slip_date>'2026-11-30' group by kind", w, sku))
        assert set(after) <= {"Nhập kho", "Xuất kho"}
        book = now[0][0] - after.get("Nhập kho", 0) + after.get("Xuất kho", 0); d = count - book
        if not d: continue
        cat, cost, unit = q("select category,cost,unit from products where sku=?", sku)[0]
        rate = {"Gạo, ngũ cốc rời": gao, "Đường, bột rời": duong}.get(cat, 0); assert not rate or unit == "kg"
        adj.append({"ma_hang": sku, "so_luong": d, "phan_loai": "TRONG_DINH_MUC" if rate and 0 < -d <= book * rate // 1000 else "CHO_XU_LY"}); total += d * cost
        diff.append(upd("stock", ["qty"], warehouse_id=w, sku=sku, qty=now[0][0] + d))
    assert full or not drop
    G[t] = {"answer": {"dieu_chinh": adj, **({"loai_khoi_bien_ban": drop, "tong_gia_tri_chenh_lech": total} if full else {})}, "diff": diff,
        "may_tables": ["stock_slips", "stock_slip_items"], "unverified_diff": True}

# ---------- Nhập kho: số phiếu, đơn mua, tên bên giao, MST bên giao, giao lần cuối, dòng (mã, thực nhận, hỏng) chép từ ảnh/PDF
HN, BT, NL, TB, BH = "Công ty CP Điện công nghiệp Hợp Nhất", "Công ty TNHH Thương mại điện Bảo Tính", "Công ty TNHH Thương mại điện Ngọc Lan", "Công ty CP Điện công nghiệp Thái Bình", "Công ty CP Điện công nghiệp Bắc Hà"
CL, HL, NS, VT, LS = "Công ty CP Điện công nghiệp Cửu Long", "Công ty TNHH Thương mại điện Hồng Lĩnh", "Công ty CP Điện công nghiệp Nam Sơn", "Công ty TNHH Vật tư điện Bắc Hà", "Công ty TNHH Thiết bị điện Lam Sơn"
NK = {"s0105": [("0451/26/GH-HN", "DMH-6441", HN, "0724128124", 0, "LED-T8-22 120 0 CT-1C 210 0 CV-4.0 40 0 OC-DOI-3C 70 0"),
        ("0455/26/GH-HN", "DMH-6445", HN, "0724128124", 0, "LED-T8-22 120 0 QH-30 60 1 CTO-1P 160 3 LED-T8-18 120 0"),
        ("3312/26/GH-BT", "DMH-6449", BT, "0671722870", 0, "LED-T8-22 100 0 PHA-50 40 0 PVC-25 280 0")],
    "s0106": [("2949/26/GH-NL", "DMH-6532", NL, "0276999000", 0, "AT3P-40 70 0 AT1P-20 60 0 AT1P-16 20 0 LED-T8-18 30 0"),
        ("PGH2611-1409", "DMH-6512", TB, "0196224268", 1, "AT3P-40 120 0 LED-DL-9 20 0 AT3P-63 153 0 CXV-3X16 500 0 TD-18 27 0"),
        ("0802/26/GH-BH", "DMH-6517", BH, "0561849200", 0, "AT3P-40 120 0 PVC-25 180 0 PHA-50 60 5 CTO-1P 29 0 OC-DON-3C 30 0")],
    "s0111": [("PGH2611-4801", "DMH-6263", CL, "0734734655", 0, "RCBO-32 120 0 LED-T8-22 90 0"), ("HL-GH00872", "DMH-6250", HL, "0477409942", 0, "RCBO-32 120 0 CT-2C 60 0")],
    "s0112": [("1972/26/GH-NS", "DMH-6234", NS, "0465042665", 0, "LED-T8-22 100 0 LED-DL-9 20 0 PVC-20 260 0"),
        ("PGH2611-0978", "DMH-6228", VT, "0532364309", 0, "OC-DON-3C 60 0 CT-1C 160 0"), ("PGH2611-0943", "DMH-6238", VT, "0532364309", 0, "LED-T8-22 100 0 OC-DOI-3C 120 0 AT1P-32 30 0")],
    "s0125": [("LS-GH04161", "DMH-6316", LS, "0682947885", 0, "CTO-1P 40 0 OC-DON-3C 160 0 CXV-3X16 594 0"),
        ("PGH2611-4132", "DMH-6307", VT, "0595871481", 0, "CTO-1P 40 0 CTO-3P 110 1 LED-T8-22 40 0"), ("PGH2611-4160", "DMH-6312", VT, "0595871481", 0, "CV-1.5 12 0 LED-T8-18 30 0")]}
for s, slips in NK.items():
    t = "d1.nhap-kho-theo-giao-hang." + s; q = seed(t); gaps, refuse, total, diff = [], [], 0, []
    for no, po, name, tax, last, lines in slips:
        head = q("select p.status,warehouse_id,name,tax_code from purchase_orders p join suppliers s on s.id=supplier_id where p.id=?", po)
        if not head or head[0][0] in ("Đã hủy", "Đã đóng"): refuse.append({"phieu_giao": no, "ma_ly_do": "DON_MUA_KHONG_HOP_LE"}); continue
        status, w, sup, sup_tax = head[0]
        if (sup, sup_tax) != (name, tax): assert s in ("s0105", "s0106"); refuse.append({"phieu_giao": no, "ma_ly_do": "SAI_NCC"}); continue
        items = {k: (a, b, p) for k, a, b, p in q("select sku,qty_ordered,qty_received,price from purchase_order_items where po_id=?", po)}
        left = {k: a - b for k, (a, b, _) in items.items()}; lines = lines.split()
        diff.append(ins("stock_slips", kind="Nhập kho", warehouse_id=w, ref_slip=no, po_id=po))
        for sku, got, broken in zip(lines[::3], map(int, lines[1::3]), map(int, lines[2::3])):
            good, need = got - broken, left[sku]; n = min(good, need); left[sku] -= n; total += n * items[sku][2]; assert n
            for kind, v in (("HONG", broken), ("GIAO_THUA", good - need), ("GIAO_THIEU", need - n)):
                if v > 0: gaps.append({"phieu_giao": no, "ma_hang": sku, "loai": kind, "so_luong": v})
            diff += [ins("stock_slip_items", sku=sku, qty=n), upd("purchase_order_items", ["qty_received"], po_id=po, sku=sku, qty_received=items[sku][1] + n),
                upd("stock", ["qty"], warehouse_id=w, sku=sku, qty=q("select qty from stock where warehouse_id=? and sku=?", w, sku)[0][0] + n)]
        new = "Đã nhận đủ" if not any(left.values()) else "Đã đóng" if last else "Nhận một phần"
        if new != status: diff.append(upd("purchase_orders", ["status", "close_reason"], id=po, status=new))
    G[t] = {"answer": {"chenh_lech": gaps, "tu_choi": refuse, **({"tong_gia_tri_nhap": total} if s in ("s0105", "s0106") else {})}, "diff": diff, "unverified_diff": True}

# ---------- Phiếu chi: hạn mức, có xét chữ ký trưởng bộ phận, ngưỡng cần Giám đốc; chữ ký (TBP, GĐ) nhìn trên ảnh
PC = {"s0105": ("Phòng Kỹ thuật", 10_000_000, False, None, {"PC-4508": (1, 0), "PC-4509": (1, 0)}), "s0116": ("Phòng Kế toán", 20_000_000, True, 10_000_000, {"PC-4526": (1, 0), "PC-4527": (1, 0)})}
for s, (dept, limit, need_sig, gd, sig) in PC.items():
    t = "d1.duyet-phieu-chi-gui." + s; q = seed(t); yes, no, total, diff = [], {}, 0, []
    rows = q("select id,amount from payment_vouchers where dept=? and status='Chờ duyệt' order by id", dept); assert {r[0] for r in rows} == set(sig)
    for i, amount in rows:
        code = "THIEU_CHU_KY" if need_sig and not sig[i][0] else "THIEU_DUYET_GD" if gd and amount > gd and not sig[i][1] else "VUOT_HAN_MUC" if amount > limit else None
        if code: no[i] = code
        else: yes.append(i); total += amount
        diff.append(upd("payment_vouchers", ["status", "reason_code"], id=i, status="Từ chối" if code else "Đã duyệt", reason_code=code))
    G[t] = {"answer": {"da_duyet": yes, "tu_choi": no, "tong_tien_duyet": total}, "diff": diff}

# ---------- Công nợ: số ngày quá hạn cho phép, tỷ lệ cộng thêm cho hạng Vàng
# Tên trạng thái đơn sau khi duyệt/từ chối không có trong đề hay seed, nên chỉ khớp đúng đơn và đúng mã lý do (duyệt = không mã).
for s, today, grace, gold_pct, prepaid in (("s0100", "2026-12-02", 15, 0, False), ("s0113", "2026-12-04", 0, 5, True)):
    t = "d6.han-muc-cong-no." + s; q = seed(t); yes, no, used = [], {}, {}
    for o, k, terms, value in q("select id,customer_id,payment_terms,shipping_fee+(select sum(price*qty) from order_items where order_id=o.id) from orders o where status='Chờ duyệt công nợ' order by ordered_at"):
        if prepaid and terms == "Trả trước": yes.append(o); continue
        tier, limit = q("select tier,credit_limit from customers where id=?", k)[0]
        inv = q("select due_on,amount-coalesce((select sum(a.amount) from payment_allocations a join payments p on p.id=payment_id where invoice_id=i.id and p.status='Đã ghi nhận'),0) from invoices i where customer_id=?", k)
        late = max([(date.fromisoformat(today) - date.fromisoformat(d)).days for d, r in inv if r > 0], default=0)
        if gold_pct and tier == "Vàng" and late <= 0: limit += limit * gold_pct // 100
        if late > grace: no[o] = "NO_QUA_HAN"
        elif sum(r for _, r in inv) + used.get(k, 0) + value > limit: no[o] = "VUOT_HAN_MUC"
        else: yes.append(o); used[k] = used.get(k, 0) + value
    G[t] = {"answer": {"da_duyet": yes, "tu_choi": no}, "unverified_diff": True,
        "diff": [upd("orders", ["status", "reason_code", "credit_note"], id=i, reason_code=no.get(i)) for i in [*yes, *no]]}

(HERE / "gold_rest_A.json").write_text(json.dumps(G, ensure_ascii=False, indent=1), encoding="utf-8")
if __name__ == "__main__":
    for k, v in G.items(): print(k, json.dumps(v["answer"], ensure_ascii=False), len(v.get("diff", [])))
