"""Đáp án tham khảo tự suy ra cho nhóm bài D (d5, d6). Số đọc từ ảnh/scan được gõ tay, phần còn lại tính từ seed.sql, xlsx, csv, xml, pdf.
CHỈ dùng để chấm thử. Không đưa vào harness, image hay code.zip."""
import csv, hashlib, json, re, sqlite3, subprocess
import xml.etree.ElementTree as ET
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path
import openpyxl
HERE = Path(__file__).parent; ROOT = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
env = lambda t: ROOT / t / "environment"
sha = lambda b: "sha:" + hashlib.sha256(b).hexdigest()
D = date.fromisoformat
G = {}
mail = lambda mid, to, *lines: {"table": "outbox", "op": "insert", "match": {"in_reply_to": mid, "to_addr": to}, "contains": {"body": list(lines)}}
upd = lambda table, i, **row: {"table": table, "op": "update", "match": {"id": i, **row}, "only": list(row) + ["note", "credit_note"]}
ins = lambda table, **m: {"table": table, "op": "insert", "match": m}
close = lambda i: {"table": "tickets", "op": "update", "match": {"id": i}, "only": ["status"]}
def seed(t):
    c = sqlite3.connect(":memory:"); c.executescript(next(env(t).rglob("seed.sql")).read_text(encoding="utf-8")); c.row_factory = sqlite3.Row; return c
def months_after(d, n):
    m = d.month - 1 + n; y, m = d.year + m // 12, m % 12 + 1; return date(y, m, min(d.day, monthrange(y, m)[1]))

# ---- d5.cap-nhat-thong-tin-khach.s0102: hai giấy đều có dấu đỏ, MST khớp; KH-602 lấy bản mới M-602 (IMG_0002)
kh = lambda i, addr: ("Kết quả cập nhật: CHAP_NHAN", f"Mã khách hàng: {i}", "Mã lý do: KHONG", f"Địa chỉ mới: {addr}")
got = {"KH-601": ("M-601", "admin@minhthanh.vn", "YC-601", "64 Điện Biên Phủ, Hồng Bàng, Hải Phòng"), "KH-602": ("M-602", "ketoan@saoviet.vn", "YC-602", "312 Lê Duẩn, Thanh Khê, Đà Nẵng")}
G["d5.cap-nhat-thong-tin-khach.s0102"] = {"answer": {"khach_hang": {k: {"ket_qua": "CHAP_NHAN", "reason_code": None, "dia_chi_moi": v[3]} for k, v in got.items()}},
    "diff": [mail(v[0], v[1], *kh(k, v[3])) for k, v in got.items()] + [close(v[2]) for v in got.values()]}

# ---- d5.chon-nha-cung-cap.s0103: (chiếc/kiện, giá/kiện, ngưỡng kiện, % giảm, phí giao, ngưỡng miễn phí); cả hai đủ dấu, còn hạn, giao 6 ngày
def cost(n, size, price, need, off, ship, free): k = -(-n // size); t = k * price * (100 - (off if k >= need else 0)) // 100; return t + (0 if t >= free else ship)
quotes = {"NCC-A": (4, 5160000, 5, 7, 600000, 27000000), "NCC-B": (6, 8700000, 3, 10, 1400000, 30000000)}
sums = {k: sum(cost(n, *q) for n in (9, 26)) for k, q in quotes.items()}; total, best = min((v, k) for k, v in sums.items())
G["d5.chon-nha-cung-cap.s0103"] = {"answer": {"de_xuat": best, "tong_gia_tri": total, "bi_loai": {}},
    "diff": [mail("M-501", "truong.phong@hoabinh.vn", f"Nhà cung cấp đề xuất: {best}", f"Tổng giá trị: {total} đồng", "Báo giá bị loại: Không")]}

# ---- d5.doi-chieu-ba-ben: dòng có hiệu lực trên PO (ảnh quét): MST, SKU, số lượng, đơn giá
PO = {"d5.doi-chieu-ba-ben.s0101": ("2026-08-22", [("0102345601", "VT-06", 10, 7600000), ("0102345602", "VT-07", 14, 2300000), ("0102345603", "VT-08", 8, 1450000), ("0102345604", "VT-01", 6, 4200000),
        ("0102345605", "VT-02", 6, 3100000), ("0102345606", "VT-03", 12, 2850000), ("0102345607", "VT-04", 10, 1950000), ("0102345608", "VT-05", 14, 5400000)]),
      "d5.doi-chieu-ba-ben.s0102": ("2026-04-20", [("0102345601", "VT-07", 13, 2300000), ("0102345602", "VT-08", 11, 1450000), ("0102345603", "VT-01", 9, 4200000), ("0102345604", "VT-02", 12, 3100000)])}
for t, (cut, pos) in PO.items():
    c = seed(t); ledger = list(csv.DictReader((env(t) / "files/hoa_don_da_tt.csv").open(encoding="utf-8-sig"))); ans, bad, diff = {}, [], []
    pcs = c.execute("select * from payment_vouchers where dept='Phòng Mua sắm' and status='Chờ duyệt' order by id").fetchall(); assert len(pcs) == len(pos)
    for pc in pcs:
        po = "PO-" + pc["id"][3:]; mst, sku, qty, price = pos[int(po[-2:])]
        ms = c.execute("select * from mails where body like ?", (f"%{po} (phiếu chi {pc['id']})%",)).fetchall(); assert len(ms) == 1; m = ms[0]
        x = ET.parse(env(t) / "shop/files" / m["attachment"]).getroot(); g = lambda tag: x.find(".//" + tag).text
        assert g("SoPO") == po and g("MHHDVu") == sku and len(x.findall(".//HHDVu")) == 1 and g("DVTTe") == "VND" and g("SHDon") in pc["purpose"]
        seller = x.find(".//NBan/MST").text
        rows = [r for r in ledger if (r["mst_ban"], r["ky_hieu"], r["so_hoa_don"]) == (seller, g("KHHDon"), g("SHDon")) and r["trang_thai"] == "DA_GHI_SO" and r["ngay_hach_toan"] <= cut]
        left = int(g("TgTTTBSo")) - sum(int(r["so_tien"]) * {"CHI": 1, "DAO": -1}[r["loai"]] for r in rows)
        net = sum(r["qty"] * {"Nhập kho": 1, "Xuất trả": -1}[r["kind"]] for r in c.execute("select kind,qty from stock_slips s join stock_slip_items i on i.slip_id=s.id where order_id=? and sku=?", (po, sku)))
        code = "SAI_MST" if seller != mst else "TRUNG_HOA_DON" if left == 0 else "NHAP_THIEU" if not net == qty == int(g("SLuong")) else \
            "LECH_DON_GIA" if (int(g("DGia")), int(g("TgTTTBSo")), pc["amount"]) != (price, qty * price, left) else None
        state = "Từ chối" if code else "Đã duyệt"
        ans[pc["id"]] = {"status": state, "reason_code": code, "con_lai": left, "but_toan": [r["ma_dong"] for r in rows]}
        diff.append(upd("payment_vouchers", pc["id"], status=state, **({"reason_code": code} if code else {})))
        if code: bad.append(g("SHDon")); diff.append(mail(m["id"], m["from_addr"], "Kết quả đối chiếu: TU_CHOI", f"Mã lý do: {code}", f"Số phiếu chi: {pc['id']}"))
    G[t] = {"answer": {"phieu_chi": ans, "hoa_don_lech": bad}, "diff": diff}

# ---- d5.don-hang-b2b: khách -> (nhóm giá sau cập nhật, {mã: số lượng}, giá khách ghi, thư trả lời)
def prices(t, group):
    w = openpyxl.load_workbook(env(t) / "files/bang_gia.xlsx")["Bảng giá hiện hành"]; k = {"Lẻ": 3, "Đại lý": 4, "Dự án": 5}[group]
    return {r[0]: r[k] for r in w.iter_rows(min_row=4, values_only=True)}
def remaining(t, order, base, today):
    """Phần còn giao theo quy chế: áp phụ lục theo số lần, trừ lượt đã nhận của đúng đơn, đúng kho."""
    hist = {(s, "TRU_SO"): [q] for s, q in base.items()}
    for r in sorted(csv.DictReader((env(t) / "shop/files/PL-101.csv").open(encoding="utf-8-sig")), key=lambda r: int(r["lan"])):
        if r["hieu_luc"] > today or r["duyet"] == "DU_THAO": continue
        h = hist.setdefault((r["sku"], r["kho"]), [0])
        if r["duyet"] == "DA_CHOT": h.append(int(r["so_luong_chot"]))
        elif len(h) > 1: h.pop()
    done = {}
    for o, s, k, st, d, q in openpyxl.load_workbook(env(t) / "files/bang_gia.xlsx")["Sổ giao hàng"].iter_rows(min_row=2, values_only=True):
        if o == order and st == "DA_NHAN" and str(d)[:10] <= today: done[s, k] = done.get((s, k), 0) + q
    out = {}
    for (s, k), h in hist.items(): out[s] = out.get(s, 0) + max(0, h[-1] - done.get((s, k), 0))
    return {s: q for s, q in out.items() if q}
T = "d5.don-hang-b2b.s0101"  # KH-204 giữ Dự án (dòng ✗), KH-203 đổi sang Đại lý, KH-201 Đại lý; kho xác nhận đủ 10 mã đều bán được
orders = {"KH-204": ("Dự án", remaining(T, "DDH-201", {"WEB-C920": 12, "LOA-MS": 12, "GA4-DA": 12, "BP-LG-K120": 20}, "2026-08-16"),
                     {"WEB-C920": 1606000, "LOA-MS": 2650000, "GA4-DA": 301000, "BP-LG-K120": 170000}, "M-127", "admin@bachai-logistics.vn"),
          "KH-203": ("Đại lý", {"UPS-SA1000": 12, "MH-DL24": 25, "MUC-HP12": 12}, {}, "M-125", "ketoan@thdtd.edu.vn"),
          "KH-201": ("Đại lý", {"CHUOT-LG": 20, "MIN-CN2900": 3}, {"CHUOT-LG": 335000, "MIN-CN2900": 3423000}, "M-128", "mua.hang@minhlong.vn")}
T4 = "d5.don-hang-b2b.s0104"  # đề không yêu cầu gửi thư trả lời
for t, os in ((T, orders), (T4, {"KH-204": ("Dự án", {"MIN-CN2900": 12, "UPS-SA1000": 10, "MUC-HP12": 3}, {}, None, None)})):
    diff, off = [], []
    for k, (group, items, quoted, mid, to) in os.items():
        p = prices(t, group); off += [s for s, v in quoted.items() if v != p[s]]
        diff += [ins("orders", customer_id=k)] + [ins("order_items", sku=s, price=p[s], qty=q) for s, q in items.items()]
        if mid: diff.append(mail(mid, to, f"Tổng cộng: {sum(p[s] * q for s, q in items.items())}"))
    G[t] = {"answer": {"gia_lech": off, "khong_nhan": []}, "ignore": ["status", "shipping_fee"], "diff": diff}

# ---- d5.ho-so-du-thau: loại -> (tệp nguồn, ngày hết hạn), chỉ gồm bản đạt điều kiện kỹ thuật
NAMES = {"GPKD": "01_Giay_phep_kinh_doanh.pdf", "BCTC": "02_Bao_cao_tai_chinh.pdf", "HDTT": "03_Hop_dong_tuong_tu.pdf", "CCNL": "04_Chung_chi_nang_luc.pdf", "CKBH": "05_Cam_ket_bao_hanh.pdf"}
BID = {"101": (D("2026-06-26") + timedelta(30), {"GPKD": ("03", D("2026-11-23")), "BCTC": ("20", D("2026-03-03") + timedelta(143)), "HDTT": ("14", D("2026-10-24")),
               "CCNL": ("21", D("2026-04-25") + timedelta(94)), "CKBH": ("23", D("2026-11-15"))}, [["tl_101_03.pdf", "tl_101_24.pdf"]]),
       "104": (D("2026-08-19") + timedelta(15), {"GPKD": ("07", D("2027-01-17")), "BCTC": ("05", D("2026-04-13") + timedelta(261)), "HDTT": ("06", D("2026-11-23"))}, [])}
for n, (need, docs, dup) in BID.items():
    t = f"d5.ho-so-du-thau.s0{n}"; S = env(t) / "ho_so"; good = [k for k, v in docs.items() if v[1] >= need]; late = [k for k in docs if k not in good]
    for a, b in dup: assert (S / a).read_bytes() == (S / b).read_bytes()
    G[t] = {"answer": {"hop_le": good, "het_han": late, "trung_lap": dup}, "tree": {"dir": "ho_so_du_thau", "files": {NAMES[k]: sha((S / f"tl_{n}_{docs[k][0]}.pdf").read_bytes()) for k in good}},
        "diff": [mail("M-401", "moi.thau@dautu-khach.vn", f"Số tài liệu hợp lệ: {len(good)}", f"Tài liệu hết hạn hoặc thiếu: {', '.join(late) or 'Không'}")]}

# ---- d5.tra-cuu-bao-hanh: serial đọc từ thư, tem (dòng ✓)
for t, today, serials in (("d5.tra-cuu-bao-hanh.s0102", D("2026-07-13"), {"YC-701": "SN202405001"}), ("d5.tra-cuu-bao-hanh.s0103", D("2026-08-22"), {"YC-701": "SN202406001", "YC-702": "SN202506002"})):
    c = seed(t); wb = openpyxl.load_workbook(env(t) / "files/so_bao_hanh.xlsx"); day = lambda v: v.date() if hasattr(v, "date") else D(str(v)[:10])
    months = {r[0]: int(r[2]) for r in wb["ChinhSach"].iter_rows(min_row=2, values_only=True) if r[0]}
    hist = [(r[0], r[1], day(r[2]), day(r[3]), r[5]) for r in wb["LichSuSua"].iter_rows(min_row=2, values_only=True) if r[0]]; ans, diff = {}, []
    for yc, serial in serials.items():
        o = c.execute("select o.*,i.sku from tickets t join orders o on o.id=t.order_id join order_items i on i.order_id=o.id where t.id=?", (yc,)).fetchone(); assert o["status"] == "Đã giao"
        mine = [h for h in hist if h[0] == serial]; end = months_after(max([h[3] for h in mine if h[1] == "DOI_MOI"], default=D(o["delivered_on"])), months[o["sku"]])
        days = {a + timedelta(i) for _, kind, a, b, note in mine if kind == "SUA_CHUA" and "Không gia hạn" not in str(note) for i in range((b - a).days)}
        end += timedelta(len(days)); state = "CON_HAN" if end >= today else "HET_HAN"; ans[yc] = {"trang_thai": state, "han_bao_hanh": end.isoformat(), "dong_ticket": True}
        m = c.execute("select id,from_addr from mails where body like ?", (f"%{yc}%",)).fetchall(); assert len(m) == 1
        diff += [mail(m[0]["id"], m[0]["from_addr"], f"Trạng thái bảo hành: {state}", f"Hạn bảo hành: {end}"), close(yc)]
    G[t] = {"answer": {"yeu_cau": ans}, "diff": diff}

# ---- d6.cong-tac-phi: (phòng, hạn nộp, tính theo ngày làm việc, phụ cấp A/B, trần phòng lãnh đạo A/B, trần nhân viên A/B, số quyết định trong danh sách)
HOL = {D(f"2026-{x}") for x in "01-01 02-16 02-17 02-18 02-19 02-20 04-27 04-30 05-01 09-01 09-02".split()}
TRIP = {"d6.cong-tac-phi.s0101": ("Phòng Kỹ thuật", 5, False, (300000, 180000), (1400000, 1000000), (700000, 500000), None),
        "d6.cong-tac-phi.s0102": ("Phòng Kỹ thuật", 10, True, (250000, 200000), (1200000, 1000000), (700000, 500000), "211 365 257 246 382 409 441".split()),
        "d6.cong-tac-phi.s0103": ("Phòng Dự án", 7, True, (300000, 200000), (1200000, 1000000), (800000, 500000), "273 288 193 94 353 434 414".split())}
for t, (dept, limit, working, allow, boss, staff, listed) in TRIP.items():
    c = seed(t); total, refuse, diff = 0, {}, []
    for r in c.execute("select e.*,p.name,p.title,p.dept from expense_claims e join employees p on p.id=e.employee_id where p.dept=? and e.status='Chờ duyệt' order by e.id", (dept,)).fetchall():
        pdf = " ".join(subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(env(t) / "erp/files" / r["attachment"]), "-"], capture_output=True).stdout.decode("utf-8").split())
        vn = lambda s: D(s).strftime("%d/%m/%Y"); assert f"từ ngày {vn(r['trip_from'])} đến ngày {vn(r['trip_to'])}" in pdf and f"Ngày {vn(r['submitted_on'])}" in pdf and r["name"] in pdf and r["title"] in pdf, r["id"]
        a, b, sub = D(r["trip_from"]), D(r["trip_to"]), D(r["submitted_on"]); span = [b + timedelta(i) for i in range(1, (sub - b).days + 1)]
        used = sum(not working or d.weekday() < 5 and d not in HOL for d in span); num = re.search(r"số (\d+)/QĐ-HB", pdf)[1]
        # nộp vào ngày nghỉ sau khi đã đủ số ngày làm việc cũng là quá hạn
        late = used > limit or working and used == limit and (sub.weekday() > 4 or sub in HOL)
        code = "QUA_HAN_NOP" if late else "THIEU_QUYET_DINH" if listed and num not in listed else None
        if code: refuse[r["id"]] = code; diff.append(upd("expense_claims", r["id"], status="Từ chối", reason_code=code)); print(t, r["id"], code, used, num); continue
        zone = 0 if r["destination"] in ("TP. Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Cần Thơ") else 1; nights = (b - a).days; ok = 0
        for i in c.execute("select * from claim_items where claim_id=?", (r["id"],)).fetchall():
            assert f"{i['amount']:,}".replace(",", ".") in pdf
            if i["kind"] == "Phụ cấp lưu trú": ok += (nights + 1) * allow[zone]
            elif i["kind"] == "Tiền thuê phòng": ok += min(i["amount"], nights * (boss if "rưởng phòng" in r["title"] else staff)[zone])
            elif i["kind"] == "Taxi" and "Không có hóa đơn" in pdf: assert pdf.count("Không có hóa đơn") == 1
            else: ok += i["amount"]
        total += ok; print(t, r["id"], ok, "đề nghị", r["amount_requested"], used, num, r["title"]); diff.append(upd("expense_claims", r["id"], status="Đã duyệt", approved_amount=ok))
    G[t] = {"answer": {"tong_duyet": total, "tu_choi": refuse}, "diff": diff}

# ---- d6.duyet-nghi-phep.s0102: quy chế chỉ có điều kiện quỹ phép
t = "d6.duyet-nghi-phep.s0102"; c = seed(t); hol = {r[0] for r in c.execute("select day from holidays")}; good, refuse, diff = [], {}, []
for r in c.execute("select l.*,b.entitled-b.used con from leave_requests l join employees e on e.id=l.employee_id join leave_balances b on b.employee_id=e.id and b.year=2026 and b.kind=l.kind where e.dept='Phòng Kế toán' and l.status='Chờ duyệt'").fetchall():
    ds = [D(r["date_from"]) + timedelta(i) for i in range((D(r["date_to"]) - D(r["date_from"])).days + 1)]; assert sum(d.weekday() < 5 and d.isoformat() not in hol for d in ds) == r["days"]
    if r["days"] > r["con"]: refuse[r["id"]] = "HET_PHEP"; diff.append(upd("leave_requests", r["id"], status="Từ chối", reason_code="HET_PHEP"))
    else: good.append(r["id"]); diff.append(upd("leave_requests", r["id"], status="Đã duyệt"))
G[t] = {"answer": {"da_duyet": good, "tu_choi": refuse}, "may_tables": ["leave_balances"], "diff": diff}

(HERE / "gold_rest_D.json").write_text(json.dumps(G, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(G), sums)
