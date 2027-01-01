"""Chọn 50 bài: mọi bài có đáp án (bớt 3 bài trùng dạng) và một bài cho mỗi dạng chưa có đáp án."""
import json
from pathlib import Path
H = Path(__file__).parent
names = sorted(p.name for p in (H.parent / "vnptai-track2-kit-public-100/kit/tasks/public").iterdir())
gold = set(json.loads((H / "gold.json").read_text("utf8")))
bo = {"d6.hoan-tien.s0115", "d1.cap-nhat-gia-hang-loat.s0103", "d6.ap-dung-ma-giam-gia.s0107"}
fam = lambda n: n.rsplit(".", 1)[0]
co = [n for n in names if n in gold - bo]
them = {}
for n in names:
    if fam(n) not in {fam(g) for g in gold}: them.setdefault(fam(n), n)
chon = co + list(them.values())
assert len(chon) == 50 and len({fam(n) for n in chon}) == 37, (len(chon), len(them))
(H / "50bai.txt").write_text("\n".join(chon) + "\n", "utf8", newline="\n"); print("\n".join(them.values()))
