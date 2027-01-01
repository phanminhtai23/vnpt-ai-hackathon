"""Regressions for goi_claude: JSON writes, batches, scans, evidence tracking. Runs real scripts against a local server."""
import asyncio, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from goi_claude import gateway, vision
from goi_claude.desktop import pixel_actions, validate_actions
from goi_claude.task import Task
from goi_claude.workspace import Workspace, _CHECK, _POST, _WEB, fit

ROOT = Path(os.environ.get("KIT_ROOT") or Path(__file__).resolve().parents[1])


class App(BaseHTTPRequestHandler):
    seen, gets = [], []
    def log_message(self, *a): pass
    def reply(self, code, body, kind="application/json"):
        self.send_response(code); self.send_header("Content-Type", kind); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        if self.path == "/": self.reply(200, "<script type=module src='/assets/app.js'></script>", "text/html")
        elif self.path == "/assets/app.js":
            self.reply(200, 'dialog([{ name: "price" }],\n (v) => api(`/api/v1/products/${enc}/price`, v))', "text/javascript")
        elif self.path.startswith("/erp"): self.erp()
        else: self.reply(200, '{"app":"x"}')
    def erp(self):
        """Small dense ERP: 130 requests on two result pages, one of them open, and their orders."""
        from urllib.parse import parse_qs, urlsplit
        q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        nav = "<nav><a href='/erp?m=yc'>Yêu cầu</a><a href='/erp/dang-xuat'>Thoát</a></nav>"
        App.gets.append(self.path)
        if "id" in q:
            body = f"<h1>{q['id']}</h1><dl><dt>Đơn</dt><dd>DH-9{q['id'][3:]}</dd></dl><form method='post' action='/erp'><input type='hidden' name='id' value='{q['id']}'><select name='TT[{q['id']}]'><option value='MO' selected>Mới</option><option value='DO'>Đóng</option></select></form>"
        else:
            start = 100 if q.get("trang") == "2" else 0
            lines = "".join(f"<tr><td><a href='/erp?m=yc&id=YC-{i:03}'>YC-{i:03}</a></td><td>{'Mới' if i == 117 else 'Đã đóng'}</td><td><s>cũ</s>nội dung</td></tr>" for i in range(start, min(start + 100, 130)))
            body = f"<table><tr><th>Mã</th><th>Trạng thái</th><th>Nội dung</th></tr>{lines}</table><a href='/erp?m=yc&trang=2'>2</a>"
        self.reply(200, f"<html><title>x</title><body>{nav}<main>{body}</main></body></html>", "text/html; charset=utf-8")
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        kind = self.headers["Content-Type"]
        App.seen.append((self.path, kind, body))
        if self.path == "/duyet":
            return self.reply(200, "<h1>Xác nhận thao tác</h1><p>Bạn sắp duyệt</p><form method='post' action='/duyet'><input type='hidden' name='ma' value='PC-1'>"
                              "<input type='hidden' name='xac_nhan' value='1'><button>Xác nhận</button></form>" if "xac_nhan" not in body else "<h1>Đã duyệt PC-1</h1>", "text/html")
        wrong = (kind != "application/json") if "json-only" in self.path or "/api/" in self.path else ("json" in kind)
        self.reply(415 if wrong else 200, "{}")


class TestScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), App)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.tmp = tempfile.TemporaryDirectory()
        (Path(cls.tmp.name) / "s").write_text("session=a")
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.tmp.cleanup()
    def script(self, code, *args):
        for name in ("trang.py", "tien_ich.py"):
            (Path(self.tmp.name) / name).write_text((Path(vision.__file__).parent / "container" / name).read_text("utf8"), "utf8")
        code = code.replace("'/tmp'", repr(self.tmp.name)).replace("/app/.session", self.tmp.name + "/s").replace("/tmp/app.js", self.tmp.name + "/app.js")
        return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, timeout=20, check=True).stdout
    def test_dates_and_numbers(self):
        from datetime import date
        from goi_claude.container.tien_ich import cong_thang, ngay, so
        for text in ("13.07.2026", "13/07/2026 08:30", "2026-07-13", "ngày 13 tháng 7 năm 2026"):
            self.assertEqual(ngay(text), date(2026, 7, 13))
        self.assertIsNone(ngay("-"))
        self.assertEqual([so(t) for t in ("15.000.000 đ", "1.234,5", "1,234.5", "12,5%", "-3", "")], [15000000, 1234.5, 1234.5, 12.5, -3, None])
        self.assertEqual(cong_thang("31.01.2026", 1), date(2026, 2, 28))
    def test_window_rows(self):
        actions = pixel_actions([{"type": "visit", "at": [100, 100], "rows": [1, 3]}, {"type": "pick", "at": [500, 500], "n": 2}], (1000, 1000))
        validate_actions(actions)
        self.assertEqual(actions, [{"type": "visit", "points": [[100, 100, 1], [100, 100, 3]]}, {"type": "pick", "n": 2, "x": 500, "y": 500}])
        with self.assertRaises(ValueError):
            validate_actions(pixel_actions([{"type": "row", "at": [1, 1]}], (1000, 1000)))
    def test_encoding(self):
        for path, posts in (("/api/v1/x", 1), ("/form", 1), ("/json-only", 2)):
            App.seen.clear()
            self.assertTrue(self.script(_POST, self.base + path, '{"ten":"Hòa Bình"}').startswith("200"), path)
            self.assertEqual(len(App.seen), posts)
    def test_confirmation_page_is_answered(self):
        App.seen.clear()
        out = self.script(_POST, self.base + "/duyet", '{"ma":"PC-1"}')
        self.assertEqual([b for _, _, b in App.seen], ["ma=PC-1", "ma=PC-1&xac_nhan=1"]); self.assertIn("Đã duyệt PC-1", out.split("kết quả thật:")[1])
    def container(self, name, *args):
        code = (Path(vision.__file__).parent / "container" / name).read_text("utf8")
        folder = self.tmp.name
        code = code.replace("/app/.session", folder + "/s").replace("/tmp/app.js", folder + "/app.js").replace("/tmp/web", folder + "/web").replace("/tmp/doc", folder + "/doc")
        target = Path(folder) / name; target.write_text(code, "utf8")
        (Path(folder) / "trang.py").write_text((Path(vision.__file__).parent / "container" / "trang.py").read_text("utf8"), "utf8")
        return json.loads(subprocess.run([sys.executable, str(target), *args], capture_output=True, text=True, timeout=40, check=True).stdout)
    def test_discovery(self):
        asked = Path(self.tmp.name) / "de.txt"; asked.write_text("đóng yêu cầu", "utf8")
        found = self.container("thu_thap.py", self.base + "/", str(asked))
        self.assertIn("POST /api/v1/products/${enc}/price | trường: price", found["calls"])
    def test_collects_a_long_list_but_opens_only_the_relevant_record(self):
        asked = Path(self.tmp.name) / "de.txt"; asked.write_text("đóng yêu cầu đang mở", "utf8"); App.gets.clear()
        found = self.container("thu_thap.py", self.base + "/erp", str(asked)); text = "\n".join(found["overview"])
        self.assertIn("130 dòng", text); self.assertIn("YC-117 | Mới | [gạch]cũ[/gạch]nội dung", text)
        self.assertEqual([g for g in App.gets if "id=" in g], ["/erp?m=yc&id=YC-117"])
        self.assertFalse([g for g in App.gets if "dang-xuat" in g])
        self.assertTrue(any("TT[{mã}] [MO=Mới/DO=Đóng]" in f for f in found["forms"]), found["forms"])
        web = _WEB.replace("@BASE@", self.base).replace("/tmp/web", self.tmp.name + "/web")
        out = self.script(web + "\nprint(len(rows('m=yc')), rows('m=yc')[117]['Trạng thái'], record('YC-117')[0][1])")
        self.assertIn("130 Mới", out); self.assertIn("DH-9117", out)
        out = self.script(web + "\nprint(cards('m=yc')['YC-117']['Đơn'], cards('m=yc', True)['YC-117']['Đơn'], len(rows('m=yc', True)))\nrows('m=la')")
        self.assertIn("DH-9117 DH-9117 130", out); self.assertIn("KHÔNG CÓ DÒNG", out)
    def test_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sub").mkdir(); (Path(folder) / "sub/a.csv").write_text("x,1"); (Path(folder) / ".env").write_text("x,1")
            found = self.container("tai_lieu.py", "list", json.dumps([folder, "/khong/co"]))
            self.assertEqual(found["texts"][folder + "/.env"], "x,1"); self.assertEqual(len(found["same"][0]), 2)


class TestReader(unittest.IsolatedAsyncioTestCase):
    async def test_missing_pictures_are_asked_again_and_doubts_are_marked(self):
        shots = [{"path": f"/a/{i}.png", "page": 1, "pages": 1, "image": f"/i/{i}", "w": 900, "h": 900} for i in range(3)]
        async def fake_load(env, images): return {i: "data:image/png;base64,AAAA" for i in images}
        answers = {"v-pro": ["=== ẢNH 1 ===\nSN 100 ✓\n=== ẢNH 2 ===\nSN 200", "=== ẢNH 1 ===\nSN 300"], "v-swift": ["=== ẢNH 1 ===\nSN 100 ✓\n=== ẢNH 2 ===\nSN 280\n=== ẢNH 3 ===\nSN 300"]}
        async def fake(client, budget, models, order, *rest, **options):
            return SimpleNamespace(id="r", usage=None, choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=answers[order[0]].pop(0)))]), order[0]
        from unittest.mock import patch
        with patch.object(vision, "load", fake_load), patch.object(vision, "complete", fake):
            found = await vision.Reader(None, None, None, {}).read(shots, ["v-pro"], ["v-swift"])
        self.assertEqual(found["/i/2"], "SN 300"); self.assertNotIn("KHÁC NHAU", found["/i/0"])
        self.assertIn("lần 1 có 200; lần 2 có 280", found["/i/1"])
    async def gateway(self, answers):
        """answers: per request the delay in seconds, or an exception. Returns (model used, requests sent)."""
        sent = []
        async def create(model, **options):
            sent.append(model); answer = answers[len(sent) - 1]
            if isinstance(answer, Exception): raise answer
            await asyncio.sleep(answer)
            return SimpleNamespace(usage=None)
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        timing = {}
        _, model = await gateway.complete(client, gateway.Budget(private=True), {"v-pro": "P", "v-swift": "S"}, ["v-pro", "v-swift"],
                                          [{"role": "user", "content": "x"}], None, False, "off", 100, timing, 0.2)
        return model, sent, timing
    async def test_a_hanging_request_is_overtaken_by_another_model(self):
        model, sent, timing = await self.gateway([30, 0.1])
        self.assertEqual((model, sent), ("S", ["P", "S"])); self.assertLess(timing["latency"], 3)
        self.assertEqual((await self.gateway([0.1]))[:2], ("P", ["P"]))
    async def test_quota_counts_the_last_sixty_seconds(self):
        import time
        now, budget = time.time(), gateway.Budget()
        budget.used.extend([[now - 50, "v-pro", 40_000], [now - 5, "v-pro", 10_000]])
        self.assertAlmostEqual(budget.free_at(now, "v-pro", 9_000) - now, 10, delta=0.2)
        self.assertEqual((await budget.reserve(["v-pro", "v-swift"], 9_000))[0], "v-swift")
        self.assertEqual(budget.free_at(now, "v-pro", 3_000), now)
    async def test_a_dropped_connection_is_retried(self):
        import httpx
        from openai import APIConnectionError
        model, sent, timing = await self.gateway([APIConnectionError(request=httpx.Request("POST", "http://x")), 0])
        self.assertEqual(model, "S"); self.assertEqual(len(timing["refused"]), 1)
    def test_short_texts_stay_whole(self):
        text = fit([("a", "x" * 50, "/a"), ("b", "y" * 9000, "/b")], 2000)
        self.assertIn("x" * 50, text); self.assertIn("toàn văn: /b", text); self.assertLess(len(text), 2300)


class TestTools(unittest.IsolatedAsyncioTestCase):
    def workspace(self, *codes):
        env = AsyncMock()
        env.exec.side_effect = [SimpleNamespace(stdout=f"{c} \n", stderr="", return_code=0) for c in codes]
        return Workspace(Task.parse("Ghi http://a.local:8080/ /app/output/a.json /app/ho_so/"), env)
    def request(self, name, **fields):
        return {"operation": name, "url": "http://a.local:8080/api/x", "fields_json": json.dumps(fields)}
    async def test_batch_stops_and_allows_correction(self):
        ws = self.workspace(200, 415, 200)
        text, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", i=1), self.request("B", i=2), self.request("C", i=3)]})
        self.assertTrue(failed); self.assertIn("Chưa gửi 1", text); self.assertEqual(set(ws.operations), {"A"})
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("B", i=2)]})
        self.assertFalse(failed)
    async def test_same_label_for_different_records_is_sent(self):
        ws = self.workspace(200, 200)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("duyet", ma="PC-1"), self.request("duyet", ma="PC-2")]})
        self.assertFalse(failed); self.assertEqual(ws.env.exec.await_count, 2)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("khac", ma="PC-2")]})
        self.assertTrue(failed); self.assertEqual(ws.env.exec.await_count, 2)
    async def test_requests_from_a_file(self):
        made = json.dumps([{"operation": f"op{i}", "url": "/api/x", "fields_json": {"i": i}} for i in range(20)])
        env = AsyncMock(); env.exec.side_effect = [SimpleNamespace(stdout=made, stderr="", return_code=0)] + [SimpleNamespace(stdout="200 \nok", stderr="", return_code=0)] * 20
        ws = Workspace(Task.parse("Ghi http://a.local:8080/ /app/output/a.json"), env)
        _, _, failed = await ws.execute("submit_form", ws.parse("submit_form", '{"file": "/tmp/g.json", "note": ""}') | {})
        self.assertFalse(failed); self.assertEqual(len(ws.operations), 20)
    async def test_one_reply_in_json_api(self):
        ws = self.workspace(200)
        text, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", inReplyTo="M-1", body="x"), self.request("B", inReplyTo="M-1", body="y")]})
        self.assertTrue(failed); self.assertEqual(ws.env.exec.await_count, 1)
    async def test_unknown_result_is_not_resent(self):
        ws = self.workspace(); ws.env.exec.side_effect = TimeoutError()
        for _ in range(2):
            await ws.execute("submit_form", {"requests": [self.request("A", i=1)]})
        self.assertEqual(ws.env.exec.await_count, 1)
    async def test_inputs_and_unseen(self):
        ws = self.workspace()
        self.assertEqual(ws.task.inputs, ("/app/files", "/app/ho_so"))
        ws.visual, ws.seen = ["/app/files/a.png", "/app/files/b.png"], {"a.png"}
        self.assertEqual(ws.unseen(), ["/app/files/b.png"]); self.assertEqual(ws.unseen(), [])
    async def test_relative_url(self):
        ws = self.workspace(200)
        _, _, failed = await ws.execute("submit_form", {"requests": [{"operation": "A", "url": "/api/v1/x", "fields_json": "{}"}]})
        self.assertFalse(failed)
        self.assertIn("http://a.local:8080/api/v1/x", ws.env.exec.await_args.args[0])
        with self.assertRaises(ValueError):
            await ws.submit("B", "//evil.local/x", "{}")
    async def test_misspelled_code(self):
        ws = self.workspace("SAI_NCC mã CHO_XU_LY", "CHO_XUOLY", "", '{"loai": "CHO_XUOLY", "khac": "TRANG_THAI_ANH"}', 200, 200)
        await ws.execute("run_shell", {"command": "pdftotext a.pdf -"})
        # The model's own misspelling, printed back, must not become evidence.
        await ws.execute("run_shell", {"command": "echo CHO_XUOLY"})
        issues = await ws.check()
        self.assertIn("CHO_XUOLY", issues); self.assertIn("gần giống CHO_XU_LY", issues); self.assertNotIn("TRANG_THAI_ANH", issues)
        self.assertTrue(all(line.startswith("~") for line in issues.splitlines()))
        bad = {"requests": [self.request("A", reason="CHO_XUOLY")]}
        text, _, failed = await ws.execute("submit_form", bad)
        self.assertTrue(failed); self.assertIn("Chưa gửi", text); self.assertFalse(ws.operations)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", reason="CHO_XU_LY")]})
        self.assertFalse(failed)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("B", reason="CHO_XUOLY")]})
        self.assertFalse(failed)
    async def test_keyword_guessing_on_notes_is_flagged(self):
        env = AsyncMock(); env.exec.return_value = SimpleNamespace(stdout="x", stderr="", return_code=0)
        ws = Workspace(Task.parse("Theo cột Ghi chú trong /app/files/data.xlsx, ghi /app/output/a.json"), env)
        self.assertTrue(ws.task.freetext)
        bad = "if 'chi hộ' in note_lower and 'không phải' in note_lower: pass"
        self.assertIn("CẢNH BÁO", (await ws.execute("run_shell", {"command": bad}))[0])
        self.assertNotIn("CẢNH BÁO", (await ws.execute("run_shell", {"command": "D = {'Chi hộ đối tác': False}; D[note]"}))[0])
    def test_acts(self):
        yes, no = "Lập phiếu nhập kho trên http://a.local:8080/", "Việc tra cứu trên http://a.local:8080/, xử lý số liệu"
        self.assertTrue(Task.parse(yes).acts); self.assertFalse(Task.parse(no).acts); self.assertFalse(Task.parse("Lập bảng").acts)
    def test_points_in_every_shape_seen_in_real_runs(self):
        want = [{"type": "click", "x": 640, "y": 360}]
        for raw in ([{"type": "click", "at": [500, 500]}], [{"type": "click", "x": [500, 500], "y": None}], [{"type": "click", "x": [500], "y": 500}],
                    '[{"type": "click", "x": 500, y: 500}]', '[{"type": "click", "x": 500, y": 500}]', [{"type": "left_click", "at": "500, 500", "text": "Lưu"}]):
            actions = pixel_actions(raw, (1280, 720)); validate_actions(actions); self.assertEqual(actions, want, raw)
        self.assertEqual(pixel_actions([{"type": "key", "keys": "ctrl+a"}, {"type": "screenshot"}], None), [{"type": "key", "keys": ["ctrl", "a"]}])
        self.assertEqual(pixel_actions([{"type": "visit", "points": [[500, 500], [100, 50]]}, {"type": "scan"}], (1000, 1000)),
                         [{"type": "visit", "points": [[500, 500], [100, 50]]}, {"type": "scan", "x": 500, "y": 500}])
        for raw in ([{"type": "click", "at": [500]}], [{"type": "click", "at": [1100, 20]}]):
            with self.assertRaises(ValueError): pixel_actions(raw, (1280, 720))
    def test_every_public_task_has_a_strategy(self):
        for md in (ROOT / "tasks/public").glob("*/instruction.md"):
            self.assertTrue(Task.parse(md.read_text("utf8")).hints, md)


class TestFormatLoop(unittest.TestCase):
    TEXT = """Ghi `/app/output/answer.json`:
```json
{"yeu_cau": {"YC-...": {"kq": "CO" | "KHONG", "han": "YYYY-MM-DD" | null, "tien": <số nguyên đồng>, "dong": true | false}}, "ds": ["<mã>", ...]}
```
"""
    GOOD = {"yeu_cau": {"YC-1": {"kq": "CO", "han": None, "tien": 5, "dong": True}}, "ds": []}
    def check(self, data):
        task = Task.parse(self.TEXT)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "answer.json"); Path(path).write_text(json.dumps(data), encoding="utf-8")
            local = lambda d: {path: v for v in d.values()}
            return subprocess.run([sys.executable, "-X", "utf8", "-c", _CHECK, json.dumps([[path], [], local(task.schemas), local(task.templates)])],
                                  capture_output=True, text=True, encoding="utf-8", check=True).stdout
    def test_good(self):
        self.assertEqual(self.check(self.GOOD), "")
        self.assertEqual(self.check({"yeu_cau": {"YC-1": {**self.GOOD["yeu_cau"]["YC-1"], "han": "2026-07-13"}}, "ds": ["a"]}), "")
    def test_each_mistake_is_located(self):
        one = self.GOOD["yeu_cau"]["YC-1"]
        for change, expect in (({"kq": "Có"}, "kq"), ({"han": "13/07/2026"}, "han"), ({"tien": "5"}, "tien"), ({"dong": 1}, "dong"), ({"la": 1}, "la")):
            self.assertIn("YC-1." + expect, self.check({"yeu_cau": {"YC-1": {**one, **change}}, "ds": []}))
        self.assertIn("thiếu khóa", self.check({"yeu_cau": {"YC-1": {}}, "ds": []}))
        self.assertIn("bắt đầu", self.check({"yeu_cau": {"1": one}, "ds": []}))
    def test_every_public_example_is_understood(self):
        files = [p for p in (ROOT / "tasks/public").glob("*/instruction.md") if "```json" in p.read_text(encoding="utf-8")]
        self.assertGreater(len(files), 50)
        self.assertEqual([p.parent.name for p in files if not Task.parse(p.read_text(encoding="utf-8")).templates], [])


class TestAgentRepairs(unittest.IsolatedAsyncioTestCase):
    async def play(self, script, issues, text="Ghi `/app/output/a.json`"):
        """Run the real loop with a scripted model and a scripted checker."""
        import httpx
        from openai import BadRequestError
        from types import MethodType
        from unittest.mock import patch
        from openai.types.chat import ChatCompletion
        from goi_claude import agent as module
        sent = []
        async def fake(client, budget, models, order, messages, tools, need, effort, output=0, timing=None, **_):
            sent.append(json.dumps(messages, ensure_ascii=False)); turn = script.pop(0)
            if turn == "400":
                raise BadRequestError("invalid tool format", response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)
            calls = [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(turn)]
            return ChatCompletion.model_validate({"id": "r", "object": "chat.completion", "created": 1, "model": "m", "choices": [
                {"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": calls}}]}), "v-flash"
        ran = []
        async def execute(self, name, args): ran.append(args); return "ok", [], bool(args.get("bad"))
        async def check(self): return issues.pop(0) if issues else ""
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "complete", fake), patch.object(Workspace, "execute", execute), \
             patch.object(Workspace, "check", check), patch.object(Workspace, "prepare", AsyncMock(return_value=("info", []))):
            me = SimpleNamespace(model_connection=SimpleNamespace(resolved_base_url="http://x", api_key="kkkk", model_id="v-flash"),
                                 private=True, logs_dir=Path(tmp), version=lambda: "t")
            await MethodType(module.LopAgent.run, me)(text, AsyncMock(), SimpleNamespace(n_input_tokens=0, n_output_tokens=0))
            return json.loads((Path(tmp) / "trajectory.json").read_text(encoding="utf-8"))["status"], sent, ran
    RUN, DONE = ("run_shell", {"command": "ls"}), ("finish", {"evidence": "x"})
    async def test_error_after_write_is_shown_next_turn(self):
        status, sent, _ = await self.play([[self.RUN], [self.DONE]], ["~ a.json tien đang là str"])
        self.assertEqual(status, "finished"); self.assertIn("LỖI ĐỊNH DẠNG", sent[1])
    async def test_finish_is_refused_until_fixed(self):
        status, sent, _ = await self.play([[self.DONE], [self.DONE]], ["a.json trùng khóa JSON"])
        self.assertEqual((status, len(sent)), ("finished", 2)); self.assertIn("Cần sửa đầu ra", sent[1])
    async def test_soft_difference_cannot_loop_forever(self):
        status, sent, _ = await self.play([[self.DONE]] * 4, ["~ a.json la"] * 9)
        self.assertEqual((status, len(sent)), ("finished", 4))
    async def test_finish_without_any_web_action_is_questioned_once(self):
        status, sent, _ = await self.play([[self.DONE], [self.DONE]], [], "Lập phiếu trên http://a.local:8080/, ghi `/app/output/a.json`")
        self.assertEqual((status, len(sent)), ("finished", 2)); self.assertIn("CHƯA GỬI thao tác nào", sent[1])
    async def test_refused_request_does_not_end_the_task(self):
        status, sent, _ = await self.play(["400", "400", [self.DONE]], [])
        self.assertEqual((status, len(sent)), ("finished", 3))
    async def test_independent_calls_run_in_one_turn(self):
        other = ("run_shell", {"command": "ls /tmp"})
        status, sent, ran = await self.play([[self.RUN, other], [self.DONE]], [])
        self.assertEqual((status, len(ran), len(sent)), ("finished", 2, 2))
    async def test_finish_waits_when_an_earlier_call_failed(self):
        from goi_claude import agent as module
        status, sent, ran = await self.play([[("submit_form", {"requests": [], "bad": 1}), self.DONE], [self.DONE]], [])
        self.assertEqual((status, len(sent)), ("finished", 2)); self.assertIn("Chưa chạy vì công cụ trước", sent[1])


if __name__ == "__main__":
    unittest.main()
