"""Offline regressions. Only this test suite reads the kit's public task tree."""

import asyncio
import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from openai import RateLimitError
from openai.types.chat import ChatCompletion

from goi_cua_doi.agent import recent, picture, PrivateAgent
from goi_cua_doi.desktop import Desktop, screen, validate_actions
from goi_cua_doi.gateway import Budget, available_models, complete, estimated_tokens, generation_options
from goi_cua_doi.memory import Memory
from goi_cua_doi.web_guard import shell_writes
from goi_cua_doi.task import Task, FLASH, PRO, SWIFT
from goi_cua_doi.workspace import Workspace, _CHECK

ROOT = Path(__file__).resolve().parents[1]


class TestCoverage(unittest.TestCase):
    def test_private_manifest(self):
        manifest = json.loads((ROOT / "submission.json").read_text("utf8"))
        self.assertEqual(manifest, {"agent_import_path": "goi_cua_doi.agent:PrivateAgent"})
        self.assertTrue(PrivateAgent.private)

    def test_policy_effort(self):
        task = Task.parse("Dùng quy chế trong /app/files/quy_che.pdf và danh sách.")
        def effort(turn, last=-10, remaining=500, review=False, failures=0):
            return task.effort(turn=turn, remaining=remaining, failures=failures, review=review,
                               image=False, last_reasoned=last)
        self.assertEqual(effort(0), "medium")
        self.assertEqual(effort(1, 0), "off")
        self.assertEqual(task.effort(turn=2, last_reasoned=0, remaining=300, failures=0, review=False,
                                     image=False, new_sources=True), "medium")
        self.assertEqual(effort(4, 0, failures=2), "medium")
        self.assertEqual(effort(8, 2), "medium")
        self.assertEqual(effort(10, 8, review=True), "medium")
        self.assertEqual(effort(11, 9, remaining=45, review=True), "off")
        self.assertEqual(task.order(effort="medium")[0], PRO)
        self.assertEqual(generation_options(PRO, "medium")["reasoning_effort"], "medium")
        for name in (FLASH, SWIFT):
            options = generation_options(name, "medium")
            self.assertNotIn("reasoning_effort", options)
            self.assertTrue(options["extra_body"]["chat_template_kwargs"]["enable_thinking"])
            self.assertGreaterEqual(options["max_tokens"], 8192)
            self.assertEqual(generation_options(name, "off"), {"max_tokens":4096})

    def test_read_vs_write(self):
        for cmd in (
            "curl -sS http://a.local/forms | grep -i post",
            "grep 'method=\"post\"' /tmp/x",
            "python3 - <<'PY'\nprint('<form method=\"post\">')\nPY",
            "python3 -c 'print(\"requests.post(1)\")'",
            "curl -G --data-urlencode term=post http://a.local",
            "python3 - <<'PY'\nprint(form.get('method') == 'POST')\nPY",
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(shell_writes(cmd))
        for cmd in (
            "curl -sS -X POST http://a.local", "curl -XPOST http://a.local", "curl -sSX DELETE http://a.local",
            "cd /tmp && curl --data 'x=4' http://a.local", "curl -dfoo=bar http://a.local",
            "wget --post-file=/tmp/f http://a.local", "python3 -c 'requests.post(url)'",
            "python3 - <<'PY'\nreq = urllib.request.Request(url,data=b'a')\nPY",
            "python3 - <<'PY'\nrequests.request('PATCH', url)\nPY",
        ):
            with self.subTest(cmd=cmd):
                self.assertTrue(shell_writes(cmd))

    def test_recall(self):
        memory = Memory()
        for i in range(60):
            memory.note(i, f"đã xử lý {i:04} " + "d"*140)
        self.assertNotIn("đã xử lý 0030", memory.summary())
        self.assertIn("đã xử lý 0030", memory.recall("notes",query="0030"))
        key = memory.keep("x","a"*12000 + "ĐIỀU CHỈNH" + "b"*9000)
        self.assertIn(key, memory.recall("index"))
        self.assertIn("ĐIỀU CHỈNH", memory.recall("all",query="điều chỉnh"))
        self.assertIn("ĐIỀU CHỈNH", memory.recall(key,offset=12000))
        with self.assertRaises(ValueError):
            memory.recall(key,offset=-3)

    def test_public(self):
        modes, families, files, folders = Counter(), Counter(), Counter(), Counter()
        schemas = 0
        for md in sorted((ROOT / "tasks/public").glob("*/instruction.md")):
            with self.subTest(task=md.parent.name):
                task = Task.parse(md.read_text("utf8"))
                dirs = {x.name for x in (md.parent / "environment").iterdir() if x.is_dir()}
                expected = ("http" if "desktop" in dirs else "x11" if "gui" in dirs else
                            "web" if dirs & {"mail", "shop", "erp"} else "files")
                mode = ("http" if task.desktop and task.desktop.url else "x11" if task.desktop else
                        "web" if task.origins else "files")
                self.assertEqual(mode, expected)
                modes[mode] += 1
                families[md.parent.name.rsplit(".", 1)[0]] += 1
                ws = Workspace(task, None)
                self.assertEqual("run_shell" in ws.schemas, not task.desktop)
                self.assertEqual("screen" in ws.schemas, bool(task.desktop))
                self.assertEqual("write_report" in ws.schemas, bool(task.desktop and task.files))
                self.assertEqual("submit_form" in ws.schemas, bool(task.origins and not task.readonly))
                self.assertEqual(bool(task.files), dirs != {"gui"})
                self.assertEqual(set(task.order()), {FLASH, PRO, SWIFT})
                files.update(Path(f).suffix for f in task.files)
                folders.update(task.folders)
                schemas += bool(task.schemas)
        self.assertEqual(modes, {"files": 38, "web": 39, "x11": 12, "http": 11})
        self.assertEqual(len(families), 37)
        self.assertEqual(files, {".json": 71, ".xlsx": 11, ".csv": 8, ".txt": 2})
        self.assertEqual(folders.total(), 16)
        self.assertEqual(schemas, 63)

    def test_unseen(self):
        task = Task.parse("Read-only https://new.local:8888/a /app/output/a.csv /app/output/results/b.json /app/output/../secret.json")
        self.assertEqual(task.origins, ("https://new.local:8888",))
        self.assertNotIn("submit_form", Workspace(task, None).schemas)
        self.assertEqual(task.files, ("/app/output/a.csv", "/app/output/results/b.json"))
        self.assertFalse(task.folders)
        self.assertEqual(task.order(turn=2)[0], SWIFT)
        self.assertEqual(task.order(failures=2)[0], PRO)
        self.assertEqual(Task.parse("Fill /app/output/test.xlsx").order()[0], FLASH)
        self.assertEqual(Task.parse("DISPLAY = :120").desktop.display, ":120")
        self.assertEqual(Task.parse("virtual desktop").files, ())

    def test_actions(self):
        compact = [{"type":"click", "x":[57, 98]}]
        validate_actions(compact)
        self.assertEqual(compact, [{"type":"click", "x":57, "y":98}])
        validate_actions([{"type": "key", "keys": ["ctrl", "a"]}, {"type": "type", "text": "Đơn hàng"}])
        for actions in [[{"type": "click", "x": -1, "y": 2}], [{"type": "run_shell"}],
                        [{"type": "wait", "seconds": 1}] * 9, [{"type": "type", "text": ""}]]:
            with self.assertRaises(ValueError):
                validate_actions(actions)

    def test_trim_keeps_pairs(self):
        groups = [[{"role": "assistant", "content": "x"*200, "tool_calls": [{"id": i}]},
                   {"role": "tool", "content": "done", "tool_call_id": i}, picture("data:" + "A"*25000)] for i in range(5)]
        history = recent(groups, 850)
        self.assertEqual([m["role"] for m in history], ["assistant", "tool"]*2 + ["user"])
        self.assertEqual(history[0]["tool_calls"][0]["id"], history[1]["tool_call_id"])
        self.assertLess(estimated_tokens(history, []), 4000)

    def test_file_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            def check(name, content, schema=None):
                p = Path(folder) / name
                p.write_text(content, "utf8")
                spec = [[str(p)], [folder], {str(p): schema or {}}]
                return subprocess.check_output([sys.executable, "-c", _CHECK, json.dumps(spec)])
            self.assertFalse(check("no_header.csv", '001,"A,B"\n002,C'))
            self.assertTrue(check("bad.csv", "a,b\nc\n"))
            self.assertTrue(check("bad.xlsx", "not a workbook"))
            for raw in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":1e500}', '[]{}'):
                self.assertTrue(check("bad.json", raw))
            self.assertFalse(check("valid.json", '{"mã":[]}'))
            self.assertTrue(check("invalid.json", '{"mã":{}}', {"mã": "list"}))
            self.assertTrue(check("invalid.json", '{}', {"mã": "list"}))

    def test_template(self):
        path = "/app/output/example.json"
        template = path + '\n\x60\x60\x60json\n{"items": [{"id": "..."}, ...], "by_key":{"KH-...": 0}, "n": <số>}\n\x60\x60\x60'
        self.assertEqual(Task.parse(template).schemas[path], {"items":"list", "by_key":"dict", "n":"any"})
        self.assertFalse(Task.parse(template.replace("items", "ID-...").replace("by_key", "<tên>").replace('"n"', '"..."')).schemas)


class TestLoop(unittest.IsolatedAsyncioTestCase):
    async def test_private_loop(self):
        # Exercise the real Harbor run method against a scripted gateway and task.
        def reply(name, args):
            return ChatCompletion.model_validate({
                "id": "response-" + name, "model": "contest/v-pro", "created": 100,
                "object": "chat.completion", "choices": [{
                    "index": 0, "finish_reason": "tool_calls", "message": {
                        "role": "assistant", "content": "", "tool_calls": [{
                            "type": "function", "id": "call-" + name, "function": {
                                "name": name, "arguments": json.dumps(args)}}]}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 12, "total_tokens": 112}})
        with tempfile.TemporaryDirectory() as folder:
            agent = SimpleNamespace(private=True, version=lambda:"test", logs_dir=Path(folder),
                                    model_connection=SimpleNamespace(api_key="test-token", model_id="contest/v-flash",
                                                                     resolved_base_url="https://example.invalid/v1"))
            context = SimpleNamespace(n_input_tokens=None, n_output_tokens=None)
            env = AsyncMock()
            def output(command, **kwargs):
                data = "Chính sách thử nghiệm" if command.startswith("pdftotext") else ""
                if command.startswith("printf"):
                    data = "a"*4800 + "điều kiện đặc biệt" + "z"*4800
                return SimpleNamespace(stdout=data, stderr="", return_code=0)
            env.exec.side_effect = output
            client = AsyncMock()
            client.chat.completions.create.side_effect = [
                reply("run_shell", {"command":"printf dữ-liệu", "note":"đang đọc"}),
                reply("recall", {"source":"S2", "query":"điều kiện", "note":"xem giữa"}),
                reply("finish", {"evidence":"đã kiểm tra"}),
                reply("finish", {"evidence":"đã rà lại"})]
            with patch("goi_cua_doi.agent.AsyncOpenAI") as sdk, patch.dict(os.environ, VNPTAI_MODELS="contest/v-flash,contest/v-swift,contest/v-pro"):
                sdk.return_value.__aenter__.return_value = client
                await PrivateAgent.run(agent, "Đọc quy chế /app/files/quy_che.pdf", env, context)
            saved = json.loads((Path(folder)/"trajectory.json").read_text("utf8"))
            self.assertEqual(saved["status"], "finished")
            self.assertEqual(saved["quota"], "private")
            self.assertEqual(saved["steps"][0]["thinking"], "medium")
            self.assertIn("điều kiện đặc biệt", saved["steps"][1]["tool_results"][0]["content"])
            self.assertEqual(context.n_output_tokens, 48)
            self.assertEqual(env.exec.await_count, 3)

            # A new first write after several plain observations needs a
            # confirmation turn. The first proposed POST must not reach HTTP.
            client.chat.completions.create.reset_mock()
            env.exec.reset_mock()
            post = {"operation":"send:case", "url":"http://mail.local/send", "fields_json":'{"body":"ok"}'}
            client.chat.completions.create.side_effect = [
                reply("run_shell", {"command":"pwd"}),
                reply("run_shell", {"command":"ls"}),
                reply("submit_form", post),
                reply("submit_form", post),
                reply("finish", {"evidence":"x"}),
                reply("finish", {"evidence":"x"})]
            with patch("goi_cua_doi.agent.AsyncOpenAI") as sdk, patch.dict(os.environ, VNPTAI_MODELS="contest/v-flash,contest/v-swift,contest/v-pro"):
                sdk.return_value.__aenter__.return_value = client
                await PrivateAgent.run(agent, "Đọc quy chế /app/files/a.pdf rồi gửi http://mail.local", env, context)
            saved = json.loads((Path(folder)/"trajectory.json").read_text("utf8"))
            self.assertIn("Chưa gửi POST", saved["steps"][2]["tool_results"][0]["content"])
            self.assertEqual(saved["steps"][3]["thinking"], "medium")
            self.assertEqual(sum("urlencode" in call.args[0] for call in env.exec.await_args_list), 1)

    async def test_ten_pages_without_refetch(self):
        # Execute the actual container reader with fake HTTP responses. No network.
        fake_http = """
import io, email.message
def fake_get(req, timeout):
    ident = req.full_url.rsplit('/',1)[1]
    body = '<form method="post">' + 'a'*9000 + 'marker_' + ident + 'b'*91000 + 'tail_' + ident
    stream = io.BytesIO(body.encode())
    stream.headers = email.message.Message()
    stream.headers['Content-Type'] = 'text/html'
    return stream
opener.open = fake_get
"""
        with tempfile.TemporaryDirectory() as directory:
            async def execute(command, timeout_sec):
                _, _, script, urls = shlex.split(command)
                script = script.replace("Path('/app/.session').read_text().strip()", "'session=fake'")
                script = script.replace("dir='/tmp'", f"dir={directory!r}")
                script = script.replace("for i, url in enumerate", fake_http + "\nfor i, url in enumerate")
                result = subprocess.run([sys.executable, "-c", script, urls], capture_output=True,
                                        timeout=timeout_sec, text=True, encoding="utf8", check=True)
                return SimpleNamespace(stdout=result.stdout, stderr="", return_code=0)
            env = AsyncMock()
            env.exec.side_effect = execute
            ws = Workspace(Task.parse("http://shop.local:8080/admin"), env)
            urls = [f"http://shop.local:8080/{i}" for i in range(10)]
            text, _, failed = await ws.execute("read_pages", {"urls": urls})
            self.assertFalse(failed)
            self.assertTrue(all(url in text for url in urls))
            self.assertNotIn("marker_4", text)
            args = ws.parse("recall",'{"source":"S5","query":"marker_4","offset":0}')
            recalled, _, _ = await ws.execute("recall", args)
            self.assertIn("marker_4", recalled)
            self.assertTrue(next(Path(directory).glob("*/5.txt")).read_text("utf8").endswith("tail_4"))
            env.exec.assert_awaited_once()

    async def test_screen_frame(self):
        env = AsyncMock()
        encoded = base64.b64encode(b"\x89PNG\r\n\x1a\ncontentIEND\xaeB\x60\x82").decode()
        env.exec.return_value = SimpleNamespace(stdout=f"progress\nBEGIN_IMAGE\n{encoded}\nEND_IMAGE\n", stderr="", return_code=0)
        _, result = await screen(env, Desktop(), [{"type": "click", "x": [1], "y": 2}])
        self.assertEqual(result, "data:image/png;base64," + encoded)
        env.exec.return_value.stdout = "BEGIN_IMAGE\nbad#bytes\nEND_IMAGE\n"
        with self.assertRaises(ValueError):
            await screen(env, Desktop(), [])
        self.assertEqual(env.exec.await_count, 2)

    async def test_tool_boundaries(self):
        env = AsyncMock()
        ws = Workspace(Task.parse("DISPLAY=:100 /app/output/answers.json"), env)
        with self.assertRaises(ValueError):
            ws.parse("run_shell", '{"command":"ls"}')
        with self.assertRaises(ValueError):
            await ws.execute("write_report", {"path":"/app/output/other.json", "content":"{}"})
        browser = Workspace(Task.parse("http://gui.local:8000"), env)
        for chord in (["Ctrl","w"], ["alt","F4"], ["control","Shift","w"]):
            text, _, failed = await browser.execute("screen", {"actions":[{"type":"key", "keys":chord}]})
            self.assertTrue(failed)
            self.assertIn("Ctrl+1", text)
        ws = Workspace(Task.parse("https://internal.local:8888/"), env)
        for url in ["https://internal.local:8888.other/", "https://other.local/"]:
            with self.assertRaises(ValueError):
                await ws.execute("read_pages", {"urls":[url]})
        env.exec.assert_not_called()

    async def test_desktop_bounds(self):
        ws = Workspace(Task.parse("DISPLAY=:77"), AsyncMock())
        header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x05\x00\x00\x00\x03\x20"
        frame = "data:image/png;base64," + base64.b64encode(header).decode()
        ws.remember_frame(frame)
        self.assertEqual(ws.size, (1280, 800))
        _, image, failed = await ws.execute("screen", {"actions": [{"type":"click","x":16,"y":800}]})
        self.assertTrue(failed)
        self.assertEqual(image, frame)
        ws.env.exec.assert_not_called()
        with patch("goi_cua_doi.workspace.screen", return_value=("ok", frame)) as capture:
            text, _, failed = await ws.execute("screen", {"actions": [
                {"type":"click","x":12,"y":11}, {"type":"screenshot"}]})
            self.assertTrue(failed)
            self.assertIn("chưa thay đổi", text)
            self.assertEqual(len(capture.await_args.args[-1]), 1)

    async def test_dedup(self):
        env = AsyncMock()
        env.exec.return_value = SimpleNamespace(stdout="303 /sent", stderr="", return_code=0)
        ws = Workspace(Task.parse("Send http://inbox.local:8080/"), env)
        url = "http://inbox.local:8080/send"
        await ws.submit("A", url, '{"in_reply_to":"T-44","body":"x"}')
        with self.assertRaises(ValueError):
            await ws.submit("B", url, '{"in_reply_to":"T-44","body":"y"}')
        with self.assertRaises(ValueError):
            await ws.submit("A", "http://other.local/save", "{}")
        self.assertEqual(env.exec.await_count, 1)
        env.exec.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await ws.submit("C", url, '{"id":10}')
        with self.assertRaises(ValueError):
            await ws.submit("D", url, '{"id":10}')
        self.assertEqual(env.exec.await_count, 2)

    async def test_quota(self):
        for order in ((SWIFT, FLASH, PRO), (FLASH, SWIFT, PRO)):
            with patch.dict(os.environ, VNPTAI_MODELS=",".join("contest/"+n for n in order)):
                self.assertEqual(available_models("default")[PRO], "contest/v-pro")
        with patch("goi_cua_doi.gateway.time.time", return_value=1000):
            budget = Budget()
            picked = await asyncio.gather(*(budget.reserve([PRO, FLASH, SWIFT], 30000) for _ in range(4)))
            self.assertEqual([m for m, _ in picked], [PRO, FLASH, FLASH, SWIFT])
            self.assertEqual(budget.tokens.total(), 120000)
            private = Budget(private=True)
            self.assertEqual((await private.reserve([PRO], 60000))[0], PRO)
            self.assertEqual(private.calls, 1)

    async def test_429(self):
        client = AsyncMock()
        error = RateLimitError("busy", response=httpx.Response(429, request=httpx.Request("POST", "https://example.invalid")), body={})
        client.chat.completions.create.side_effect = [error, SimpleNamespace(usage=SimpleNamespace(total_tokens=75))]
        budget = Budget()
        now = [1000]
        async def advance(delay):
            now[0] += delay
        with patch("goi_cua_doi.gateway.time.time", side_effect=lambda: now[0]), patch("asyncio.sleep", advance):
            _, used = await complete(client, budget, {PRO: PRO, FLASH: FLASH}, [PRO, FLASH], [], [], True, "medium")
        self.assertEqual(used, FLASH)
        self.assertGreaterEqual(now[0], 1020)
        self.assertEqual(budget.tokens.total(), 75)
        first, second = client.chat.completions.create.await_args_list
        self.assertEqual(first.kwargs["reasoning_effort"], "medium")
        self.assertTrue(second.kwargs["extra_body"]["chat_template_kwargs"]["enable_thinking"])
        self.assertNotIn("reasoning_effort", second.kwargs)
        self.assertFalse(second.kwargs["parallel_tool_calls"])


if __name__ == "__main__":
    unittest.main()
