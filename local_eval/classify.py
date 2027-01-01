"""Phân loại 100 task public theo kiểu thao tác và kiểu bẫy -> PHAN_LOAI.md. Chỉ để đội phân tích, harness không đọc."""
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
TASKS = HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public"
SKIN = {"mot-trang": "web: một trang, chỉ API JSON", "co-dien": "web: form HTML", "quan-tri": "web: form HTML", "tab-erp": "web: form HTML"}
TRAPS = {
    "ảnh phải đọc bằng mắt": lambda t, f: any(x.endswith((".png", ".jpg")) for x in f),
    "thư và đính kèm": lambda t, f: "hộp thư" in t or "hop_thu" in t,
    "quy chế PDF": lambda t, f: "quy chế" in t or "chính sách" in t or "quy trình" in t or "thể lệ" in t,
    "ghi/gửi đúng một lần": lambda t, f: bool(re.search(r"đúng \**\s*1 thư|không sửa lại được|mỗi sản phẩm một phiếu|\*\*một\*\* đơn", t)),
    "lọc phạm vi (không đụng đối tượng khác)": lambda t, f: bool(re.search(r"không (?:thao tác lên|đụng)|không được đụng|chỉ (?:xử lý|thao tác|sửa)|phòng khác", t)),
    "cây thư mục đầu ra": lambda t, f: bool(re.search(r"/app/output/[\w-]+/", t)),
}
kinds, traps, lines = defaultdict(list), defaultdict(list), []
for d in sorted(TASKS.iterdir()):
    text = (d / "instruction.md").read_text(encoding="utf-8").lower()
    files = [p.name.lower() for p in (d / "environment").rglob("*") if p.is_file()]
    env = next((d / "environment").glob("*/biz.env"), None)
    skin = re.search(r"BIZ_SKIN=([\w-]+)", env.read_text(encoding="utf-8")) if env else None
    if "gui.local" in text: kind = "GUI qua HTTP (Chromium)"
    elif "display=:99" in text: kind = "GUI X11"
    elif ".local" in text: kind = SKIN.get(skin[1] if skin else "", "web: chưa rõ giao diện")
    elif ".xlsx" in text: kind = "file: bảng tính"
    elif d.name.startswith("d4"): kind = "file: đọc chứng từ"
    else: kind = "file: hệ thống, nhật ký, tài liệu"
    kinds[kind].append(d.name)
    for name, test in TRAPS.items():
        if test(text, files): traps[name].append(d.name)
assert sum(map(len, kinds.values())) == 100
out = ["# Phân loại 100 task public", "", "Sinh bởi `classify.py`. Dạng bẫy nhận bằng từ khóa trong đề nên chỉ gần đúng.", ""]
for title, groups in (("Kiểu thao tác (mỗi bài đúng một nhóm)", kinds), ("Kiểu bẫy (một bài có thể nhiều bẫy)", traps)):
    out += [f"## {title}", "", "| Nhóm | Số bài | Bài |", "|---|---:|---|"]
    out += [f"| {k} | {len(v)} | {', '.join(v)} |" for k, v in sorted(groups.items(), key=lambda x: -len(x[1]))] + [""]
(HERE / "PHAN_LOAI.md").write_text("\n".join(out), encoding="utf-8")
import sys; sys.stdout.reconfigure(encoding="utf-8")
for g in (kinds, traps):
    for k, v in sorted(g.items(), key=lambda x: -len(x[1])): print(len(v), k, sorted({x.rsplit('.', 1)[0] for x in v}) if g is kinds else "")
