"""Chấm thử trên máy một thư mục job của Harbor bằng đáp án tham khảo (gold.json).

    python grade.py <thư mục job>            chấm mọi lượt
    python grade.py <thư mục job> -v         in cả các mục đúng
    python grade.py --selftest               tự kiểm script chấm

Chỉ ĐỌC thư mục job (sửa job sau khi chạy là vi phạm thể lệ). Điểm là ƯỚC LƯỢNG, không phải điểm BTC."""
import argparse, copy, csv, hashlib, json, sys, tempfile, unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
norm = lambda s: " ".join(unicodedata.normalize("NFC", str(s)).split())


def load(path):
    try: return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError): return None


def read_diff(trial):
    """None nếu không có nhật ký hoặc nhật ký bị cắt (thiếu dòng _end)."""
    for name in ("db_diff.jsonl", "gui_diff.jsonl"):
        p = trial / "artifacts/out" / name
        if p.is_file():
            rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
            if rows and "_end" in rows[-1]:
                return [r for r in rows[:-1] if r.get("table") != "audit_log"]
    return None


def canon(v):
    """Danh sách trong answer.json so không kể thứ tự; true khác 1."""
    if isinstance(v, dict): return {k: canon(x) for k, x in v.items()}
    if isinstance(v, list): return sorted((canon(x) for x in v), key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    return norm(v) if isinstance(v, str) else (type(v).__name__, v) if isinstance(v, bool) else v


def load_golds():
    golds = {}
    for name in ("gold.json", "gold_xlsx.json", "gold_d2.json", "gold_50.json", *sorted(p.name for p in HERE.glob("gold_rest_*.json"))): golds.update(load(HERE / name) or {})
    return golds


def changed(e): return {k for k, v in e["row"].items() if v != (e.get("old") or {}).get(k)}


def money(line, body):
    """'Tổng cộng: 123' khớp '123', '123.000' hay '123,000', kèm đơn vị, trên cùng một dòng nhãn."""
    label, _, value = line.partition(":")
    value = value.replace("đồng", "").strip()
    return value.isdigit() and any(l.strip().startswith(label + ":") and "".join(filter(str.isdigit, l)) == value for l in unicodedata.normalize("NFC", str(body)).splitlines())


def same_file(data, want):
    kind, _, value = want.partition(":")
    if kind == "sha": return hashlib.sha256(data).hexdigest() == value
    text = data.decode("utf-8", "replace")
    try: return json.loads(text) == json.loads(value)
    except ValueError: return [l.rstrip() for l in text.strip().splitlines()] == [l.rstrip() for l in value.strip().splitlines()]


def sheet_checks(gold, out, trial):
    """Ô công thức không có giá trị lưu sẵn thì báo rõ, vì máy này không có LibreOffice để tính lại."""
    import openpyxl
    g = gold.get("xlsx") or gold["table"]; res = []
    try: values, raw = (openpyxl.load_workbook(out / g["file"], data_only=d) for d in (True, False))
    except Exception as e: return [("mo_duoc_tep", False, str(e)[:150])]
    same = lambda a, b: (a in (None, "") and b in (None, "")) or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 0.5e-2) or (isinstance(a, str) and isinstance(b, str) and norm(a) == norm(b))
    formula = [c.coordinate for w in raw for r in w.iter_rows() for c in r if isinstance(c.value, str) and c.value.startswith("=") and values[w.title][c.coordinate].value is None]
    if "xlsx" in gold:
        if g["sheet"] not in values.sheetnames: return [("co_sheet", False, str(values.sheetnames))]
        w = values[g["sheet"]]
        for k, v in g["cells"].items(): res.append((f"o.{k}", same(w[k].value, v), f"có {w[k].value!r}, cần {v!r}"))
        if "max_row" in g:
            extra = [r for r in range(g["max_row"] + 1, w.max_row + 1) if any(c.value not in (None, "") for c in w[r])]; res.append(("khong_dong_thua", not extra, str(extra[:5])))
        src = next(iter((HERE.parent / "vnptai-track2-kit-public-100/kit/tasks/public" / trial.name.rpartition("__")[0] / "environment").rglob(g["source"])), None)
        if src:
            o = openpyxl.load_workbook(src); diff = [f"{s.title}!{c.coordinate}" for s in o for r in s.iter_rows() for c in r
                if not (s.title == g["sheet"] and c.coordinate in g["cells"]) and (s.title not in raw.sheetnames or not same(raw[s.title][c.coordinate].value, c.value) and raw[s.title][c.coordinate].value != c.value)]
            res.append(("giu_nguyen_phan_khac", not diff, str(diff[:5])))
    else:
        w = values[g["sheet"]] if g.get("sheet") in values.sheetnames else values.worksheets[0]
        if "sheet" in g: res.append(("dung_mot_sheet", values.sheetnames == [g["sheet"]], str(values.sheetnames)))
        rows = [list(r) for r in w.iter_rows(values_only=True) if any(v not in (None, "") for v in r)]
        rows = [r[:len(g["header"])] for r in rows]
        res.append(("tieu_de", rows[:1] == [g["header"]], str(rows[:1])))
        for want in g["rows"]:
            hit = [r for r in rows[1:] if same(r[0], want[0])]; res.append((f"dong.{want[0]}", len(hit) == 1 and all(map(same, hit[0], want)), f"có {hit}, cần {want}"))
        res.append(("so_dong", len(rows) - 1 == len(g["rows"]), str(len(rows) - 1)))
    if formula: res = [(n, ok, note + " (CÓ Ô CÔNG THỨC chưa có giá trị lưu, cần LibreOffice: " + ",".join(formula[:3]) + ")" if not ok else note) for n, ok, note in res]
    return res


def grade(gold, trial):
    out, checks, bad = trial / "artifacts/app/output", [], []
    add = lambda name, ok, note="": checks.append((name, bool(ok), note))

    if "answer" in gold:
        got = load(out / "answer.json")
        for k, want in gold["answer"].items():
            have = got.get(k) if isinstance(got, dict) else None
            add(f"answer.{k}", isinstance(got, dict) and k in got and canon(have) == canon(want),
                f"có {json.dumps(have, ensure_ascii=False)}, cần {json.dumps(want, ensure_ascii=False)}")
        if isinstance(got, dict) and set(got) - set(gold["answer"]): add("answer.khoa_thua", False, str(set(got) - set(gold["answer"])))
    if "csv" in gold:
        try:
            with open(out / gold["csv"]["file"], encoding="utf-8-sig", newline="") as f: got = [tuple(map(norm, r)) for r in csv.reader(f) if r]
        except (OSError, UnicodeDecodeError): got = []
        want = [tuple(map(norm, r)) for r in gold["csv"]["rows"]]
        if "header" in gold["csv"]:
            add("tieu_de", got[:1] == [tuple(map(norm, gold["csv"]["header"]))], str(got[:1])); got = got[1:]
        for r in want: add(f"dong.{r[0]}", got.count(r) == 1, "thiếu, sai hoặc lặp")
        extra = Counter(got) - Counter(want)
        add("khong_dong_thua", got and not extra, str(list(extra)[:3]))
    if "kv" in gold:
        try: got = dict(map(norm, l.split("=", 1)) for l in (out / gold["kv"]["file"]).read_text(encoding="utf-8-sig").splitlines() if "=" in l)
        except (OSError, UnicodeDecodeError): got = {}
        for k, want in gold["kv"]["values"].items(): add(k, got.get(k) == norm(want), f"có {got.get(k)!r}, cần {want!r}")

    if "tree" in gold:
        root = out / gold["tree"]["dir"]
        got = {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*") if f.is_file()} if root.is_dir() else {}
        for name, want in gold["tree"]["files"].items(): add(f"tep.{name}", name in got and same_file(got[name], want), "sai nội dung" if name in got else "thiếu")
        add("khong_tep_thua", got and not set(got) - set(gold["tree"]["files"]), str(sorted(set(got) - set(gold["tree"]["files"]))[:4]))
    if "xlsx" in gold or "table" in gold:
        checks += sheet_checks(gold, out, trial)

    if any(k in gold for k in ("diff", "decisions", "form")):
        diff = read_diff(trial)
        if diff is None:
            add("nhat_ky_ung_dung", False, "thiếu db_diff/gui_diff"); diff = []
        left = list(diff)
        for want in gold.get("diff", []):
            hits = [e for e in left if e["table"] == want["table"] and e["op"] == want["op"]
                    and all(e["row"].get(k) == v for k, v in want["match"].items())
                    and all(norm(line) in map(norm, str(e["row"].get(k)).replace("Tổng cộng: ", "\nTổng cộng: ").splitlines()) or money(line, e["row"].get(k)) for k, lines in want.get("contains", {}).items() for line in lines)
                    and ("only" not in want or changed(e) <= set(want["only"]))]
            add("app." + "/".join(map(str, want["match"].values())), len(hits) == 1, f"{len(hits)} bản ghi khớp")
            if hits: left.remove(hits[0])
        if "decisions" in gold:
            d = gold["decisions"]
            for i, code in d["by_id"].items():
                hits = [e for e in left if e["table"] == d["table"] and e["op"] == "update" and str(e["row"].get("id")) == i]
                found = {v for e in hits for v in e["row"].values() if v in d["codes"]}
                add(f"app.{d['table']}#{i}", hits and found == ({code} if code else set()), f"có {found or 'không mã'}, cần {code or 'duyệt'}; dòng: {hits[:1]}")
                for e in hits: left.remove(e)
        if "form" in gold:
            for k, want in gold["form"].items():
                hits = [e for e in left if e["table"] == "form_dap_an" and e["op"] != "delete" and e["row"].get("truong") == k]
                have = str(hits[-1]["row"].get("gia_tri") or "") if hits else ""
                if isinstance(want, int): ok = "".join(c for c in have if c.isdigit()) == str(want)
                elif k == "ty_suat": ok = have.replace("%", "").replace(",", ".").strip() == want
                else: ok = norm(have).casefold() == norm(want).casefold()
                add(f"form.{k}", ok, f"có {have!r}, cần {want!r}")
                for e in hits: left.remove(e)
        may = gold.get("may_close", [])
        bad = [e for e in left if e["table"] not in gold.get("may_tables", []) and not (e["table"] == "tickets" and e["op"] == "update" and e["row"]["id"] in may and changed(e) <= {"status"})]

    p = sum(ok for _, ok, _ in checks) / len(checks)
    return {"p": p, "clean": not bad, "reward": 0.0 if bad else (p + (p == 1)) / 2, "checks": checks, "bad": bad}


def selftest():
    """Bài làm đúng hoàn toàn phải được 1; sửa một giá trị phải dưới 1; thao tác thừa hay lặp phải bằng 0."""
    def write(root, gold, diff):
        out = root / "artifacts/app/output"; out.mkdir(parents=True); (root / "artifacts/out").mkdir()
        if "answer" in gold: (out / "answer.json").write_text(json.dumps(gold["answer"], ensure_ascii=False), encoding="utf-8")
        if "csv" in gold:
            with open(out / gold["csv"]["file"], "w", encoding="utf-8", newline="") as f: csv.writer(f).writerows(([gold["csv"]["header"]] if "header" in gold["csv"] else []) + gold["csv"]["rows"])
        for name, body in gold.get("tree", {}).get("files", {}).items():
            f = out / gold["tree"]["dir"] / name; f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(body[5:].encode() if body.startswith("text:") else body.encode())
        if "table" in gold or "xlsx" in gold:
            import openpyxl
            g = gold.get("table") or gold["xlsx"]; wb = openpyxl.Workbook(); w = wb.active; w.title = g.get("sheet", "S")
            for row in [g["header"], *g["rows"]] if "table" in gold else []: w.append(row)
            for k, v in g.get("cells", {}).items(): w[k] = v
            wb.save(out / g["file"])
        if "kv" in gold: (out / gold["kv"]["file"]).write_text("\n".join(f"{k}={v}" for k, v in gold["kv"]["values"].items()), encoding="utf-8")
        (root / "artifacts/out/db_diff.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in [*diff, {"_end": True, "n": len(diff)}]), encoding="utf-8")

    def ideal(g):
        d = [{"table": w["table"], "op": w["op"], "row": {**w["match"], **{k: "\n".join(v) for k, v in w.get("contains", {}).items()}}, "old": {k: v for k, v in w["match"].items() if k not in w.get("only", [])}} for w in g.get("diff", [])]
        d += [{"table": g["decisions"]["table"], "op": "update", "row": {"id": int(i), "x": c or "ok"}, "old": {"id": int(i)}} for i, c in g.get("decisions", {}).get("by_id", {}).items()]
        return d + [{"table": "form_dap_an", "op": "update", "row": {"truong": k, "gia_tri": str(v)}, "old": {}} for k, v in g.get("form", {}).items()]

    golds, n = load_golds(), 0
    with tempfile.TemporaryDirectory() as tmp:
        def score(gold, work, diff):
            nonlocal n; n += 1; root = Path(tmp) / str(n); write(root, work, diff); return grade(gold, root)["reward"]
        for task, g in golds.items():
            for k, v in g.get("tree", {}).get("files", {}).items():  # tệp mẫu của bài tự kiểm là chuỗi, băm lại cho khớp
                if v.startswith("sha:"): g["tree"]["files"][k] = "text:" + v
            d = ideal(g)
            assert score(g, g, d) == 1, task
            wrong = copy.deepcopy(g)
            if "answer" in g: wrong["answer"][next(iter(g["answer"]))] = "SAI"
            elif "csv" in g: wrong["csv"]["rows"][0][2] = "1"
            elif "kv" in g: wrong["kv"]["values"]["so_cv"] = "SAI"
            elif "table" in g: wrong["table"]["rows"][0][1] = 1
            elif "xlsx" in g: wrong["xlsx"]["cells"][next(iter(g["xlsx"]["cells"]))] = -1
            if "tree" in g:
                broken = copy.deepcopy(g); broken["tree"]["files"][next(iter(g["tree"]["files"]))] = "text:SAI"; assert score(g, broken, d) < 1, (task, "tệp sai")
                broken = copy.deepcopy(g); broken["tree"]["files"]["thua.txt"] = "text:x"; assert score(g, broken, d) < 1, (task, "tệp thừa")
            if any("contains" in w for w in g.get("diff", [])):
                bad = copy.deepcopy(d); [e["row"].update(body="sai") for e in bad if e["table"] == "outbox"]; assert score(g, g, bad) < 1, (task, "thư sai")
            if "form" not in g: assert score(g, wrong, d) < 1, task
            if any(k in g for k in ("diff", "decisions", "form")):
                assert score(g, g, d + [{"table": "la", "op": "insert", "row": {"id": 1}}]) == 0, task
                if g.get("diff"): assert score(g, g, d + d[:1]) == 0, (task, "lặp")
                if d: assert score(g, g, d[1:]) < 1, (task, "thiếu")
    print(f"selftest OK: {len(golds)} bài, {n} tình huống")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(); ap.add_argument("job", nargs="?", type=Path); ap.add_argument("-v", action="store_true"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest: return selftest()
    if not a.job or not a.job.is_dir(): ap.error("cần thư mục job")
    golds, total, graded, skipped, perfect = load_golds(), 0, 0, [], 0
    for trial in sorted(p for p in a.job.iterdir() if p.is_dir()):
        task = ((load(trial / "result.json") or {}).get("task_name") or trial.name.rpartition("__")[0]).split("/")[-1]
        status = (load(trial / "agent/trajectory.json") or {}).get("status", "không có trajectory")
        if task not in golds: skipped.append(f"{task} ({status})"); continue
        r = grade(golds[task], trial); total += r["reward"]; graded += 1; perfect += r["reward"] == 1
        print(f"{r['reward']:.3f}  {task}  [{status}]" + ("  (*)" if golds[task].get("unverified_diff") else "") + ("  (chỉ chấm answer.json, chưa chấm thao tác trên app)" if golds[task].get("manual_app") else ""))
        for name, ok, note in r["checks"]:
            if a.v or not ok: print(f"        {'đúng' if ok else 'SAI '} {name}" + ("" if ok else f": {note}"))
        for e in r["bad"][:3]: print("        THAO TÁC THỪA", json.dumps(e, ensure_ascii=False)[:200])
    if graded: print(f"\nĐúng hoàn toàn: {perfect}/{graded}. Điểm ước lượng: {total:.2f}/{graded} = {total / graded:.1%}")
    print("(*) cấu trúc nhật ký GUI chưa đối chiếu với lượt chạy thật")
    if skipped: print(f"Chưa có đáp án ({len(skipped)}): " + ", ".join(skipped))


if __name__ == "__main__": main()
