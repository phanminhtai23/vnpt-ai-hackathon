"""Regressions for goi_claude: JSON writes, batches, scans, evidence tracking. Runs real scripts against a local server."""
import dataclasses
import asyncio, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
        elif self.path.startswith("/don/"): self.reply(404, "khong co")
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
        import contextlib, io
        for last, said in (("2026-09-05", 1), ("2026-09-05", 0), ("2026-09-04", 0)):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(t.dem_ngay_lam_viec("2026-08-24", last), 10)
            self.assertEqual(err.getvalue().count("KHÔNG được đếm"), said)
        for text in ("T03/2026", "Tháng 3/2026", "3/2026", "03-2026", "2026-03", "tháng 3 năm 2026", t.ngay("05/03/2026")):
            self.assertEqual(t.thang(text), (2026, 3))
        self.assertLess(t.thang("12/2026"), t.thang("1/2027")); self.assertIsNone(t.thang("")); self.assertRaises(ValueError, t.thang, "13/2026")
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
        forms = ["POST /don/new <- khach; ghi_chu", "POST /don/{mã}/dong <- ma; so"]
        web = _WEB.replace("@BASE@", self.base).replace("@FORMS@", repr(json.dumps(forms, ensure_ascii=False))).replace("/tmp/web", self.tmp.name + "/web")
        out = self.script(web + "\nprint(len(rows('m=yc')), rows('m=yc')[117]['Trạng thái'], record('YC-117')[0][1])")
        self.assertIn("130 Mới", out); self.assertIn("DH-9117", out)
        out = self.script(web + "\nprint(cards('m=yc')['YC-117']['Đơn'], cards('m=yc', True)['YC-117']['Đơn'], len(rows('m=yc', True)))\nrows('m=la')")
        self.assertIn("DH-9117 DH-9117 130", out); self.assertIn("KHÔNG CÓ DÒNG", out)
        # An address that only takes a form answers with that form, any other missing page stays an error.
        out = self.script(web + "\nprint(get(BASE + '/don/new'))\nprint(doc(BASE + '/don/DH-7/dong'))\ntry: get('/don/la/lung')\nexcept urllib.error.HTTPError as e: print('VAN LOI', e.code)")
        self.assertIn("<- khach; ghi_chu", out); self.assertIn("<- ma; so", out); self.assertIn("VAN LOI 404", out)
        # Records that were not opened at the start are still one call away, and the overview says so.
        self.assertIn("Mới mở sẵn 1/130 trang chi tiết", text)
        out = self.script(web + "\nprint(record('YC-003')[0][1])\nprint(cards('m=yc', ma=['YC-004', 'YC-117'])['YC-004']['Đơn'])\nrecord('ZZ-1')")
        self.assertIn("DH-9003", out); self.assertIn("DH-9004", out); self.assertIn("KHÔNG CÓ trang chi tiết nào của mã ZZ-1", out)
    def test_scripts_cannot_write_to_the_application(self):
        (Path(self.tmp.name) / "sitecustomize.py").write_bytes((Path(workspace_module.__file__).parent / "container" / "nen.py").read_bytes()); App.seen.clear()
        code = "import urllib.request as u,sys\nr=u.Request(sys.argv[1]+'/form', **{'data': b'a=1'})\ntry: u.urlopen(r)\nexcept RuntimeError as e: print('CHẶN', e)\nprint(u.urlopen(sys.argv[1]+'/erp?m=yc').status)"
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code, self.base], capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONPATH": self.tmp.name})
        self.assertEqual(out.returncode, 0, out.stderr); out = out.stdout
        self.assertIn("CHẶN", out); self.assertIn("200", out); self.assertFalse(App.seen)
    def test_slips_of_a_script_are_forgiven(self):
        home = Path(workspace_module.__file__).parent
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sitecustomize.py").write_bytes((home / "container" / "nen.py").read_bytes())
            (Path(folder) / "tien_ich.py").write_bytes((home / "container" / "tien_ich.py").read_bytes())
            for wheel in workspace_module.SPARE:
                (Path(folder) / wheel).write_bytes((home / "wheels" / wheel).read_bytes())
            def run(code):
                out = subprocess.run([sys.executable, "-X", "utf8", "-"], input=code, capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONPATH": folder}, cwd=folder)
                return out.stdout + out.stderr
            out = run("HAN = 5\ndef doc_ngay(s): return datetime.strptime(s, '%d-%m-%Y').date()\nds = [{'SKU': 'A'}]\nprint(doc_ngay('30-01-2026'), json.dumps(1))\nds[0]['Ma']")
            self.assertIn("2026-01-30 1", out); self.assertIn("ds = list 1 phần tử, đầu: [{'SKU': 'A'}]", out)
            out = run("print(doc_ngay('30-01-2026'))\nprint(ds)")
            # A function means the same again. Data may be out of date: it is offered, not used.
            self.assertIn("2026-01-30", out); self.assertIn("from truoc import ds", out); self.assertIn("NameError", out)
            self.assertIn("[{'SKU': 'A'}] 5", run("from truoc import ds, HAN\nprint(ds, HAN)"))
            self.assertIn("dùng 'con_giao'", run("from tien_ich import con_gai"))
            self.assertIn("ab", run("from bs4 import BeautifulSoup as B\nprint(B('<p>a<b>b</b></p>', 'html.parser').text)"))
            self.assertIn("ModuleNotFoundError", run("import khong_co_that")); self.assertIn("ImportError", run("from tien_ich import khong_co_that_nao"))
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


class TestOutage(unittest.IsolatedAsyncioTestCase):
    async def test_a_key_refused_for_a_while(self):
        import httpx
        from openai import BadRequestError
        def refusal(text):
            return BadRequestError(text, response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)
        good = SimpleNamespace(usage=None)
        create = AsyncMock(side_effect=[refusal("Error code: 400 - Virtual key expired")] * 7 + [good])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with patch.object(gateway, "OUTAGE", 0.01):
            result, _ = await gateway.complete(client, gateway.Budget(private=True), {"v-pro": "P"}, ["v-pro"], [{"role": "user", "content": "x"}], None, False, "off")
        self.assertIs(result, good); self.assertEqual(create.await_count, 8)
        create.side_effect = [refusal("Error code: 400 - messages: invalid image")]
        with self.assertRaises(BadRequestError):
            await gateway.complete(client, gateway.Budget(private=True), {"v-pro": "P"}, ["v-pro"], [{"role": "user", "content": "x"}], None, False, "off")


class TestTools(unittest.IsolatedAsyncioTestCase):
    async def test_a_report_with_a_code_read_wrong(self):
        ws = self.workspace(*[200] * 4)
        ws.task, ws.miscoded = dataclasses.replace(ws.task, files=("/app/output/answer.json",)), {"PC-441": "PC-4441, PC-4411", "x@a.vn": ""}
        with self.assertRaisesRegex(ValueError, "PC-4441"):
            await ws.execute("write_report", {"path": "/app/output/answer.json", "content": '{"da_duyet": ["PC-441"]}'})
        for report in ('{"da_duyet": ["PC-441"]}', '{"da_duyet": ["PC-4412"]}'):
            await ws.execute("write_report", {"path": "/app/output/answer.json", "content": report})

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
        # Sent again: a second vote on that letter alone decides, and it is not asked a third time.
        for _ in range(2):
            text, _, failed = await ws.execute("submit_form", {"requests": both[:1]})
            self.assertIn("XÉT LẠI LẦN HAI", text); self.assertFalse(failed)
        self.assertEqual(set(ws.operations), {"B"}); self.assertEqual(ws.reader.sorted_letters.await_count, 2)
    async def test_a_letter_cleared_by_the_second_vote_is_sent(self):
        ws = self.workspace(200, 200)
        ws.pythonpath, ws.reader = "export PYTHONPATH=/tmp\n", SimpleNamespace(sorted_letters=AsyncMock(side_effect=[{"M-1": "chỉ hỏi giá"}, {}]))
        ws.env.exec.side_effect = [SimpleNamespace(stdout=json.dumps({"M-1": "hỏi giá màn hình"}), stderr="", return_code=0), *ws.env.exec.side_effect]
        lot = {"requests": [self.request("A", in_reply_to="M-1", body="x")]}
        await ws.execute("submit_form", lot); self.assertFalse(ws.operations)
        await ws.execute("submit_form", lot); self.assertEqual(set(ws.operations), {"A"})

    async def test_a_letter_refused_once_is_not_asked_for_again(self):
        ws = self.workspace(200, 200, 200)
        ws.task = Task.parse("trả lời từng thư ở http://a.local:8080/, đơn có thể nằm trong thân thư")
        ws.mail = {"M-1": ("a@x.vn", "b@y.vn", "Hỏi giá 5 cái"), "M-2": ("c@x.vn", "b@y.vn", "Đặt 5 cái")}
        ws.reader, ws.pythonpath = SimpleNamespace(sorted_letters=AsyncMock(return_value={"M-1": "chỉ hỏi giá"})), "export PYTHONPATH=/tmp\n"
        ws.env.exec.side_effect = [SimpleNamespace(stdout=json.dumps({"M-1": "hỏi giá màn hình", "M-2": "đặt hàng màn hình"}), stderr="", return_code=0)]
        lot = [self.request("B", in_reply_to="M-2", to="c@x.vn", body="y"), self.request("A", in_reply_to="M-1", to="a@x.vn", body="x")]
        # The verdict is kept until the model has been told, also when the batch stops before that letter.
        self.assertEqual(list(await ws.unwanted(lot)), [1]); self.assertEqual(list(await ws.unwanted(lot)), [1])
        self.assertEqual(ws.reader.sorted_letters.await_count, 1)
        self.assertEqual(ws.left_out(lot[:1]), "")
        # Sorted before the first remark: a letter nobody wants answered is not brought up at all.
        ws = self.workspace(200); ws.mail = {"M-1": ("a@x.vn", "b@y.vn", "Hỏi giá 5 cái"), "M-2": ("c@x.vn", "b@y.vn", "Đặt 5 cái")}
        ws.task = Task.parse("trả lời từng thư ở http://a.local:8080/, đơn có thể nằm trong thân thư")
        ws.reader, ws.pythonpath = SimpleNamespace(sorted_letters=AsyncMock(return_value={"M-1": "chỉ hỏi giá"})), "export PYTHONPATH=/tmp\n"
        ws.env.exec.side_effect = [SimpleNamespace(stdout=json.dumps({"M-1": "hỏi giá màn hình", "M-2": "đặt hàng màn hình"}), stderr="", return_code=0)]
        await ws.triage(lot[:1]); self.assertEqual(ws.left_out(lot[:1]), ""); self.assertEqual(list(await ws.unwanted(lot)), [1])
    async def test_line_breaks_inside_a_letter(self):
        ws = self.workspace(200)
        text, _, failed = await ws.execute("submit_form", {"requests": [{"operation": "A", "url": "http://a.local:8080/x", "fields_json": '{"in_reply_to": "M-1", "body": "Chào\nTổng cộng: 5 đ"}'}]})
        self.assertFalse(failed, text)
    def test_the_report_comes_first_near_the_end(self):
        from goi_claude.agent import report_first
        js = ["/app/output/a.json"]
        self.assertTrue(report_first(None, js, 100, {"A": 1})); self.assertFalse(report_first(None, js, 200, {"A": 1})); self.assertFalse(report_first(None, js, 100, {}))
        self.assertFalse(report_first(None, ["/app/output/a.xlsx"], 100, {"A": 1})); self.assertTrue(report_first(object(), ["/app/output/a.txt"], 120, [1]))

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
        # A share below one can mean 50 % or half a percent. The helper asks instead of guessing.
        for given, shown in (("0.5", "chưa rõ"), ("'0.5%'", "tiền hàng 2,985"), ("'10%'", "tiền hàng 2,700")):
            run = subprocess.run([sys.executable, "-c", code.replace("giam_phan_tram=10", "giam_phan_tram=" + given)], capture_output=True, text=True, encoding="utf8", env={**os.environ, "PYTHONPATH": str(home), "PYTHONIOENCODING": "utf8"})
            self.assertIn(shown, run.stdout + run.stderr)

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
        close = {"a": ["Số: 0565", "Số: 0568", "Số: 0565", "Số: 0568", "Số: 0565"], "b": ["Số: 0569"], "c": ["Số: 0570"]}
        self.assertEqual(vision.neighbours(close)["a"][:2], ("0568", "0569"))
        self.assertEqual(vision.neighbours({**close, "a": ["Số: 0565"] * 5 + ["Số: 0568"]}), {})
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
    async def test_lost_list_is_opened_again(self):
        ws = self.workspace("Đóng yêu cầu", "ok"); ws.time_left = lambda: 300
        ws.trace([{"type": "open", "text": "Yêu cầu hỗ trợ"}, {"type": "open", "text": "YC-601"}, {"type": "open", "text": "Gửi"}, {"type": "open", "text": "Hộp thư"}, {"type": "visit", "points": ["M-601"]}])
        self.assertEqual(ws.lists, {"YC-": "Yêu cầu hỗ trợ", "M-": "Hộp thư"})
        actions = [{"type": "look"}, {"type": "open", "text": "YC-603"}, {"type": "open", "text": "Đóng yêu cầu"}]
        with patch("goi_claude.workspace.screen", AsyncMock(return_value=("Action 3 failed: abc", ["b"]))) as again:
            text, images = await ws.reopen(actions, "Action 2 failed: không thấy chữ 'YC-603' trên trang đang mở", ["x", "a"])
            self.assertEqual(again.call_args[0][2], [{"type": "open", "text": "Yêu cầu hỗ trợ"}, *actions[1:]])
            self.assertIn("Action 3 failed", text); self.assertIn("đã mở lại", text); self.assertEqual(images, ["x", "b"])
            again.reset_mock()
            text, _ = await ws.reopen(actions, "Action 3 failed: không thấy chữ 'Đóng yêu cầu'", ["a"])
            again.assert_not_called(); self.assertTrue(text.startswith("Action 3"))

    async def test_rules_are_never_clipped(self):
        rule = "THƯ MỜI THẦU\n" + "\n".join(f"| {c} | giấy {c} |" + "x" * 150 for c in ("GPKD", "BCTC", "HDTT", "CCNL"))
        text = workspace_module.fit([(f"/a/tl_{i}.pdf", "nội dung " * 200, "") for i in range(30)] + [("/t/thu_moi_thau.pdf", rule, "")], 9000)
        self.assertIn(rule, text); self.assertLess(len(text), 15000)

    async def test_a_kind_left_out_and_a_table_typed_by_hand(self):
        from goi_claude.checks import lacking, rosters, typed_pairs
        table = "| Mã loại | Tên |\n|---|---|\n| GPKD | a |\n| BCTC | b |\n| HDTT | c |\n| CKBH | d |"
        self.assertEqual(rosters([table]), [["GPKD", "BCTC", "HDTT", "CKBH"]])
        self.assertEqual(lacking('{"hop_le": ["HDTT", "CKBH"], "het_han": ["BCTC"]}', rosters([table])), ["GPKD"])
        self.assertEqual(lacking('{"hop_le": ["HDTT"]}', rosters([table])), [])  # one of them says nothing about the others
        self.assertEqual(rosters(["| Mã lý do | Khi |\n| HETHAN | a |\n| THIEU | b |\n| SAIMST | c |"]), [])
        code = "d = {" + ", ".join(f"'DH-{i}': {{'sku': 'TB-0{i}', 'ngay': date(2024, 7, {i})}}" for i in range(1, 6)) + "}"
        self.assertEqual(typed_pairs(code)["DH-3"], ["TB-03"]); self.assertEqual(typed_pairs("x = {'DH-1': 'TB-01'}"), {})
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "trang.json").write_text(json.dumps({"/erp?m=dh&id=DH-3": {"text": "Đơn DH-3 vật tư TB-05", "tables": []}, "/erp?m=dh&id=DH-4": {"text": "TB-04 và TB-01", "tables": []}}), "utf8")
            script = workspace_module.PAIRS.replace("/tmp/web/trang.json", (Path(folder) / "trang.json").as_posix())
            out = subprocess.run([sys.executable, "-X", "utf8", "-c", script, json.dumps(typed_pairs(code))], capture_output=True, text=True, encoding="utf8")
            self.assertEqual(json.loads(out.stdout), [["DH-3", "TB-03", ["TB-05"]]], out.stderr)

    async def test_the_auditor_has_to_judge_every_record(self):
        from goi_claude.audit import subjects
        self.assertEqual(subjects("[{'operation': 'kiem_ke:NT-KN50', 'url': 'u'}, {'operation': 'kiem_ke:TX-SV24', 'url': 'u'}]"), ["NT-KN50", "TX-SV24"])
        self.assertEqual(subjects("không có thao tác"), [])

    async def test_a_lookup_table_among_many_records_stays_whole(self):
        table = "BẢNG THẨM QUYỀN\n" + "\n".join(f"{n} | ✓ | ✗ | " + "ghi " * 30 for n in ("Ngô Quang Minh", "Nguyễn Đức Thắng", "Trần Quốc Bảo"))
        text = workspace_module.fit([("/a/bang_tham_quyen.png", table, "")] + [(f"/a/phieu_{i:02}.pdf", f"phiếu {i} " + "nội dung " * 90, "") for i in range(26)], 15000)
        self.assertIn(table, text); self.assertLess(len(text), 18000)
        self.assertIn("Nguyễn Đức Thắng", workspace_module.clip(table, 200).split("đã rút gọn")[1].split("]")[0])

    async def test_an_objection_that_says_missing_is_looked_up(self):
        from goi_claude.audit import told
        from goi_claude.checks import LOOKUP, denied
        self.assertEqual(denied("bang_tham_quyen.png không có dòng nào cho Nguyễn Đức Thắng."), ["Nguyễn Đức Thắng"])
        self.assertEqual(denied("Nguyễn Đức Thắng (Trưởng phòng) không có trong bảng thẩm quyền"), ["Nguyễn Đức Thắng"])
        self.assertEqual(denied("PC-2101 không có trong danh sách"), ["PC-2101"]); self.assertEqual(denied("PC-2101 không có hóa đơn"), [])
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "app__files__bang.png.txt").write_text("Họ tên | portal.env\nNguyễn Đức  Thắng | ✓", "utf8")
            out = subprocess.run([sys.executable, "-X", "utf8", "-c", LOOKUP.replace("/tmp/doc/chu", Path(folder).as_posix()), json.dumps(["Nguyễn Đức Thắng", "Lê Văn A"])], capture_output=True, text=True, encoding="utf8")
            found = json.loads(out.stdout); self.assertEqual(found["Lê Văn A"], [], out.stderr); self.assertIn("bang.png: Nguyễn Đức Thắng", found["Nguyễn Đức Thắng"][0])
        self.assertIn("harness tìm trong toàn văn", told([{"muc": "a", "bang_chung": "b", "gia_tri_dung": "c", "tim_thay": found["Nguyễn Đức Thắng"][0]}]))
        self.assertNotIn("harness tìm", told([{"muc": "a", "bang_chung": "b", "gia_tri_dung": "c"}]))

    async def test_only_the_documents_an_objection_names_count(self):
        class Env:
            async def exec(self, command, timeout_sec=0):
                return SimpleNamespace(stdout=json.dumps({"Nguyễn Đức Thắng": ["bang.png: Nguyễn Đức Thắng | ✓"], "CF-TT20": ["bien_ban.png: 7 | CF-TT20"]}), stderr="", return_code=0)
        faults = [{"bang_chung": "bang.png không có dòng nào cho Nguyễn Đức Thắng"}, {"bang_chung": "lọc KHO-HK 59 dòng, không thấy CF-TT20"}, {"bang_chung": "tổng sai"}]
        await workspace_module.Workspace.contradicted(SimpleNamespace(env=Env()), faults)
        self.assertEqual([f.get("tim_thay") for f in faults], ["bang.png: Nguyễn Đức Thắng | ✓", None, None])

    async def test_a_pair_the_stock_list_does_not_hold(self):
        from goi_claude.audit import subjects
        from goi_claude.checks import GRID, code_pairs
        asked = [{"fields_json": json.dumps({"kho": "KHO-B", "sku": s, "qty": 1})} for s in ("SP-3", "SP-7")]
        self.assertEqual(code_pairs(asked), [["KHO-B", "SP-3"], ["KHO-B", "SP-7"]])
        self.assertEqual(subjects(json.dumps([{"operation": "kiem-ke", **a} for a in asked])), ["SP-3", "SP-7"])
        items, stores = [f"SP-{i}" for i in range(12)], ("KHO-A", "KHO-B", "KHO-C")
        grouped = {"/kho": {"tables": [{"cot": ["SKU", "Tồn"], "muc": k + " · Kho", "dong": [[s, "0"] for s in items if (k, s) != ("KHO-B", "SP-7")]} for k in stores]}}
        column = {"/e?m=ton&trang=" + k: {"tables": [{"cot": ["Kho", "SKU", "Tồn"], "muc": "", "dong": [[k, s, "0"] for s in items if (k, s) != ("KHO-B", "SP-7")]}]} for k in stores}
        events = {"/phieu": {"tables": [{"cot": ["Phiếu", "Kho", "SKU"], "muc": "", "dong": [[f"PX-{i}", stores[i % 3], items[i * 5 % 12]] for i in range(30)]}]}}
        for pages, holes in ((grouped, [["KHO-B", "SP-7"]]), (column, [["KHO-B", "SP-7"]]), (events, [])):
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "trang.json").write_text(json.dumps(pages), "utf8")
                out = subprocess.run([sys.executable, "-X", "utf8", "-c", GRID.replace("/tmp/web/trang.json", (Path(folder) / "trang.json").as_posix()), json.dumps(code_pairs(asked))], capture_output=True, text=True, encoding="utf8")
                self.assertEqual([h[:2] for h in json.loads(out.stdout or "null")], holes, out.stderr)

    async def test_session_file_given_to_curl(self):
        from goi_claude.web_guard import with_cookie
        good = 'curl -s -H "Cookie: $(cat /app/.session)" "http://a/x?m=1&b=2" | head'
        for way in ("-b /app/.session", '-b "/app/.session"', "--cookie /app/.session", "--cookie=/app/.session", "-b @/app/.session"):
            self.assertEqual(with_cookie(f'curl -s {way} "http://a/x?m=1&b=2" | head'), good)
        for kept in ('curl -b "$(cat /app/.session)" http://a', "cat /app/.session", good):
            self.assertEqual(with_cookie(kept), kept)

    async def test_a_label_is_not_a_transcript(self):
        for text in ("tl_05.pdf trang 3/4", "ẢNH 2: tl_05.pdf trang 3/4", "**tl_05.pdf**"):
            self.assertTrue(vision.hollow(text, "tl_05.pdf"), text)
        for text in ("Phiếu tl_05.pdf trang 3/4", "Tổng cộng 12.000", "", "[không đọc được]", "12"):
            self.assertFalse(vision.hollow(text, "tl_05.pdf"), text)

    async def test_what_is_not_sent_yet_is_no_fault(self):
        from goi_claude.audit import not_yet
        self.assertTrue(not_yet({"dang_ghi": "Chưa thấy đơn mới trong danh sách", "gia_tri_dung": "Đơn hàng chưa được tạo hoặc form sai", "bang_chung": "Danh sách đơn hàng sau gửi không có đơn mới"}))
        self.assertFalse(not_yet({"dang_ghi": "lập phiếu NCD-R18", "gia_tri_dung": "KHÔNG lập phiếu nào, từ chối cả yêu cầu", "bang_chung": "quá hạn, không được lập phiếu"}))
        self.assertFalse(not_yet({"dang_ghi": "qty 13", "gia_tri_dung": "qty 25", "bang_chung": "cộng hai kho theo mục 4"}))
        self.assertFalse(not_yet({"dang_ghi": "không có thư trả lời M-3", "gia_tri_dung": "gửi thư cho M-3", "bang_chung": "M-3 hỏi tổng tiền"}))

    async def test_one_item_split_over_two_requests(self):
        from goi_claude.checks import split_lines
        line = lambda sku, qty, url="/o/1/items": {"url": url, "fields_json": json.dumps({"sku": sku, "qty": qty, "price": 5})}
        self.assertEqual(list(split_lines([line("LOA-MS", 13), line("LOA-MS", 12), line("GA4-DA", 1)])), [("/o/1/items", ("LOA-MS",))])
        self.assertEqual(split_lines([line("LOA-MS", 13), line("LOA-MS", 12, "/o/2/items"), line("GA4-DA", 1)]), {})
        self.assertEqual(split_lines([{"url": "/erp", "fields_json": json.dumps({"ref": "BB-1", f"DC[KHO-A/{s}]": n})} for s, n in (("SP-1", "3"), ("SP-2", "4"))]), {})
        self.assertEqual(split_lines([{"url": "/mail", "fields_json": json.dumps({"to": "a@b.vn", "ref": "M-1", "body": x})} for x in ("a", "b")]), {})

    async def test_an_omission_does_not_stop_a_batch_near_the_end(self):
        ws = Workspace(Task.parse("Ghi http://a.local:8080/ /app/output/a.json"), SimpleNamespace())
        async def nothing(*_): return ""
        async def firm(requests): return list(firm.said)
        firm.said = []
        ws.repeated, ws.unequal, ws.left_out, ws.incomplete, ws.guarded = lambda r: {}, lambda r: "", lambda r: "bỏ sót thư M-3", nothing, firm
        clock = asyncio.get_running_loop().time()
        ws.deadline = clock + 300; self.assertEqual(await ws.holding([]), (["bỏ sót thư M-3"], []))
        ws.deadline = clock + 40; self.assertEqual(await ws.holding([]), ([], ["bỏ sót thư M-3"]))
        firm.said = ["Form KHÔNG có trường: X"]; self.assertEqual(await ws.holding([]), (["Form KHÔNG có trường: X"], ["bỏ sót thư M-3"]))
        self.assertEqual(await ws.objections({"requests": "hỏng"}), "")
        self.assertIn("CHƯA GỬI", await ws.objections({"requests": [{"operation": "a", "url": "http://a.local:8080/x", "fields": {"b": 1}}]}))

    async def test_a_request_inside_the_letter_itself(self):
        task = "đơn đặt hàng có thể nằm trong thân thư hoặc trong tệp đính kèm"
        mail = {"M-1": ("a@x.vn", "b@y.vn", "Đặt hàng / Đính kèm: a.pdf"), "M-2": ("c@x.vn", "b@y.vn", "Mua 12 bộ, 3 hộp")}
        reply = lambda code, to: {"url": "/mail", "fields_json": json.dumps({"to": to, "in_reply_to": code, "body": "x"})}
        order = lambda k: {"url": "/new", "fields_json": json.dumps({"customer_id": k})}
        lot = [order("KH-1"), reply("M-1", "a@x.vn"), reply("M-2", "c@x.vn")]
        self.assertEqual(list(workspace_module.reply_only(task, mail, lot)), ["M-2"])
        self.assertEqual(workspace_module.reply_only(task, mail, [order("KH-2"), *lot]), {})
        self.assertEqual(workspace_module.reply_only(task, mail, lot[1:]), {}); self.assertEqual(workspace_module.reply_only("xử lý thư", mail, lot), {})

    async def test_heading_above_a_table_is_kept(self):
        sys.path.insert(0, str(Path(workspace_module.__file__).parent / "container"))
        from trang import Page
        row = "<table><tr><th>SKU</th><th>Tồn</th></tr><tr><td>A</td><td>%d</td></tr></table>"
        page = Page("<h1>Kho</h1><h2>KHO-AD · An Dương</h2>" + row % 5 + "<h2>KHO-HK · Hòa Khánh</h2>" + row % 5 + row % 7)
        self.assertEqual([t["muc"] for t in page.tables], ["KHO-AD · An Dương", "KHO-HK · Hòa Khánh", ""])

    async def test_mistyped_address(self):
        ws = self.workspace("Trả lời thư", "ok")
        ws.vocabulary.read("M-603 | hos o@phumy.vn | Bổ sung\nM-602 | ketoan@saoviet.vn | Đề nghị", trusted=True)
        self.assertIn("ketoan@saoviet.vn", ws.misaddressed('{"values": ["ketoon@saoviet.vn"]}'))
        self.assertEqual(ws.misaddressed('{"values": ["ketoon@saoviet.vn"]}'), "")
        self.assertEqual(ws.misaddressed("hoso@phumy.vn, ketoan@saoviet.vn, giamdoc@congtykhac.vn"), "")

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
            sent.append(json.dumps(messages, ensure_ascii=False)); turn = script.pop(0); self.offered = [t["function"]["name"] for t in tools or []]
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
    async def test_the_last_minutes_leave_a_tool_to_write_the_report_with(self):
        from unittest.mock import patch
        from goi_claude import agent as module
        with patch.object(module, "report_first", return_value=True), patch.object(Workspace, "drafted", AsyncMock(return_value=False)):
            await self.play([[("write_report", {"path": "/app/output/a.json", "content": "{}"})], [self.DONE], [self.DONE], [self.DONE]], [], "Lập phiếu trên http://a.local:8080/, ghi `/app/output/a.json`")
        self.assertEqual(self.offered, ["write_report"])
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
        space.forgotten = lambda requests: Workspace.forgotten(space, requests)
        said = Workspace.left_out(space, batch)
        self.assertIn("M-3 từ b@khac.vn", said)
        for code in ("M-1 ", "M-4", "M-5"):
            self.assertNotIn(code, said)
        self.assertEqual(Workspace.left_out(space, batch), "")
    def test_only_ticked_rows_are_ordered(self):
        self.assertEqual(workspace_module.ordered(self.ORDER), {"CHUOT-X": 12})
        self.assertEqual(workspace_module.ordered(self.ORDER.replace("✗", "?")), {})
        self.assertEqual(workspace_module.ordered(self.ORDER.replace("✗", "☒").replace("✓", "☑")), {"CHUOT-X": 12})
    async def test_remainder_is_computed_at_the_start(self):
        run = AsyncMock(return_value=SimpleNamespace(return_code=0, stdout="CÒN GIAO: {'CHUOT-X': 3}", stderr=""))
        space = SimpleNamespace(task=SimpleNamespace(text="trong ngày 02/03/2026", inputs=["/app/files"]), names=["/app/files/quy_che.pdf", "/app/files/gia.xlsx"], mail=workspace_module.letters_of([self.BLOCK]), env=SimpleNamespace(exec=run), pythonpath="", broken=[], ledger=False)
        info = []
        await Workspace.remainder(space, info, [("/tmp/web/tep/PL-7.csv", "sku,kho,lan,hieu_luc,duyet,so_luong_chot\n"), ("/tmp/web/tep/DDH-7.pdf", self.ORDER)])
        self.assertIn("CÒN GIAO: {'CHUOT-X': 3}", info[0]); self.assertIn("2026-03-02", run.await_args.args[0]); self.assertTrue(space.ledger)
        self.assertIn("KHÔNG đặt (CAP-3)", info[0])
    def test_letters_in_an_api_list(self):
        block = ("### DANH SÁCH /api/v1/mails: 2 dòng\nid | from | to | subject | body | receivedAt | attachment\n"
                 "M-7 | a@khach.vn | ban@nha.vn | Đặt hàng | Chào anh,\n\n5 cái chuột | 2026-03-02 10:28 | PL-7.csv\nM-6 | b@khac.vn | ban@nha.vn | Hỏi | giá | 2026-03-02 09:00 | \n### DANH SÁCH /api/v1/orders: 1 dòng\nid | x\nDH-1 | y")
        mail = workspace_module.letters_of([block])
        self.assertEqual(list(mail), ["M-7", "M-6"]); self.assertEqual(mail["M-7"][0], "a@khach.vn"); self.assertIn("5 cái chuột | 2026-03-02 10:28 | PL-7.csv", mail["M-7"][2])
    def test_the_newest_letter_of_a_person(self):
        mail = workspace_module.letters_of([self.BLOCK]); task = "ngày 02/03/2026, trả lời theo mã thư mới nhất của khách"
        self.assertEqual(workspace_module.outdated(task, mail, "M-1"), "M-2"); self.assertEqual(workspace_module.outdated(task, mail, "M-2"), "")
        self.assertEqual(workspace_module.outdated(task, mail, "M-1", {"M-2"}), ""); self.assertEqual(workspace_module.outdated("trả lời thư", mail, "M-1"), "")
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

    def test_the_page_of_a_record_is_no_list(self):
        import re
        source = Path(workspace_module.__file__).with_name("desktop.py").read_text("utf8")
        done, box = [], {"low": 214, "top": 190}
        space = {"SEEN": [box], "re": re, "locate": lambda *a: (301, 202), "settled": lambda *a: b"page", "shot": lambda: b"page", "rest": lambda s: None, "step": done.append, "HURRY": [False],
                 "tabs": lambda image: ([bytes([9]) * 24] * 1130, 4)}
        exec(source[source.index("def titled():"):source.index("def leave_tab(")], space)
        self.assertEqual(space["record"]("DH-46408"), (b"page", b"page", None)); self.assertFalse(done)  # open already: nothing is clicked, no tab is closed
        box["low"] = 206
        self.assertEqual(space["record"]("DH-46408")[2], (301, 202)); self.assertIn({"type": "key", "keys": ["ctrl", "w"]}, done)

    def test_lines_of_one_letter(self):
        from goi_claude.desktop import pixel_actions
        typed = lambda text, *values: pixel_actions([{"type": "set", "text": text, "values": list(values)}], None)[0]["values"]
        self.assertEqual(typed("Nội dung", "Kính gửi A,", "Tôi đã xét.", "Mã: X", "Trân trọng."), ["Kính gửi A,\nTôi đã xét.\nMã: X\nTrân trọng."])
        self.assertEqual(typed("Đến", "a@b.vn", "Re: x", "M-1", "Kính gửi A,", "", "Kết quả: Y", ""), ["a@b.vn", "Re: x", "M-1", "Kính gửi A,\n\nKết quả: Y"])
        self.assertEqual(typed("Nội dung", "Đã xét", "M-501"), ["Đã xét", "M-501"]); self.assertEqual(typed("Nội dung", "Xong"), ["Xong"]); self.assertEqual(typed("Nội dung", ""), [""])
        self.assertEqual(typed("Tên", "Lan", "", "=TC"), ["Lan", "", "=TC"])

    def test_words_read_with_a_sign_too_many(self):
        import re, time
        source = Path(workspace_module.__file__).with_name("desktop.py").read_text("utf8")
        page = "PC-4441 PC-4411 PC-4412 hoso@phumy.vn DH-41912 DH-44190 DH-41246 YC-7305"
        space = {"SEEN": [], "HURRY": [False], "STARTED": time.time(), "time": SimpleNamespace(sleep=lambda s: None, time=time.time), "re": re}
        def locate(text, label):
            space["SEEN"][:] = [{"tight": bool(re.match(r"\w", page[m.end():m.end() + 1])), "inner": bool(re.search(r"\w$", page[:m.start()]))} for m in re.finditer(re.escape(text), page)]
            if not space["SEEN"]:
                raise ValueError("không thấy")
            return 1, 1
        space["locate"] = locate
        exec(source[source.index("LONG = ["):source.index("def record(text)")], space)
        self.assertEqual(sorted(space["misread"]("PC-441")), ["PC-4411", "PC-4441"])
        for read in ("hosol@phumy.vn", "hosoo@phumy.vn", "hos0@phumy.vn", "hso@phumy.vn"):
            self.assertEqual(space["misread"](read), ["hoso@phumy.vn"] if read != "hso@phumy.vn" else [])
        for read, right in (("DH-4192", "DH-41912"), ("DH-4126", "DH-41246"), ("DH-4190", "DH-44190"), ("YC-7205", "YC-7305"), ("YC-73055", "YC-7305")):
            self.assertEqual(space["misread"](read), [right])
        self.assertEqual(space["misread"]("KH-1234"), []); self.assertFalse(space["HURRY"][0])

    def test_another_word_on_the_button(self):
        source = Path(workspace_module.__file__).with_name("desktop.py").read_text("utf8")
        shown = set()
        space = {"BUTTONS": [False], "SEEN": [{"button": True}], "sys": sys, "sees": lambda text: text in shown}
        exec(source[source.index("SAME_BUTTON = "):source.index("def decide(code")], space)
        for page, asked, pressed in (({"Không duyệt", "Duyệt"}, "Từ chối", "Không duyệt"), ({"Từ chối", "Không duyệt"}, "Từ chối", "Từ chối"), ({"Chấp thuận"}, "Duyệt", "Chấp thuận"),
                                     ({"Không duyệt"}, "Duyệt", "Duyệt"), ({"Duyệt"}, "Từ chối", "Từ chối"), ({"Lưu"}, "Gửi", "Gửi")):
            shown.clear(); shown.update(page)
            self.assertEqual(space["worded"](asked), pressed)
        shown.clear(); shown.add("Không duyệt"); space["SEEN"][0]["button"] = False
        self.assertEqual(space["worded"]("Từ chối"), "Từ chối"); self.assertFalse(space["BUTTONS"][0])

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
        mail = ["POST http://s.local:8080/erp <- m=thu; MOI[DEN]; MOI[TIEU_DE]; MOI[TRA_LOI]; MOI[NOI_DUNG]   (form ở http://s.local:8080/erp?m=thu)",
                "POST http://s.local:8080/erp <- m=thu; id={mã}; MOI[DEN]; MOI[TIEU_DE]; MOI[TRA_LOI]; MOI[NOI_DUNG]   (form ở http://s.local:8080/erp?m=thu&id=M-725)"]
        letter = {"MOI[DEN]": "a@b.vn", "MOI[TIEU_DE]": "Re: x", "MOI[TRA_LOI]": "M-701", "MOI[NOI_DUNG]": "x"}
        self.assertEqual(rehome(mail, "http://s.local:8080/erp?m=thu&id=M-701", letter), ("http://s.local:8080/erp", {"m": "thu", "id": "M-701", **letter}))

    def test_words_of_a_written_line(self):
        lines = ["Hoàn lai tiền chi phí tháng 1", "Hoàn lại điện chi phí tháng 1", "Hoàn lại chi phí tháng 1"]
        self.assertEqual(sorted(vision.combined(lines)), ["Hoàn lại tiền chi phí tháng 1", "Hoàn lại điện chi phí tháng 1"])
        self.assertEqual(vision.combined(["Hoàn lại điện chi", "Hoàn lại tiền chi", "Hoàn lại tiền chi phí nhà"]), ["Hoàn lại điện chi", "Hoàn lại tiền chi", "Hoàn lại tiền chi phí nhà"])
        self.assertEqual(vision.combined(["Lê Thị Ngọc Anh", "Lê Thị Nga Anh"]), ["Lê Thị Ngọc Anh", "Lê Thị Nga Anh"])
        self.assertTrue(vision.by_hand("Số tiền: 1 đ (Viết bằng chữ): một đồng", True))
        self.assertFalse(vision.by_hand("Số tiền: 1 đ (Viết bằng chữ): một đồng"))
        self.assertTrue(vision.by_hand("Lý do: [tay: ăn trưa]"))
        lines = ["Hoàn ứng mua văn phong phẩm", "Hoãn ứng mua văn phòng phẩm"]
        self.assertEqual(vision.picked("Lý do nộp: Hoàn ứng mua văn phòng phẩm", lines), "Hoàn ứng mua văn phòng phẩm")
        self.assertEqual(vision.picked("Hoãn ứng mua văn phòng phẩm", lines), lines[1])
        self.assertEqual(vision.picked("Hoàn tiền mua văn phòng phẩm", lines), "")

    def test_code_of_a_list_is_no_button(self):
        with self.assertRaisesRegex(ValueError, "TT=TC"):
            validate_actions([{"type": "decide", "text": "PC-1", "press": "TC", "reason": "X", "label": "Mã LD"}])
        validate_actions([{"type": "decide", "text": "PC-1", "press": "TT=TC", "reason": "X", "label": "Mã LD"}])

    def test_journal(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "a.log").write_text("2026-04-11T18:30:04Z ERROR edge-v2 [ERR-102] Queue\n2026-04-12T03:25:00Z INFO auth ok\n", "utf8")
            code = workspace_module._JOURNAL.replace("'/tmp'", repr(str(Path(workspace_module.__file__).parent / "container")))
            made = subprocess.run([sys.executable, "-X", "utf8", "-c", code, root], capture_output=True, encoding="utf8")
            self.assertIn("2026-04-12 01:30:04 | edge-v2 | ERR-102", made.stdout)
            self.assertIn("2026-04-12 auth [10]", made.stdout)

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
        from goi_claude.checks import blind_pick, month_first, wrong_button
        from goi_claude.desktop import pixel_actions
        code = "m = re.search(r'(\\d{1,2})\\s*/\\s*(\\d{4})', t)\n    if not m: raise ValueError\n    return (int(m.group(1)), int(m.group(2)))\nif a < b: pass"
        self.assertTrue(month_first(code, "")); self.assertFalse(month_first(code.replace("(int(m.group(1)), int(m.group(2)))", "(int(m.group(2)), int(m.group(1)))"), ""))
        self.assertTrue(month_first("x > y", "MERGE CN07 (7, 2027)")); self.assertFalse(month_first("print(x)", "(7, 2027)")); self.assertFalse(month_first("x > y", "(2027, 7)"))
        press, reason, row = {"type": "click", "x": 1075, "y": 74}, {"type": "pick", "x": 1075, "y": 131, "n": 2}, {"type": "row", "x": 256, "y": 90, "n": 3}
        used = []
        self.assertFalse(wrong_button([row], used, "")); self.assertFalse(wrong_button([press, row, reason], used, "duyệt dòng 2"))
        self.assertIn("Chưa bấm gì", wrong_button([press], used, "Dòng 2 đã duyệt. Đang mở hộp mã")); self.assertFalse(wrong_button([press], used, "như trên"))
        used = []
        wrong_button([press, row, reason], used, ""); self.assertFalse(wrong_button([{**press, "y": 158}, row, reason], used, "")); self.assertFalse(wrong_button([{**press, "y": 158}], used, ""))
        self.assertFalse(wrong_button([row], used, "")); self.assertFalse(wrong_button([press], used, ""))
        self.assertEqual([a["type"] for a in pixel_actions('[{"look"}, {"type": "row", "at": [200, 125], "n": 2}, {"look"}]', None)], ["look", "row"])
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
