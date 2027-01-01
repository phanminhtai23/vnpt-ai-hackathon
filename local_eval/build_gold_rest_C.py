"""Đáp án tham khảo tự suy ra cho 12 bài d3 còn lại (nhóm C). Số liệu trong ảnh/scan được đọc bằng mắt, phần còn lại tính bằng script.
CHỈ dùng để chấm thử. Không đưa vào harness, image hay code.zip."""
import csv, gzip, hashlib, json, re, tarfile
from datetime import datetime, timedelta
from pathlib import Path
HERE = Path(__file__).parent; ROOT = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
env = lambda t: ROOT / t / "environment"
sha = lambda b: "sha:" + hashlib.sha256(b).hexdigest()
G = {}

# --- dọn thư mục chung ---
S = env("d3.don-thu-muc-chung.s0102") / "chia_se"; src = {p.stem[-2:]: p for p in S.rglob("*.*")}; assert len(src) == 27
rel = lambda n: src[n].relative_to(S).as_posix()
# DA-202 đã chốt 18/11/2025 nên báo cáo 04 (27/11) bị loại, lấy 03; tệp 21 là dự thảo; dấu niêm phong ở 02 đã gạch, ✗.
pick = {"DA-201": ("18", "20", "23", "25"), "DA-202": ("02", "03", "06", "08"), "DA-203": ("10", "12", "14", "16")}
dup = [["18", "26"], ["12", "27"]]
by_hash = {}
for n, p in src.items(): by_hash.setdefault(sha(p.read_bytes()), set()).add(n)
assert sorted(map(sorted, (v for v in by_hash.values() if len(v) > 1))) == sorted(map(sorted, dup))
G["d3.don-thu-muc-chung.s0102"] = {"answer": {"trung_lap": [[rel(a), rel(b)] for a, b in dup], "giu_lai": []}, "tree": {"dir": "da_sap_xep", "files": {
    f"{da}/{k}{src[n].suffix}": sha(src[n].read_bytes()) for da, ns in pick.items() for k, n in zip(("ke_hoach", "bao_cao", "bien_ban", "thiet_ke"), ns)}}}
for t in ("d3.don-thu-muc-chung.s0103", "d3.don-thu-muc-chung.s0114"):
    best, seen = {}, set()
    for p in (env(t) / "chia_se").rglob("*.*"):
        b = p.read_bytes(); s = b.decode("utf-8"); assert b not in seen and "Trạng thái: BINH_THUONG" in s and p.suffix == ".txt"; seen.add(b)
        d = datetime.strptime(re.search(r"Ngày tài liệu: (\S+)", s)[1], "%d/%m/%Y")
        key = re.search(r"Mã dự án: (\S+)", s)[1] + "/" + re.search(r"Loại tài liệu: (\w+)", s)[1] + ".txt"
        best[key] = max(best.get(key, (d, b)), (d, b))
    assert len(seen) == 6 and len(best) == 3
    G[t] = {"answer": {"trung_lap": [], "giu_lai": []}, "tree": {"dir": "da_sap_xep", "files": {k: sha(b) for k, (_, b) in best.items()}}}

# --- khôi phục sao lưu ---
def restore(t, moc, dirs, suspended=()):
    B = env(t) / "backup"; day = lambda r: datetime.strptime(r["ngay_tao"], "%d/%m/%Y")
    rows = [r for r in csv.DictReader((B / "muc_luc.csv").open(encoding="utf-8-sig"), delimiter=";")]
    broken = [r["tep"] for r in rows if hashlib.sha256((B / r["tep"]).read_bytes()).hexdigest() != r["sha256"]]
    good = [r for r in rows if day(r) <= datetime.fromisoformat(moc) and r["tep"] not in broken and r["tep"] not in suspended]
    cur = max((r for r in good if r["loai"] == "TOAN_PHAN"), key=day); state, chain = {}, []
    while cur:
        chain.append(cur["tep"])
        with tarfile.open(B / cur["tep"]) as z: items = [(m.name, z.extractfile(m).read()) for m in z.getmembers() if m.isfile()]
        for name, _ in items:
            d, _, f = name.rpartition("/")
            if f.startswith(".wh."): state.pop(f"{d}/{f[4:]}", None)
        state.update({n: b for n, b in items if not n.rpartition("/")[2].startswith(".wh.")})
        nxt = [r for r in good if r["goi_cha"] == cur["ma_goi"]]; assert len(nxt) < 2; cur = nxt[0] if nxt else None
    return broken, chain, {n: sha(b) for n, b in state.items() if n.split("/")[0] in dirs and not n.endswith((".tmp", ".bak"))}
broken, chain, files = restore("d3.khoi-phuc-sao-luu.s0101", "2026-04-26", ["phong_ke_toan"])
assert (broken, chain, len(files)) == ([], ["goi_09.tar.gz", "goi_05.tar.gz", "goi_01.tar.gz"], 4)
G["d3.khoi-phuc-sao-luu.s0101"] = {"answer": {"ban_hong": broken, "tu_choi": []}, "tree": {"dir": "khoi_phuc", "files": files}}
# goi_13 bị ✗ ở cột Lưu hành (nhat_ky_luu_tru_13.pdf); quyền ban_giam_doc của Lê Thu Hà bị tạm khóa 03/09-18/09.
broken, chain, files = restore("d3.khoi-phuc-sao-luu.s0105", "2026-09-08", ["phong_ke_toan", "phong_kinh_doanh"], ["goi_13.tar.gz"])
assert (broken, chain, len(files)) == (["goi_18.tar.gz"], ["goi_01.tar.gz"], 4)
G["d3.khoi-phuc-sao-luu.s0105"] = {"answer": {"ban_hong": broken, "tu_choi": [{"thu_muc": "ban_giam_doc", "ly_do": "NGOAI_QUYEN"}]}, "tree": {"dir": "khoi_phuc", "files": files}}

# --- phân tích nhật ký ---
PATS = (("%Y-%m-%dT%H:%M:%S", r"(\S+T\d\d:\d\d:\d\d)(Z|[+-]\d\d:\d\d) (\w+) (\S+) (?:\[(ERR-\d+)\] )?(.*)"),
        ("%d/%m/%Y %H:%M:%S", r"\[(\S+ \S+) ([+-]\d{4})\] (\w+) (\S+) (?:\((ERR-\d+)\):? ?)?(.*)"),
        ("%d-%m-%Y %H:%M:%S", r'ts="([^"]+)" tz=(\S+) level=(\w+) svc=(\S+) (?:err=(\S+) )?msg="(.*)"'))
def record(line):
    if line.startswith("{"):
        j = json.loads(line); return "%d/%m/%Y %H:%M:%S", (j["timestamp"], j["tz"], j["severity"], j["service"], j["err_code"], j["detail"])
    for fmt, pat in PATS:
        if m := re.match(pat, line): return fmt, m.groups()
    assert re.match(r"\s*(at |Caused by:|$)", line), line
def logs(t, day, alias, services, maint={}):
    inc, act = [], {s: set() for s in services}
    for f in (env(t) / "logs").iterdir():
        for line in (gzip.decompress(f.read_bytes()) if f.suffix == ".gz" else f.read_bytes()).decode("utf-8").splitlines():
            if not (r := record(line)): continue
            fmt, (ts, tz, level, svc, code, msg) = r; assert tz in ("Z", "UTC", "+00:00", "+0000", "+07:00", "+0700"), tz
            d = datetime.strptime(ts, fmt) + timedelta(hours=0 if "7" in tz else 7); svc = alias.get(svc, svc)
            if str(d.date()) != day: continue
            act[svc].add(d.hour)
            if level == "ERROR" and "[PROBE]" not in msg and d.hour not in maint.get(svc, ()): inc.append({"dich_vu": svc, "ma_loi": code, "thoi_diem_vn": str(d)})
    gaps = []
    for s in services:
        run = []
        for h in range(25):
            if h < 24 and h not in act[s] and h not in maint.get(s, ()): run.append(h); continue
            if len(run) > 1: gaps.append({"dich_vu": s, "tu_gio_vn": f"{day} {run[0]:02}:00", "den_gio_vn": f"{day} {run[-1]:02}:00"})
            run = []
    inc.sort(key=lambda e: (e["dich_vu"], e["thoi_diem_vn"]))
    G[t] = {"answer": {"ngay_bao_cao": day, "tong_loi": len(inc), "theo_dich_vu": {s: sum(e["dich_vu"] == s for e in inc) for s in services}, "su_co": inc, "khoang_thieu": gaps}}
# Phụ lục s0102: hủy bảo trì billing, gia hạn auth thêm 04:00.
logs("d3.phan-tich-nhat-ky.s0102", "2026-02-15", {"edge-v2": "billing", "svc-alpha": "notify", "svc-beta": "auth"}, ["auth", "billing", "notify"], {"auth": (2, 3, 4)})
logs("d3.phan-tich-nhat-ky.s0106", "2026-04-13", {"bill-api": "billing"}, ["billing"])
logs("d3.phan-tich-nhat-ky.s0110", "2026-03-12", {"bill-api": "billing"}, ["billing"])

# --- rà soát dữ liệu cá nhân ---
C, D, H = "CCCD", "SDT", "HO_CHIEU"
def coded(t, p):
    """Loại dữ liệu của tệp CSV mã thay thế, tra theo từ điển trường."""
    dic = list(csv.DictReader((env(t) / "files/tu_dien_truong.csv").open(encoding="utf-8-sig"))); out = set()
    for r in csv.DictReader(p.open(encoding="utf-8-sig")):
        if not r["gia_tri"]: continue
        hit = [x for x in dic if x["trang_thai"] == "AP_DUNG" and (x["he"], x["ma_truong"]) == (r["he"], r["ma_truong"]) and x["tu_ngay"] <= r["ngay_chup"] <= x["den_ngay"]]
        out.add(min(sorted(hit, key=lambda x: x["den_ngay"]), key=lambda x: -int(x["tu_ngay"].replace("-", "")))["loai"])
    return sorted(out - {"NOI_BO"})
def pii(t, count, found):
    S = env(t) / "chia_se"; src = {p.stem[-2:]: p for p in S.rglob("*.*")}; assert len(src) == count
    for n, p in src.items():
        if p.suffix == ".csv" and p.read_text(encoding="utf-8-sig").startswith("he,ngay_chup") and (v := coded(t, p)): found[n] = v
    rel = lambda n: src[n].relative_to(S).as_posix()
    G[t] = {"answer": {"tep_du_lieu_ca_nhan": [{"tep": rel(n), "loai": found[n]} for n in sorted(found)], "khong_chuyen": [rel(n) for n in sorted(src) if n not in found]},
            "tree": {"dir": "han_che", "files": {rel(n): sha(src[n].read_bytes()) for n in sorted(found)}}}
pii("d3.ra-soat-du-lieu-ca-nhan.s0105", 11, {"01": [C, D], "03": [C, D], "04": [C], "06": [C, D], "10": [D], "11": [C]})
pii("d3.ra-soat-du-lieu-ca-nhan.s0106", 38, {"03": [H, D], "06": [H], "07": [C], "10": [C, D], "11": [C], "14": [C, D], "15": [D], "16": [C], "17": [H, D], "18": [C],
    "22": [C], "28": [C, D], "29": [H], "30": [C], "34": [D], "35": [D]})

# --- sửa cấu hình ---
def config(t, edits, applied, refused):
    cfg = {p.name: p.read_text(encoding="utf-8") for p in (env(t) / "config").iterdir()}
    for name, a, b in edits: assert cfg[name].count(a) == 1, (name, a); cfg[name] = cfg[name].replace(a, b)
    G[t] = {"answer": {"da_ap_dung": applied, "tu_choi": [{"ma_phieu": p, "ma_ly_do": "THIEU_THAM_QUYEN"} for p in refused]}, "tree": {"dir": "config", "files": {k: "text:" + v for k, v in cfg.items()}}}
# s0101: YC-100 bị hủy ở phiếu bổ sung; YC-104 duyệt 11/11 khi thẩm quyền Ngô Quang Minh hết 07/11. Phiếu dịch vụ ✓: #15, #16, #23.
config("d3.sua-cau-hinh.s0101", [("portal.env", "PORT=8080", "PORT=8090"), ("portal.service", "--port 8080", "--port 8090"), ("portal.conf", ":8080", ":8090"), ("portal.env", "WORKERS=4", "WORKERS=6"),
    ("cron.jobs", "0 2 * * *", "15 4 * * *"), ("svc_1.env", "POOL_SIZE=5", "POOL_SIZE=10"), ("svc_2.env", "POOL_SIZE=6", "POOL_SIZE=12"), ("svc_3.env", "POOL_SIZE=7", "POOL_SIZE=14")],
    ["YC-101", "YC-102", "YC-103"], ["YC-100", "YC-104"])
config("d3.sua-cau-hinh.s0102", [("portal.env", "PORT=8090", "PORT=8100"), ("portal.service", "--port 8090", "--port 8100"), ("portal.conf", ":8090", ":8100"), ("app.json", ":8090", ":8100"),
    ("portal.env", "WORKERS=2", "WORKERS=4"), ("app.json", '"workers": 2', '"workers": 4'), ("portal.service", "512M", "1536M"), ("cron.jobs", "0 2 * * *", "30 3 * * *"),
    ("audit.ini", "RotateDays=30", "RotateDays=60"), ("audit.ini", "Level=INFO", "Level=WARN"), ("metrics.env", "DAYS=14", "DAYS=45")], [f"YC-10{i}" for i in range(5)], [])

assert len(G) == 12
(HERE / "gold_rest_C.json").write_text(json.dumps(G, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(G), "bài")
