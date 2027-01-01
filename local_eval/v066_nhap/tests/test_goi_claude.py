"""Regressions for goi_claude: JSON writes, batches, scans, evidence tracking. Runs real scripts against a local server."""
import asyncio, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from goi_claude import gateway, vision, workspace as workspace_module
from goi_claude.audit import verdict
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
    def test_calculation_helpers(self):
        from datetime import datetime
        import gzip
        from goi_claude.container import tien_ich as t
        self.assertEqual([t.lam_tron(2.5), t.lam_tron(0.285 * 100), t.lam_tron(12345, 1000, "xuong"), t.lam_tron(10, 3, "len")], [3, 29, 12000, 12])
        self.assertEqual(t.thue_luy_tien(12e6, [(5e6, 5), (10e6, 10), (None, 15)]), 1050000)
        with self.assertRaises(ValueError):
            t.thue_luy_tien(12e6, [(5e6, 5), (10e6, 10)])
        self.assertEqual(t.dem_ngay_lam_viec("01/09/2026", "07/09/2026", ["02/09/2026"]), 4)
        self.assertEqual(str(t.cong_ngay_lam_viec("2026-09-01", 3, ["2026-09-02"])), "2026-09-07")
        self.assertEqual(t.khoang_trong({0, 1, 5, 6}, 0, 6), [(2, 4)])
        self.assertEqual([x["hieu_luc"] for x in t.bang("A | 1 | ✓\nB | 2 | ☒\nC | 3")], [True, False, None])
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.log").write_text('2026-04-11T18:30:04Z ERROR edge-v2 [ERR-102] x\n    Caused by: ERROR y [ERR-102]\n{"timestamp": "12/04/2026 02:00:00", "tz": "UTC", "severity": "WARN", "service": "bill"}', "utf8")
            (Path(d) / "b.log.1.gz").write_bytes(gzip.compress(b'[12/04/2026 05:05:00 +0000] INFO gw ok\nts="12-04-2026 12:05:00" tz=+07:00 level=ERROR svc=no err=ERR-1\n'))
            log = t.nhat_ky(d)
            self.assertEqual([(x["luc"].hour, x["muc"], x["dich_vu"], x["ma"]) for x in log], [(1, "ERROR", "edge-v2", "ERR-102"), (9, "WARN", "bill", ""), (12, "INFO", "gw", ""), (12, "ERROR", "no", "")] if log[3]["ma"] == "" else
                             [(1, "ERROR", "edge-v2", "ERR-102"), (9, "WARN", "bill", ""), (12, "INFO", "gw", ""), (12, "ERROR", "no", "ERR-1")])
            self.assertEqual((log[0]["luc"], len(log[0]["them"])), (datetime(2026, 4, 12, 1, 30, 4), 1))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.txt").write_text("CCCD: 001-806-311-429\nMST: 0308012890\nSĐT | 0982.709.112 | ✗\nCSKH 0987 250 935\nHC C4334392, mã M812689A, lô 9933 7044 9686", "utf8")
            found = t.du_lieu_ca_nhan(d, ["0987250935"])["x.txt"]
            self.assertEqual([(f["loai"], f["hieu_luc"]) for f in found], [("CCCD", True), ("SDT", False), ("SDT", False), ("SDT", False), ("HO_CHIEU", True)])
    def test_screen_batches_that_must_not_run(self):
        from goi_claude.agent import commits
        from goi_claude.desktop import hasty
        at = {"at": [500, 500]}
        batch = lambda *a: pixel_actions([*a, {"type": "key", "keys": ["esc"]}], (1000, 1000))
        self.assertIn("CÙNG lượt", hasty(batch({"type": "pick", "n": 2, **at}, {"type": "click", **at}), False))
        self.assertEqual(hasty(batch({"type": "click", **at}, {"type": "row", "n": 2, **at}, {"type": "pick", "n": 2, **at}), False), "")
        self.assertIn("HAI lần", hasty(pixel_actions([{"type": "open", "text": "Lưu"}, {"type": "key", "keys": ["ctrl", "s"]}], (1000, 1000)), True))
        web, window = SimpleNamespace(url="http://g"), SimpleNamespace(url="")
        self.assertTrue(commits([{"type": "open", "text": "Từ chối"}], web, False)); self.assertFalse(commits([{"type": "open", "text": "Duyệt công nợ quá hạn"}], web, True))
        self.assertTrue(commits([{"type": "click"}], window, True)); self.assertFalse(commits([{"type": "click"}], window, False))
    def test_letter_body_stays_in_one_field(self):
        body = ["Kết quả: TU_CHOI", "Mã khách hàng: KH-1", "Địa chỉ mới: Không"]
        one = pixel_actions([{"type": "set", "text": "Nội dung", "values": body}], None)[0]["values"]
        self.assertEqual(one, ["\n".join(body)])
        form = ["a@b.vn", "Re: Đề nghị: gấp", "M-601", *body]
        self.assertEqual(pixel_actions([{"type": "set", "text": "Đến", "values": form}], None)[0]["values"], [*form[:3], "\n".join(body)])
        self.assertEqual(pixel_actions([{"type": "set", "text": "NP-1", "values": ["=TC", "HET_PHEP", ""]}], None)[0]["values"], ["=TC", "HET_PHEP", ""])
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
        # Records that were not opened at the start are still one call away, and the overview says so.
        self.assertIn("Mới mở sẵn 1/130 trang chi tiết", text)
        out = self.script(web + "\nprint(record('YC-003')[0][1])\nprint(cards('m=yc', ma=['YC-004', 'YC-117'])['YC-004']['Đơn'])\nrecord('ZZ-1')")
        self.assertIn("DH-9003", out); self.assertIn("DH-9004", out); self.assertIn("KHÔNG CÓ trang chi tiết nào của mã ZZ-1", out)
    def test_scripts_cannot_write_to_the_application(self):
        from goi_claude.workspace import _GUARD
        (Path(self.tmp.name) / "sitecustomize.py").write_text(_GUARD, "utf8"); App.seen.clear()
        code = "import urllib.request as u,sys\nr=u.Request(sys.argv[1]+'/form', **{'data': b'a=1'})\ntry: u.urlopen(r)\nexcept RuntimeError as e: print('CHẶN', e)\nprint(u.urlopen(sys.argv[1]+'/erp?m=yc').status)"
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code, self.base], capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONPATH": self.tmp.name})
        self.assertEqual(out.returncode, 0, out.stderr); out = out.stdout
        self.assertIn("CHẶN", out); self.assertIn("200", out); self.assertFalse(App.seen)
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
    async def test_same_record_with_another_note_is_not_created_twice(self):
        ws = self.workspace(200, 200)
        first, second = self.request("tao", customer_id="KH-1", note="a"), self.request("tao lại", customer_id="KH-1", note="b")
        await ws.execute("submit_form", {"requests": [first]})
        text, _, failed = await ws.execute("submit_form", {"requests": [second]})
        self.assertTrue(failed); self.assertIn("bản ghi thứ hai", text); self.assertEqual(ws.env.exec.await_count, 1)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("khác", customer_id="KH-2", note="b")]})
        self.assertFalse(failed); self.assertEqual(len(ws.log), 2)
    async def test_batch_skips_what_was_saved_before(self):
        ws = self.workspace(200, 200, 200)
        await ws.execute("submit_form", {"requests": [self.request("A", in_reply_to="M-1", body="x"), self.request("B", ma="PC-1")]})
        text, _, failed = await ws.execute("submit_form", {"requests": [self.request("A2", in_reply_to="M-1", body="y"), self.request("B2", ma="PC-1"), self.request("C", ma="PC-2")]})
        self.assertFalse(failed); self.assertEqual(ws.env.exec.await_count, 3)
        self.assertIn("đã lưu 1/3", text); self.assertIn("Bỏ qua 2", text)

    async def test_letter_the_instruction_excludes_is_held_once(self):
        ws = self.workspace(200, 200, 200)
        ws.pythonpath, ws.reader = "export PYTHONPATH=/tmp\n", SimpleNamespace(sorted_letters=AsyncMock(return_value={"M-1": "chỉ hỏi giá"}))
        ws.env.exec.side_effect = [SimpleNamespace(stdout=json.dumps({"M-1": "hỏi giá màn hình", "M-2": "đặt hàng màn hình"}), stderr="", return_code=0), *ws.env.exec.side_effect]
        both = [self.request("A", in_reply_to="M-1", body="x"), self.request("B", in_reply_to="M-2", body="y")]
        text, _, failed = await ws.execute("submit_form", {"requests": both})
        self.assertFalse(failed); self.assertIn("[A] CHƯA GỬI", text); self.assertEqual(set(ws.operations), {"B"})
        await ws.execute("submit_form", {"requests": both[:1]})
        self.assertEqual(set(ws.operations), {"A", "B"}); self.assertEqual(ws.reader.sorted_letters.await_count, 1)

    def test_letters_by_class(self):
        made = '```json\n{"loai": [{"so": 1, "cau": "đặt hàng", "tra_loi": "co"}, {"so": 2, "cau": "chỉ hỏi giá", "tra_loi": "khong"}], "thu": [{"ma": "M-1", "vi_sao": "báo giá", "loai": 2}, {"ma": "M-2", "loai": "1"}, {"ma": "M-3", "loai": 0}]}\n```'
        self.assertEqual(set(vision.no_reply(made, {"M-1": "", "M-2": "", "M-3": ""})), {"M-1"})
        with self.assertRaises(ValueError):
            vision.no_reply("không có", {"M-1": ""})

    def test_one_letter_for_each_person(self):
        def letter(code, to):
            return {"operation": code, "url": "http://a.local/outbox", "fields_json": json.dumps({"to": to, "inReplyTo": code, "body": "x"})}
        space = SimpleNamespace(task=SimpleNamespace(text="ghi đúng mã thư mới nhất của khách làm thư được trả lời"), answered={}, warned=set())
        both = [letter("M-103", "a@x.vn"), letter("M-106", "b@x.vn"), letter("M-107", "a@x.vn")]
        self.assertEqual(set(Workspace.repeated(space, both)), {0, 2})
        self.assertEqual(Workspace.repeated(space, both), {})
        space.warned, space.answered = set(), {"a@x.vn": {"M-107"}}
        self.assertEqual(set(Workspace.repeated(space, [letter("M-103", "a@x.vn"), letter("M-107", "a@x.vn")])), {0})
        space.warned, space.task.text = set(), "trả lời từng thư"
        self.assertEqual(Workspace.repeated(space, both), {})

    def test_cost_is_counted_place_by_place(self):
        code = ("from tien_ich import chi_phi_noi_nhan as c\n"
                "x=dict(chiec_moi_kien=10, gia_kien=1000, giam_tu_kien=3, giam_phan_tram=10, phi_giao=500, mien_phi_tu=2700)\n"
                "print(c({'A': 21, 'B': 11}, {'N2': x, 'N1': x})[0])")
        folder = Path(workspace_module.__file__).parent
        home = next(folder.rglob("tien_ich.py")).parent
        run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONPATH": str(home), "PYTHONIOENCODING": "utf8"})
        self.assertIn("(5200, 'N1')", run.stdout, run.stderr)

    def test_order_lines_equal_the_stated_total(self):
        def line(qty, price):
            return {"operation": "x", "url": "http://a.local/orders/DH-1/items", "fields_json": json.dumps({"sku": "A", "qty": qty, "price": price})}
        letter = {"operation": "y", "url": "http://a.local/send", "fields_json": json.dumps({"to": "a@b.vn", "body": "Chào\\nTổng cộng: 3.500 đ\\nCảm ơn"})}
        def space(stated=()):
            return SimpleNamespace(sums={}, stated=set(stated), warned=set())
        self.assertEqual(Workspace.unequal(space(), [line("3", "1000"), line(1, 500), letter]), "")
        one = space()
        self.assertIn("2,500", Workspace.unequal(one, [line("2", "1000"), line(1, 500), letter]))
        self.assertEqual(Workspace.unequal(one, [line("2", "1000"), line(1, 500), letter]), "")
        self.assertEqual(Workspace.unequal(space(), [line("2", "1000")]), "")
        self.assertIn("2,000", Workspace.unequal(space({3500}), [line("2", "1000")]))
        self.assertEqual(workspace_module.order_lines({"customerId": "K", "lines": [{"quantity": 2, "unitPrice": 10}, {"quantity": 1, "unitPrice": 5}]}), 25)

    def test_number_that_fits_the_pile(self):
        near = vision.neighbours({"a": ["Quyển số: 09\nNgày 18 Số: 0451\nSố tiền: 1.970.000", "| Số: [tay: 0481]"], "b": ["Số: 0480", "Số | 0480"]})
        self.assertEqual(near["a"][:2], ("0481", "0480"))
        self.assertEqual(vision.neighbours({"a": ["Số: 0451", "Số: 0481"], "b": ["Số: 0900"]}), {})
        self.assertEqual(vision.neighbours({"a": ["Số: 0451", "Số: 0481"]}), {})
        self.assertEqual(vision.digits("Số: 0451\nSố tiền | 1.970.000 đ"), {"số": "0451", "số tiền": "1970000"})

    def test_marks_need_two_votes(self):
        def table(a, b):
            return f"| Mã | Tên | Hiệu lực |\n|---|---|---|\n| KH-205 | A | {a} |\n| KH-204 | B | {b} |\nLưu ý: dòng có dấu (✓)"
        self.assertEqual(vision.settled([table("[không đọc được]", "[không đọc được]"), table("✗", "✓"), table("X", "✓")]), table("✗", "✓"))
        self.assertEqual(vision.settled([table("✗", "✓"), table("✓", "✓"), table("[không đọc được]", "✓")]), "")
        self.assertEqual(vision.settled(["", "", ""]), "")

    def test_data_files_are_not_typed_again(self):
        text = "sku,kho,lan,duyet,so\nLOA-MS,KHO_NAM,2,DU_THAO,1\nLOA-MS,TRU_SO,2,DA_CHOT,19\nLOA-MS,TRU_SO,1,DA_CHOT,14\nGA4-DA,KHO_NAM,9,DA_CHOT,4\n"
        tables = {"/tmp/PL-1.csv": workspace_module.table_of(text)}
        self.assertEqual(len(tables["/tmp/PL-1.csv"]), 4)
        typed = "rows = [\n {'sku': 'LOA-MS', 'kho': 'TRU_SO', 'lan': 2, 'duyet': 'DU_THAO', 'so': 19},\n ('LOA-MS', 'TRU_SO', 1, 'DA_CHOT', 14),\n ('GA4-DA', 'KHO_NAM', 9, 'DA_CHOT', 4),\n]"
        self.assertEqual(set(workspace_module.retyped(typed, tables)), {"/tmp/PL-1.csv"})
        self.assertEqual(workspace_module.retyped("open('/tmp/PL-1.csv')\n" + typed, tables), {})
        self.assertEqual(set(workspace_module.retyped("# theo PL-1.csv\n" + typed, tables)), {"/tmp/PL-1.csv"})
        self.assertEqual(workspace_module.retyped("goc = {'LOA-MS': 12, 'GA4-DA': 12}\nprint(goc)", tables), {})

    def test_forms_of_a_new_record(self):
        known = ["POST http://a.local/orders/new <- customer_id; note   (form ở http://a.local/orders)", "POST http://a.local/orders/{mã}/cancel <- (không trường)   (form ở x)"]
        line = json.dumps(["http://a.local/orders/DH-40102/items", ["sku", "qty", "price"]])
        self.assertEqual(workspace_module.new_form(line, known), "POST http://a.local/orders/DH-40102/items <- sku; qty; price")
        self.assertEqual(workspace_module.new_form(json.dumps(["http://a.local/orders/new", ["customer_id", "note"]]), known), "")

    async def test_letter_needs_its_labels_and_goes_once(self):
        ws = self.workspace(303, 303)
        ws.task = Task.parse("Trên http://a.local:8080/ gửi 1 thư trả lời có dòng:\n- `Số tài liệu hợp lệ: <số nguyên>`\n- `REFUSED`: không làm gì")
        bad = {"MOI[TRA_LOI]": "M-401", "MOI[NOI_DUNG]": "So tai lieu hop le: 3"}
        text, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", **bad)]})
        self.assertTrue(failed); self.assertIn("Số tài liệu hợp lệ:", text); self.assertEqual(ws.env.exec.await_count, 0)
        good = bad | {"MOI[NOI_DUNG]": "Số tài liệu hợp lệ: 3"}
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", **good)]})
        self.assertFalse(failed)
        _, _, failed = await ws.execute("submit_form", {"requests": [self.request("A", **good, m="thu")]})
        self.assertTrue(failed); self.assertEqual(ws.env.exec.await_count, 1)

    def test_suspended_packages(self):
        text = vision.ticked("Tên gói: goi_13.tar.gz\ngoi_13.tar.gz | 2026-09-07 | 8b20... | [dấu: x, màu đỏ]\n| goi_01.tar.gz | 2026 | 36b6 | [dấu: đúng, màu đen] |\ngoi_05.tar.gz | X |\n| goi_07.tar.gz | [✗] |")
        self.assertEqual(workspace_module.circulation([text]), {"goi_13.tar.gz": True, "goi_01.tar.gz": False, "goi_05.tar.gz": True, "goi_07.tar.gz": True})

    def test_hand_drawn_ticks(self):
        self.assertEqual(vision.ticked("a | [chữ ký: V] |\nb | [chữ ký: X] |\nc | [chữ ký: Xuân]"), "a | ✓ |\nb | ✗ |\nc | [chữ ký: Xuân]")

    async def test_missing_letters_are_noticed_once(self):
        text = "Từ chối phiếu trên http://a.local:8080/ và gửi đúng 1 thư trả lời"
        ws = self.workspace(200); ws.task = Task.parse(text)
        self.assertTrue(ws.unanswered()); self.assertFalse(ws.unanswered())
        ws = self.workspace(200); ws.task = Task.parse(text)
        await ws.execute("submit_form", {"requests": [self.request("A", in_reply_to="M-1", body="x")]})
        self.assertFalse(ws.unanswered())
    async def test_calculator_cannot_reach_anything(self):
        ws = self.workspace(0); ws.env.exec.side_effect = None; ws.env.exec.return_value = SimpleNamespace(stdout="3", stderr="", return_code=0)
        for code in ("open('/app/x')", "import os", "import socket as s", "__import__('os')", "from urllib import request"):
            with self.assertRaises(ValueError):
                await ws.execute("tinh", {"code": code})
        self.assertIn("3", (await ws.execute("tinh", {"code": "from math import ceil\nprint(ceil(21/8))"}))[0])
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
    def test_forgotten_brackets_are_closed(self):
        broken = '[{"type": "set", "at": [500, 500], "values": ["a ] b"}, {"type": "wait", "seconds": 1}'
        self.assertEqual([a["type"] for a in pixel_actions(broken, (1280, 720))], ["set", "wait"])
        self.assertEqual(pixel_actions(broken, (1280, 720))[0]["values"], ["a ] b"])

    def test_keys_with_a_place_click_there_first(self):
        got = pixel_actions([{"type": "key", "at": [500, 500], "keys": ["ctrl", "a"]}, {"type": "type", "at": 5, "text": "x"}], (1000, 1000))
        self.assertEqual([a["type"] for a in got], ["click", "key", "type"])
        validate_actions(got)

    def test_lookalike_letters_and_triple_click(self):
        got = pixel_actions([{"type": "set", "text": "Đến", "values": ["h\u043es\u043e@phumy.vn", "Địa chỉ: Đống Đa"]}, {"type": "triple", "at": [1, 1]}], (1000, 1000))
        self.assertEqual(got[0]["values"], ["hoso@phumy.vn", "Địa chỉ: Đống Đa"])
        self.assertEqual([a["type"] for a in got[1:]], ["click", "key"])

    def test_auditor_must_give_values_not_advice(self):
        def one(now, right):
            return json.dumps({"kiem": [{"muc": "A", "bang_chung": "x", "dang_ghi": now, "dung": False, "gia_tri_dung": right}], "nghi_ngo": ""})
        for advice in ("Cần tính lại", "phải kiểm tra"):
            rows, doubt = verdict(one("5", advice))
            self.assertTrue(rows[0]["dung"]); self.assertIn(advice, doubt)
        self.assertTrue(verdict(one("5", "5"))[0][0]["dung"])
        with self.assertRaises(ValueError):
            verdict(one("5", ""))
        self.assertTrue(verdict(one("VUOT_HAN_MUC", "VUOT_HAN_MUC (120 > 100)"))[0][0]["dung"])
        self.assertFalse(verdict(one("10", "10.000"))[0][0]["dung"])

    def test_digits_are_elected(self):
        got = [vision.digits(t) for t in ("Ngày | 03\nSố tiền: | 1.970.000 đ", "**Ngày** | 0 9\nSố tiền | 1970000", "Ngày: | 09 (vòng kín)\nlời thừa")]
        self.assertEqual(vision.elected(got), "ngày = 09 (2/3, 1 lần đọc ra 03); số tiền = 1970000 (2/3)")
        self.assertIn("HÒA", vision.elected([{"a": "1"}, {"a": "7"}]))
        self.assertEqual(vision.elected([{"a": "1"}]), "")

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
        self.assertIn("là tên tệp", self.check({"yeu_cau": {"YC-1": one}, "ds": ["tl_1.pdf"]}))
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
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "complete", fake), patch("goi_claude.audit.complete", fake), patch.object(Workspace, "execute", execute), \
             patch.object(Workspace, "check", check), patch.object(Workspace, "outcome", AsyncMock(return_value="kq")), patch.object(Workspace, "prepare", AsyncMock(return_value=("info", []))):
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
    COMPLEX = "Theo quy chế, ghi `/app/output/a.json`"
    @staticmethod
    def judged(*rows):
        return ("ket_luan", {"kiem": [dict(zip(("muc", "bang_chung", "dang_ghi", "dung", "gia_tri_dung"), row)) for row in rows], "nghi_ngo": ""})
    async def test_auditor_agrees(self):
        status, sent, _ = await self.play([[], [], [self.DONE], [self.judged(("tổng", "1+1", "2", True))]], [], self.COMPLEX)
        self.assertEqual((status, len(sent)), ("finished", 4)); self.assertIn("SOÁT XÉT độc lập", sent[3])
    async def test_faults_go_back_until_the_auditor_agrees(self):
        wrong = self.judged(("tổng", "1+1", "3", False, "2"))
        status, sent, _ = await self.play([[], [], [self.DONE], [wrong], [self.RUN], [self.DONE], [self.judged(("tổng", "1+1", "2", True))]], [], self.COMPLEX)
        self.assertEqual((status, len(sent)), ("finished", 7)); self.assertIn("đang ghi '3', người soát cho là '2'", sent[4])
    async def test_an_answer_that_breaks_the_structure_is_returned_with_the_reason(self):
        status, sent, _ = await self.play([[], [], [self.DONE], [self.judged(("tổng", "", "3", False))], [self.judged(("tổng", "x", "2", True))]], [], self.COMPLEX)
        self.assertEqual((status, len(sent)), ("finished", 5)); self.assertIn("phải có bang_chung và gia_tri_dung", sent[4])
    async def test_independent_calls_run_in_one_turn(self):
        other = ("run_shell", {"command": "ls /tmp"})
        status, sent, ran = await self.play([[self.RUN, other], [self.DONE]], [])
        self.assertEqual((status, len(ran), len(sent)), ("finished", 2, 2))
    async def test_finish_waits_when_an_earlier_call_failed(self):
        from goi_claude import agent as module
        status, sent, ran = await self.play([[("submit_form", {"requests": [], "bad": 1}), self.DONE], [self.DONE]], [])
        self.assertEqual((status, len(sent)), ("finished", 2)); self.assertIn("Chưa chạy vì công cụ trước", sent[1])


class TestLetterValues(unittest.TestCase):
    TASK = "- `Bên được chọn: <DV-...>`\n- `Tổng giá trị: <số nguyên> đồng`\n- `Bên bị loại: <DV-... cách nhau dấu phẩy, hoặc Không>`\n- `Mã lý do: <KHONG | SAI_MST>`\n- `Hạn dùng: <YYYY-MM-DD hoặc Không áp dụng>`\n- `Ghi: <địa chỉ, hoặc Không>`"
    def test_right_forms_pass(self):
        from goi_claude.workspace import misshapen
        for text in ("Bên được chọn: DV-A\r\nTổng giá trị: 1200 đồng\r\nBên bị loại: DV-B, DV-C", "Bên bị loại: Không\nMã lý do: SAI_MST\nHạn dùng: 2026-02-01", "Hạn dùng: Không áp dụng\nGhi: 12 Lê Lợi", "Kính gửi anh"):
            self.assertEqual(misshapen(self.TASK, text), [])
    def test_extra_words_are_named(self):
        from goi_claude.workspace import misshapen
        for text in ("Bên bị loại: DV-B HET_HAN", "Bên được chọn: Không", "Tổng giá trị: 1.200 đồng", "Mã lý do: SAI", "Hạn dùng: 01/02/2026"):
            self.assertEqual(len(misshapen(self.TASK, text)), 1, text)
    def test_box_price_must_be_the_printed_one(self):
        from goi_claude.workspace import per_piece
        code = "chi_phi_noi_nhan({'A':9},{'X':dict(chiec_moi_kien=4,gia_kien=%s),'Y':dict(chiec_moi_kien=6,gia_kien=600_000)})"
        self.assertEqual(per_piece(code % "2_000_000", "X 500.000đ/chiếc; Y 600.000đ"), [(2000000, 500000)])
        self.assertEqual(per_piece(code % "500000", "X 500.000đ/kiện; Y 600.000đ"), [])


class TestWholeBatch(unittest.IsolatedAsyncioTestCase):
    BLOCK = ("## CHI TIẾT mail: đã tải 3 hồ sơ\n"
             "- M-1: Thư M-1 / Từ: a@khach.vn · Đến: ban@nha.vn · Nhận lúc: 2026-03-02 08:12 / Tiêu đề: Đơn / Đính kèm: DDH-7.pdf\n"
             "- M-2: Thư M-2 / Từ: a@khach.vn · Đến: ban@nha.vn · Nhận lúc: 2026-03-02 09:12 / Tiêu đề: Còn giao / phần còn giao DDH-7, PL-7.csv\n"
             "- M-3: Thư M-3 / Từ: b@khac.vn · Đến: ban@nha.vn · Nhận lúc: 2026-03-02 10:12 / Tiêu đề: Đặt hàng / 5 cái chuột\n"
             "- M-4: Thư M-4 / Từ: ke@nha.vn · Đến: ban@nha.vn · Nhận lúc: 2026-03-02 10:12 / Tiêu đề: Nhắc việc\n"
             "- M-5: Thư M-5 / Từ: c@cu.vn · Đến: ban@nha.vn · Nhận lúc: 2026-03-01 10:12 / Tiêu đề: Hôm qua")
    ORDER = "Số: DDH-7\n| TT | Mã hàng | Tên | Số lượng | Giá | Hiệu lực |\n| 1 | CHUOT-X | Chuột | 12 | 1.000 | ✓ |\n| 2 | CAP-3 | Cáp | 1.200 | 500 | ✗ |"
    def test_forgotten_letters_are_named_once(self):
        space = SimpleNamespace(task=SimpleNamespace(text="xử lý các thư nhận được trong ngày 02/03/2026, trả lời từng thư"), answered={}, passed=set(), mail=workspace_module.letters_of([self.BLOCK]))
        batch = [{"operation": "x", "url": "u", "fields_json": json.dumps({"to": "a@khach.vn", "in_reply_to": "M-2"})}]
        said = Workspace.left_out(space, batch)
        self.assertIn("M-3 từ b@khac.vn", said)
        for code in ("M-1 ", "M-4", "M-5"):
            self.assertNotIn(code, said)
        self.assertEqual(Workspace.left_out(space, batch), "")
    def test_only_ticked_rows_are_ordered(self):
        self.assertEqual(workspace_module.ordered(self.ORDER), {"CHUOT-X": 12})
        self.assertEqual(workspace_module.ordered(self.ORDER.replace("✗", "?")), {})
    async def test_remainder_is_computed_at_the_start(self):
        run = AsyncMock(return_value=SimpleNamespace(return_code=0, stdout="CÒN GIAO: {'CHUOT-X': 3}", stderr=""))
        space = SimpleNamespace(task=SimpleNamespace(text="trong ngày 02/03/2026", inputs=["/app/files/gia.xlsx"]), mail=workspace_module.letters_of([self.BLOCK]), env=SimpleNamespace(exec=run), pythonpath="", broken=[], ledger=False)
        info = []
        await Workspace.remainder(space, info, [("/tmp/web/tep/PL-7.csv", "sku,kho,lan,hieu_luc,duyet,so_luong_chot\n"), ("/tmp/web/tep/DDH-7.pdf", self.ORDER)])
        self.assertIn("CÒN GIAO: {'CHUOT-X': 3}", info[0]); self.assertIn("2026-03-02", run.await_args.args[0]); self.assertTrue(space.ledger)
    def test_rows_in_another_state_are_left_out(self):
        rows = "\n".join(f"DH-{n} | Khách | 01/01 | 5 đ | Đã giao" for n in range(10))
        text = "Quy chế\nMã | Khách | Giờ | Giá | Trạng thái\n" + rows + "\nDH-99 | Khách | 02/01 | 6 đ | Chờ duyệt\nHết"
        short = workspace_module.pending_only(text, 'xét các đơn đang ở trạng thái "Chờ duyệt"')
        self.assertIn("DH-99", short); self.assertNotIn("DH-3 ", short); self.assertIn("lược 10 dòng", short)
        self.assertEqual(workspace_module.pending_only(text, "xét các đơn"), text)

class TestLastChecks(unittest.TestCase):
    """What the batch of 29/12 lost: empty letters, blank keys, wrong schedules, work called done that nobody did."""
    FORMS = ["POST http://s.local:8080/erp <- m=thu; id={mã}; MOI[DEN]; MOI[TIEU_DE]; MOI[TRA_LOI]; MOI[NOI_DUNG]   (form ở http://s.local:8080/erp?m=thu&id=M-7)",
             "POST http://s.local:8080/erp <- m=ho-tro; id={mã}; TT[{mã}] [MP/DO]   (form ở http://s.local:8080/erp?m=ho-tro)",
             "POST http://s.local:8080/don-mua/nhap-kho <- ma={mã}; so_phieu_giao; kho_nhap [KHO-HP/KHO-CT]; nhap_{mã}; ghi_chu   (form ở http://s.local:8080/x)"]

    def test_fields(self):
        from goi_claude.checks import stray_fields
        letter = {"m": "thu", "id": "M-1", "MOI[DEN]": "a@b.vn", "MOI[TIEU_DE]": "Re", "MOI[TRA_LOI]": "M-1", "NOI_DUNG": "x"}
        self.assertEqual(stray_fields(self.FORMS, "http://s.local:8080/erp", letter), {"NOI_DUNG": ["MOI[NOI_DUNG]"]})
        letter["MOI[NOI_DUNG]"] = letter.pop("NOI_DUNG")
        self.assertEqual(stray_fields(self.FORMS, "http://s.local:8080/erp", letter), {})
        self.assertEqual(stray_fields(self.FORMS, "http://s.local:8080/erp", {"m": "ho-tro", "id": "YC-1", "TT[YC-1]": "DO"}), {})
        self.assertEqual(stray_fields(self.FORMS, "http://s.local:8080/don-mua/nhap-kho", {"ma": "DMH-1", "so_phieu_giao": "x", "kho_nhap": "KHO-HP", "nhap_LED-T8-22": "3"}), {})
        self.assertEqual(stray_fields(self.FORMS, "http://s.local:8080/other", {"a": 1}), {})

    def test_optional_files(self):
        from goi_claude.checks import absent, misfiled
        rule = "đồng bộ WORKERS trong portal.env và khóa workers trong app.json (nếu có app.json)."
        self.assertEqual(absent([rule], ["portal.env", "cron.jobs"]), ["app.json"])
        self.assertEqual(absent([rule], ["portal.env", "app.json"]), [])
        self.assertEqual(absent(["Sửa portal.conf rồi nộp."], ["a.txt"]), [])
        shape = '{"da_ap_dung": ["YC-...", ...], "tu_choi": [{"ma_phieu": "YC-...", "ma_ly_do": "A"}]}'
        self.assertEqual(misfiled('{"da_ap_dung": ["YC-1", "DV-101-15"], "tu_choi": []}', shape), {"da_ap_dung": ["YC-", "DV-101-15"]})
        self.assertEqual(misfiled('{"da_ap_dung": ["YC-1"], "khac": ["DV-1"]}', shape), {})

    def test_settled_records(self):
        from goi_claude.checks import settled_before, states, touched
        text = "| Số CT | Bộ phận | Số tiền | TT | Mã LD |\n|---|---|---|---|---|\n| PC-1 | KT | 1 | CD | |\n| PC-2 | KT | 2 | DD | |\n| PC-3 | KT | 2 | TC | A |"
        waiting, done = settled_before(states(text))
        self.assertEqual((waiting, done), (["PC-1"], ["PC-2", "PC-3"]))
        self.assertEqual(settled_before(states("Mã | A | B | Trạng thái\nDH-1 | x | y | ○ Chờ duyệt công nợ")), ([], []))
        press = lambda t: t == "Duyệt"
        batch = [{"type": "set", "text": "PC-1", "values": ["=DD"]}, {"type": "set", "text": "PC-2", "values": ["=TC"]}, {"type": "open", "text": "PC-3"}]
        self.assertEqual(touched(batch, done, press), ["PC-2"])
        self.assertEqual(touched(batch + [{"type": "open", "text": "Duyệt"}], done, press), ["PC-2", "PC-3"])

    def test_untimely(self):
        from goi_claude.workspace import Workspace
        space = Workspace.__new__(Workspace)
        space.task, space.warned = type("T", (), {"text": "mở từng phiếu chi để kiểm tra con dấu trên ảnh chứng từ"})(), set()
        space.waiting, space.done, space.opened = ["PC-1"], ["PC-2"], set()
        fill = lambda code: [{"type": "set", "text": code, "values": ["=DD"]}]
        self.assertIn("TỪ TRƯỚC", space.untimely(fill("PC-2")))
        self.assertEqual(space.untimely(fill("PC-2")), "")
        self.assertIn("Chưa mở PC-1", space.untimely(fill("PC-1")))
        self.assertEqual(space.untimely([{"type": "visit", "points": ["PC-1"]}]), "")
        self.assertEqual(space.untimely(fill("PC-1")), "")

    def test_decide(self):
        from goi_claude.agent import beyond, commits
        from goi_claude.checks import touched
        from goi_claude.desktop import pixel_actions, validate_actions
        made = pixel_actions([{"type": "decide", "text": " DH-1 ", "press": "Không duuyệt", "reason": "VUOT_HAN_MUC"}, {"type": "decide", "text": "DH-2", "press": "Duyệt", "reason": None}], None)
        validate_actions(made)
        self.assertEqual(made[0], {"type": "decide", "text": "DH-1", "press": "Không duyệt", "reason": "VUOT_HAN_MUC", "label": "Mã lý do"})
        self.assertEqual(made[1]["reason"], "")
        self.assertEqual(pixel_actions([{"type": "decide", "text": "PC-1", "press": "TT=TC", "reason": "X_Y", "label": "Mã LD"}], None)[0]["press"], "TT=TC")
        for wrong in ({"type": "decide", "text": "Duyệt công nợ", "press": "Duyệt"}, {"type": "decide", "text": "DH-1"}):
            with self.assertRaises(ValueError):
                validate_actions(pixel_actions([wrong], None))
        self.assertTrue(commits(made, type("D", (), {"url": "http://x"})(), True))
        self.assertTrue(beyond("screen", {"actions": made}))
        self.assertEqual(touched(made, ["DH-2"], lambda t: False), ["DH-2"])

    def test_zero_lost(self):
        from goi_claude.evidence import Vocabulary, figures, slipped
        rules = "giảm trừ bản thân 15.500.000 đồng, 6.200.000 đồng cho mỗi người; đến 5 triệu đồng 5%; trên 5 đến 10 triệu 10%; ăn trưa 40.000 đồng"
        known = figures(rules)
        self.assertLessEqual({15500000, 6200000, 5000000, 10000000, 40000}, known)
        self.assertEqual(slipped("tnt = ltc - 15500000 - 620000*npt", known), {620000: 6200000})
        self.assertEqual(slipped("tnt = ltc - 15_500_000 - 6200000*npt; bac=[(5000000, .05), (10000000, .1)]; pc = 40000*x", known), {})
        self.assertEqual(slipped("a = 500000", known), {})
        self.assertEqual(slipped("ma = 'HD-620000'", known), {})
        words = Vocabulary("")
        words.read("620000", trusted=False)
        self.assertFalse(words.amounts)

    def test_unread_values(self):
        from goi_claude.checks import unread
        shown = "a.pdf: DA=DA-1, ngay=2025-01-02, sealed=False\nb.pdf: DA=DA-1, ngay=None, sealed=False\nc.pdf: DA=DA-2, ngay=None, sealed=True\nd.pdf: DA=DA-2, ngay=2025-03-04, sealed=False\nDA-1: DANG_CHAY, ngay_chot=None"
        self.assertEqual({k: len(v) for k, v in unread(shown).items()}, {"ngay": 2})
        self.assertEqual(unread("ngay=2025-01-02\nngay=2025-01-03\nloi: None"), {})

    def test_page_of_a_form(self):
        from goi_claude.checks import rehome
        forms = ["POST http://s.local:8080/erp <- m=ban-hang; TT[{mã}] [DG/HU]; MOI[MA_KH] (mã KH)   (form ở http://s.local:8080/erp)",
                 "POST http://s.local:8080/erp <- m=ton-kho; DC[{mã}/{mã}] (±SL); MOI[SO_BB]; MOI[GHI_CHU]   (form ở http://s.local:8080/erp?m=ton-kho)",
                 "POST http://s.local:8080/erp <- m=kho; id={mã}; DC[{mã}] (±SL); MOI[GHI_CHU]   (form ở http://s.local:8080/erp?m=kho&id=PX-6249)"]
        sent = {"DC[KHO-HM/DAU-DEN]": "-13", "MOI[SO_BB]": "BB-1"}
        self.assertEqual(rehome(forms, "http://s.local:8080/erp?m=ton-kho", sent), ("http://s.local:8080/erp", {"m": "ton-kho", **sent}))
        self.assertEqual(rehome(forms, "http://s.local:8080/erp?m=kho&id=PX-7", {"DC[SP-1]": "2"}), ("http://s.local:8080/erp", {"m": "kho", "id": "PX-7", "DC[SP-1]": "2"}))
        self.assertIsNone(rehome(forms, "http://s.local:8080/erp", {"m": "ton-kho", **sent}))
        self.assertIsNone(rehome(forms, "http://s.local:8080/erp?m=khac", sent))

    def test_wrong_line_changed(self):
        import json, os, subprocess, sys, tempfile
        from goi_claude.checks import ODD
        with tempfile.TemporaryDirectory() as root:
            root = root.replace(os.sep, "/")
            for folder, port, listen in (("config", 8080, 8443), ("output/config", 8090, 8090)):
                os.makedirs(f"{root}/{folder}")
                for name, text in (("a.env", f"PORT={port}\n"), ("b.conf", f"listen 127.0.0.1:{listen};\nproxy_pass http://127.0.0.1:{port};\n"), ("c.env", "X=1\n")):
                    with open(f"{root}/{folder}/{name}", "w") as out:
                        out.write(text)
            made = subprocess.run([sys.executable, "-X", "utf8", "-c", ODD.replace("/app/", root + "/"), json.dumps([root + "/output/config"])], capture_output=True, encoding="utf8")
            lines = made.stdout.splitlines()
            self.assertEqual(sum("trả dòng này về 8443" in line for line in lines), 1, made.stdout + made.stderr)
            self.assertEqual(len([line for line in lines if line.startswith("@=")]), 2)

    def test_saved_by_key(self):
        from goi_claude.agent import commits
        desk = type("D", (), {"url": "http://x"})()
        self.assertTrue(commits([{"type": "set", "text": "PC-1"}, {"type": "key", "keys": ["ctrl", "s"]}], desk, True))
        self.assertFalse(commits([{"type": "set", "text": "PC-1"}, {"type": "key", "keys": ["enter"]}], desk, True))

    def test_vertical_list(self):
        from goi_claude.workspace import pending_only
        rows = [f"DH-{40060 + n}\nCửa hàng {n} (KH-1)\n12:00\nTrả trước\n1.000\n₫\n{'Chờ duyệt công nợ' if n == 3 else '✓ Đã giao'}" for n in range(9)]
        info = "QUY CHẾ\nĐiều 1\n\n" + "\n".join(rows) + "\n\nHết"
        kept = pending_only(info, 'xét các đơn ở trạng thái "Chờ duyệt công nợ" nhé')
        self.assertIn("DH-40063", kept)
        self.assertNotIn("DH-40064", kept)
        self.assertTrue(kept.startswith("QUY CHẾ") and kept.endswith("Hết"))
        self.assertEqual(pending_only(info, "không nói trạng thái"), info)

    def test_stand_in(self):
        from goi_claude.agent import ahead, beyond, button
        self.assertTrue(button("Duyệt") and button("Đóng yêu cầu") and button("Không duyệt") and button("Gửi"))
        self.assertFalse(button("Duyệt công nợ") or button("Hóa đơn"))
        batch = [{"type": "open", "text": "DH-1"}, {"type": "look"}, {"type": "open", "text": "Duyệt"}, {"type": "look"}]
        self.assertTrue(beyond("screen", {"actions": batch}))
        self.assertEqual(ahead({"actions": batch}), batch[:2])
        self.assertEqual(ahead({"actions": batch[1:]}), [])

    def test_settled(self):
        from goi_claude.audit import OPEN, settled
        fault = [{"gia_tri_dung": "QUA_HAN, KHÔNG được lập phiếu"}]
        self.assertEqual(settled(fault, "mấu chốt là cách đọc Điều 1", True), [])
        self.assertEqual(settled(fault, "mấu chốt là cách đọc Điều 1", False), fault)
        self.assertEqual(settled(fault, "", True), fault)
        self.assertTrue(OPEN.match("Chờ duyệt") and OPEN.match("Chưa xác định") and OPEN.match(""))
        self.assertFalse(OPEN.match("Từ chối VUOT_SO_DU") or OPEN.match("3"))

    def test_words(self):
        from goi_claude.checks import claimed, forgotten, undone, unsure
        self.assertTrue(unsure("Đóng DMH-1 (phiếu ghi giao lần cuối? - cần kiểm tra)"))
        self.assertFalse(unsure("Gửi 14 yêu cầu cập nhật giá với quyết định đã xác minh"))
        report = '{"giu": [{"ma": "SP595954"}]}'
        self.assertEqual(forgotten(report, "14 mặt hàng (trừ SP497980 ngừng kinh doanh), SP111111 của bên khác"), ["SP497980"])
        self.assertEqual(claimed('{"YC-1": {"status": "DONE"}, "YC-2": {"status": "REFUSED"}}'), ["YC-1"])
        pages, log = {"YC-1480": "Yêu cầu YC-1480 Đơn hàng: DH-52551"}, ["POST /tickets/YC-1480/close {} -> 303"]
        self.assertEqual(undone(["YC-1480"], pages, log), {"YC-1480": ["DH-52551"]})
        self.assertEqual(undone(["YC-1480"], pages, log + ["POST /orders/DH-52551/ap-ma {} -> 303"]), {})

    def test_goods(self):
        from goi_claude.checks import received, surplus
        code, _, items = received("http://s/api/v1/purchase-orders/DMH-6263/receipts", {"lines": [{"sku": "RCBO-32", "quantity": 120}]})
        self.assertEqual((code, items), ("DMH-6263", {"RCBO-32": 120}))
        self.assertIn("90", surplus({code: items}, {code: {"RCBO-32": 90}})[code])
        self.assertEqual(received("http://s/don-mua/nhap-kho", {"ma": "DMH-1234", "nhap_LED-T8-22": "3", "kho_nhap": "KHO-HP"})[2], {"LED-T8-22": 3})
        self.assertEqual(surplus({"A-1": {"X": 3}}, {"A-1": {"X": 3}}), {})

    def test_readings(self):
        from goi_claude.checks import readings
        self.assertEqual(readings(["Lý do nộp: [tay: Thu tiền hợp tác]\nSố: 0451", "Lý do nộp: Thu Biên hợp tác\nSố: 0481"]), {"Lý do nộp": ["Thu tiền hợp tác", "Thu Biên hợp tác"]})

    def test_rows(self):
        from goi_claude.checks import blind_pick
        click = lambda x, y: {"type": "click", "x": x, "y": y}
        self.assertTrue(blind_pick([click(576, 77), click(47, 412)], (576, 104)))
        self.assertFalse(blind_pick([click(576, 77), {"type": "look"}, click(47, 412)], (576, 104)))
        self.assertFalse(blind_pick([click(47, 412), click(600, 500)], (576, 104)))

    def test_outputs(self):
        from goi_claude.checks import ODD
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl")
        with tempfile.TemporaryDirectory() as folder:
            book = openpyxl.Workbook(); sheet = book.active
            for row in (("Mã", "Đơn"), ("NV1", 1), (None, 2), (None, 3), ("NV2", None), ("NV3", 5)):
                sheet.append(row)
            path = f"{folder}/ra.xlsx"; book.save(path)
            out = subprocess.run([sys.executable, "-c", ODD, json.dumps([path])], capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONIOENCODING": "utf8"})
            self.assertIn("để trống ở 2 dòng", out.stdout, out.stderr)

    def test_slow_command(self):
        from goi_claude.checks import Patient
        async def slow(*a, **k): raise RuntimeError("Command timed out after 45 seconds")
        async def broken(*a, **k): raise RuntimeError("no such container")
        result = asyncio.run(Patient(SimpleNamespace(exec=slow)).exec("x", timeout_sec=45))
        self.assertEqual((result.return_code, result.stdout), (124, ""))
        with self.assertRaises(RuntimeError):
            asyncio.run(Patient(SimpleNamespace(exec=broken)).exec("x"))


if __name__ == "__main__":
    unittest.main()
