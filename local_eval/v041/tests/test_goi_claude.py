"""Regressions for goi_claude: JSON writes, batches, scans, evidence tracking. Runs real scripts against a local server."""
import json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from goi_claude.desktop import validate_actions
from goi_claude.task import Task
from goi_claude.workspace import Workspace, _CHECK, _INVENTORY, _POST, _SPA

ROOT = Path(os.environ.get("KIT_ROOT") or Path(__file__).resolve().parents[1])


class App(BaseHTTPRequestHandler):
    seen = []
    def log_message(self, *a): pass
    def reply(self, code, body, kind="application/json"):
        self.send_response(code); self.send_header("Content-Type", kind); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        if self.path == "/": self.reply(200, "<script type=module src='/assets/app.js'></script>", "text/html")
        elif self.path == "/assets/app.js":
            self.reply(200, 'dialog([{ name: "price" }],\n (v) => api(`/api/v1/products/${enc}/price`, v))', "text/javascript")
        else: self.reply(200, '{"app":"x"}')
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        kind = self.headers["Content-Type"]
        App.seen.append((self.path, kind, body))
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
        code = code.replace("/app/.session", self.tmp.name + "/s").replace("/tmp/app.js", self.tmp.name + "/app.js")
        return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, timeout=20, check=True).stdout
    def test_encoding(self):
        for path, posts in (("/api/v1/x", 1), ("/form", 1), ("/json-only", 2)):
            App.seen.clear()
            self.assertTrue(self.script(_POST, self.base + path, '{"ten":"Hòa Bình"}').startswith("200"), path)
            self.assertEqual(len(App.seen), posts)
    def test_discovery(self):
        out = self.script(_SPA, self.base + "/")
        self.assertIn("POST /api/v1/products/${enc}/price", out)
        self.assertIn("price", out.split("trường gần đó:")[1])
    def test_inventory(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sub").mkdir(); (Path(folder) / "sub/a.png").write_text("x"); (Path(folder) / ".env").write_text("x")
            listing, _, visual = self.script(_INVENTORY, json.dumps([folder, "/khong/co"])).partition("\n@@")
            self.assertIn(".env", listing)
            self.assertEqual(json.loads(visual), [folder + "/sub/a.png"])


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
    def test_coordinate_pair(self):
        actions = [{"type": "click", "x": [747, 730]}, {"type": "drag", "x": 1, "y": 2, "to_x": [3, 4]}]
        validate_actions(actions)
        self.assertEqual(actions, [{"type": "click", "x": 747, "y": 730}, {"type": "drag", "x": 1, "y": 2, "to_x": 3, "to_y": 4}])
        with self.assertRaises(ValueError):
            validate_actions([{"type": "click", "x": [1, 2, 3]}])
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
        async def fake(client, budget, models, order, messages, tools, need, effort):
            sent.append(json.dumps(messages, ensure_ascii=False)); turn = script.pop(0)
            if turn == "400":
                raise BadRequestError("invalid tool format", response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)
            calls = [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(turn)]
            return ChatCompletion.model_validate({"id": "r", "object": "chat.completion", "created": 1, "model": "m", "choices": [
                {"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": calls}}]}), "v-flash"
        ran = []
        async def execute(self, name, args): ran.append(args); return "ok", None, False
        async def check(self): return issues.pop(0) if issues else ""
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "complete", fake), patch.object(Workspace, "execute", execute), \
             patch.object(Workspace, "check", check), patch.object(Workspace, "prepare", AsyncMock(return_value=("info", None))):
            me = SimpleNamespace(model_connection=SimpleNamespace(resolved_base_url="http://x", api_key="kkkk", model_id="v-flash"),
                                 private=True, logs_dir=Path(tmp), version=lambda: "t")
            await MethodType(module.LopAgent.run, me)(text, SimpleNamespace(), SimpleNamespace(n_input_tokens=0, n_output_tokens=0))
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
    async def test_extra_calls_run_only_the_first(self):
        status, sent, ran = await self.play([[self.RUN, self.RUN], [self.DONE]], [])
        self.assertEqual((status, len(ran)), ("finished", 1)); self.assertIn("1 công cụ sau chưa chạy", sent[1])


if __name__ == "__main__":
    unittest.main()
