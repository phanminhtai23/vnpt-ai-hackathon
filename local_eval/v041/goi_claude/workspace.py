"""Operations executed in the isolated task environment."""

import base64
import copy
import json
import re
import shlex
import struct
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from harbor.environments.base import BaseEnvironment

from .desktop import ACTION_SCHEMA, png_url, screen, validate_actions
from .evidence import Vocabulary
from .memory import Memory, sanitized
from .task import Task
from .web_guard import shell_writes

WHEELS = ("et_xmlfile-2.0.0-py3-none-any.whl", "openpyxl-3.1.5-py2.py3-none-any.whl")
STRING = {"type": "string"}


def tool(name, description, **fields):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {
            **fields, "note": {"type": "string", "description": "Ghi nhớ ngắn các dữ kiện đã xác minh, mã và tiến độ mới."}},
            "required": [*fields, "note"], "additionalProperties": False},
    }}


def tools_for(task):
    tools = [tool("finish", "Chỉ kết thúc sau khi đã đọc lại kết quả. Nêu bằng chứng.", evidence=STRING)]
    recall = tool("recall", "Tra bộ nhớ không gọi mạng. source=index để liệt kê, notes để xem ghi chú, "
                  "S1, S2... để xem nguồn, all kèm query để tìm trên mọi nguồn. offset tính theo ký tự.",
                  source=STRING)
    recall["function"]["parameters"]["properties"].update(
        offset={"type": "integer", "minimum": 0}, query=STRING)
    tools.append(recall)
    if task.desktop:
        schema = copy.deepcopy(ACTION_SCHEMA)
        browser_help = ""
        if task.desktop.url:
            browser_help = "find(text) tìm mã bằng Ctrl+F trên trang đang mở. Xem ảnh khớp rồi Escape để đóng thanh tìm kiếm. "
        else:
            schema["items"]["properties"]["type"]["enum"].remove("find")
        tools.append(tool("screen", browser_help + "Ảnh tự trả về sau mỗi lượt. [] để xem. Tọa độ là số nguyên pixel. "
                          "Ưu tiên fill(x,y,text) để click và thay toàn bộ ô một dòng. key dùng keys=['ctrl','a'], "
                          "type dùng text, scroll cần x,y và dy từ -20 đến 20, dương xuống, âm lên.", actions=schema))
        if task.files:
            tools.append(tool("write_report", "Ghi tệp kết quả theo đề. content là CHUỖI toàn bộ nội dung tệp.",
                              path={"type": "string", "enum": list(task.files)}, content=STRING))
    else:
        tools.extend([
            tool("run_shell", "Chạy shell hoặc python3 heredoc trong container, tối đa 45 giây. Chỉ GET để đọc web.", command=STRING),
            tool("view_image", "Xem một ảnh PNG/JPEG/WebP hoặc một trang PDF scan (thêm #số trang, vd /app/files/a.pdf#2). "
                 "Nhiều tệp ngắn thì ghép tối đa 4 đường dẫn, ngăn bằng dấu |. "
                 "Ảnh chỉ còn trong lượt kế tiếp, nên note của lượt kế phải chép lại đủ dữ kiện.", path=STRING),
        ])
        if task.origins:
            tools.append(tool("read_pages", "GET cùng lúc nhiều trang/chi tiết và PDF có cookie. Truyền danh sách URL tuyệt đối, giữ liên kết và form, tối đa 10.",
                              urls={"type": "array", "items": STRING, "minItems": 1, "maxItems": 10}))
        if task.origins and not task.readonly:
            tools.append(tool("submit_form", "Gửi 1-12 POST lần lượt, tự kèm cookie, dừng ở lỗi đầu tiên. url tuyệt đối theo form HTML "
                              "hoặc API JSON (/api/ tự gửi JSON). fields_json là chuỗi JSON object tên trường -> giá trị. "
                              "operation là mã nghiệp vụ duy nhất vd 'duyet:YC01'. Gửi thử một thao tác đúng trước, đối chiếu bằng GET, "
                              "rồi gộp các thao tác còn lại.",
                              requests={"type": "array", "minItems": 1, "maxItems": 12, "items": {
                                  "type": "object", "additionalProperties": False,
                                  "properties": {"operation": STRING, "url": STRING, "fields_json": STRING},
                                  "required": ["operation", "url", "fields_json"]}}))
    return tools


def clip(text, limit=6500):
    if len(text) <= limit:
        return text
    return text[:limit // 2] + "\n[…đã rút gọn, hãy lọc phần cần đọc…]\n" + text[-limit // 2:]


_CHECK = r"""
import csv, json, math, re, sys, zipfile, xml.etree.ElementTree as ET
from pathlib import Path

def unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError('trùng khóa JSON')
    return dict(pairs)

def number(x):
    if not math.isfinite(float(x)):
        raise ValueError('số không hữu hạn')
    return float(x)

def compare(x, shape, at, out):
    # Soft differences from the example in the instruction, with the exact place to fix.
    if len(out) > 7 or not shape or 'any' in shape:
        return
    kind = 'null' if x is None else 'bool' if isinstance(x, bool) else 'num' if isinstance(x, (int, float)) else 'str' if isinstance(x, str) else 'list' if isinstance(x, list) else 'object'
    want = 'object' if 'obj' in shape else 'list' if 'arr' in shape else shape['kinds']
    if kind != want and kind not in want:
        out.append(f'{at or "gốc"} đang là {kind}, mẫu cần {want}')
    elif 'obj' in shape:
        for key in shape['obj']:
            if key not in x:
                out.append(f'{at or "gốc"} thiếu khóa {key}')
        for key, item in x.items():
            place = f'{at}.{key}' if at else key
            if key in shape['obj']:
                compare(item, shape['obj'][key], place, out)
            elif not shape['map']:
                out.append(f'{place} là khóa không có trong mẫu')
            elif not key.startswith(shape['map'][0]):
                out.append(f'{place} phải bắt đầu bằng {shape["map"][0]}')
            else:
                compare(item, shape['map'][1], place, out)
    elif 'arr' in shape:
        for i, item in enumerate(x):
            compare(item, shape['arr'], f'{at}[{i}]', out)
    elif kind == 'str':
        if shape['enum'] and x not in shape['enum']:
            out.append(f'{at} = {x!r}, mẫu chỉ cho {shape["enum"]}')
        elif shape['like'] and not re.fullmatch(shape['like'], x):
            out.append(f'{at} = {x!r} sai định dạng ngày giờ của mẫu')

files, folders, schemas, templates = json.loads(sys.argv[1])
for folder in folders:
    if not Path(folder).is_dir():
        print(folder, 'thiếu thư mục')
for name in files:
    p = Path(name)
    try:
        if not p.is_file() or not p.stat().st_size:
            raise ValueError('thiếu hoặc rỗng')
        ext = p.suffix.lower()
        if ext == '.json':
            data = json.loads(p.read_text('utf-8-sig'), object_pairs_hook=unique, parse_constant=number, parse_float=number)
            for key, kind in schemas.get(name, {}).items():
                if not isinstance(data, dict) or key not in data:
                    raise ValueError('thiếu khóa ' + key)
                if kind != 'any' and type(data[key]).__name__ != kind:
                    raise ValueError(key + ' cần có kiểu ' + kind)
            found = []
            compare(data, templates.get(name), '', found)
            for line in found:
                print('~', name, line)
        elif ext in ('.csv', '.tsv'):
            with p.open(encoding='utf-8-sig', newline='') as f:
                rows = csv.reader(f, delimiter=',' if ext == '.csv' else '\t', strict=True)
                widths = {len(row) for row in rows if row}
                if len(widths) != 1:
                    raise ValueError('CSV trống hoặc lệch cột')
        elif ext in ('.xlsx', '.zip', '.docx'):
            with zipfile.ZipFile(p) as z:
                if z.testzip():
                    raise ValueError('lỗi ZIP')
                if ext == '.xlsx':
                    ET.fromstring(z.read('xl/workbook.xml'))
                    if not any(n.startswith('xl/worksheets/sheet') for n in z.namelist()):
                        raise ValueError('thiếu worksheet')
    except Exception as exc:
        print(name, str(exc)[:300])
"""

_READ = r"""
import html, json, re, subprocess, sys, tempfile, urllib.request
from pathlib import Path
class Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
opener = urllib.request.build_opener(Stop())
cookie = Path('/app/.session').read_text().strip()
directory = Path(tempfile.mkdtemp(prefix='pages-', dir='/tmp'))
for i, url in enumerate(json.loads(sys.argv[1])):
    try:
        with opener.open(urllib.request.Request(url,headers={'Cookie':cookie}), timeout=6) as response:
            data = response.read(5000001)
            if len(data) > 5000000:
                raise ValueError('Tệp quá 5 MB, tải bằng curl có cookie.')
            if data.startswith(b'%PDF'):
                text = subprocess.check_output(['pdftotext','-layout','-','-'],input=data,timeout=8).decode()
                if not text.strip():
                    scan = directory / f'{i+1}.pdf'
                    scan.write_bytes(data)
                    text = f'PDF scan không có chữ, đã tải về. Dùng view_image với {scan}#1'
            elif response.headers.get_content_type() == 'text/html':
                text = data.decode('utf8','replace')
                text = re.sub(r'(?is)<(style|script)\b.*?</\1>', '', text)
                text = re.sub(r'(?i)</(?:tr|p|li|pre|h[1-6])>|<br\s*/?>','\n',text)
                text = re.sub(r'(?i)<(?!/?(?:input|form|textarea|button|a|select|option|img)\b)[^>]+>', ' ',text)
                text = html.unescape(re.sub(r'[ \t]+',' ',text))
            elif response.headers.get_content_type() in ('text/plain','application/json','text/csv'):
                text = data.decode('utf8','replace')
            elif response.headers.get_content_maintype() == 'image':
                picture = directory / f'{i+1}{Path(url.split("?")[0]).suffix or ".png"}'
                picture.write_bytes(data)
                text = f'Ảnh đã tải về. Dùng view_image với {picture}'
            elif response.headers.get_content_type() in ('application/xml','text/xml'):
                text = data.decode('utf8','replace')
            else:
                raise ValueError(response.headers.get_content_type() + ' — tải tệp bằng curl có cookie.')
        path = directory / f'{i+1}.txt'
        text = re.sub(r"(?i)(session=|bearer\s+)[^;\s'\x22]+",r"\1[ẩn]",text)
        path.write_text(text, encoding='utf8')
        print(json.dumps(dict(url=url, path=str(path), text=text[:100000], size=len(text)), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps(dict(url=url, error=str(exc)[:200])))
"""

_INVENTORY = r"""
import json, subprocess, sys
from pathlib import Path
visual = []
for root in json.loads(sys.argv[1]):
    base = Path(root)
    files = sorted(p for p in base.rglob('*') if p.is_file()) if base.is_dir() else [base] if base.is_file() else []
    if files:
        print(f'{root}: {len(files)} tệp')
    for i, p in enumerate(files):
        if i < 60:
            print(' ', p, p.stat().st_size)
        if i < 250 and p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
            visual.append(str(p))
        elif i < 250 and p.suffix.lower() == '.pdf':
            try:
                if not subprocess.run(['pdftotext', str(p), '-'], capture_output=True, timeout=8).stdout.strip():
                    visual.append(str(p))
                    pages = subprocess.run(['pdfinfo', str(p)], capture_output=True, text=True, timeout=8).stdout
                    print('   PDF scan:', p.name, *[l for l in pages.splitlines() if l.startswith('Pages')])
            except Exception:
                pass
print('@@' + json.dumps(visual, ensure_ascii=False))
"""

# Read-only helper module for the agent's own scripts: cookie, paging, PDF text.
_WEB = r"""
import json, subprocess, urllib.parse, urllib.request
from pathlib import Path
BASE = '@BASE@'
def raw(url):
    req = urllib.request.Request(urllib.parse.urljoin(BASE, url), headers={'Cookie': Path('/app/.session').read_text().strip()})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read()
def get(url):
    data = raw(url)
    if data[:4] == b'%PDF':
        return subprocess.run(['pdftotext', '-layout', '-', '-'], input=data, capture_output=True).stdout.decode()
    text = data.decode('utf8', 'replace')
    try:
        return json.loads(text)
    except ValueError:
        return text
def items(url):
    out, offset = [], 0
    while True:
        page = get(url + ('&' if '?' in url else '?') + f'offset={offset}')
        out += page['items']
        following = page.get('nextOffset')
        if not page['items'] or following is None or following <= offset:
            assert len(out) >= page.get('total', 0), 'thiếu dòng so với total'
            return out
        offset = following
def save(url, path):
    Path(path).write_bytes(raw(url)); return path
"""

_SPA = r"""
import re, sys, urllib.parse, urllib.request
from pathlib import Path
cookie = Path('/app/.session').read_text().strip()
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'Cookie': cookie}), timeout=6).read(3000000).decode('utf8', 'replace')
page = sys.argv[1]
code = ''
for src in re.findall(r'<script[^>]+src=[\x22\x27]?([^\x22\x27 >]+)', get(page)):
    url = urllib.parse.urljoin(page, src)
    if urllib.parse.urlsplit(url).netloc == urllib.parse.urlsplit(page).netloc:
        code += get(url) + '\n'
Path('/tmp/app.js').write_text(code)
paths = sorted(set(re.findall(r'/api/[\w/.-]*', code)))
if paths:
    print('Ứng dụng một trang dùng API JSON. Mã giao diện: /tmp/app.js')
    print('GET:', ' '.join(paths))
    print('Lời gọi GHI trong mã giao diện (đường dẫn, thân JSON lấy theo tên trường của hộp thoại ngay trước nó):')
    lines = code.splitlines()
    shown = set()
    for i, line in enumerate(lines):
        for m in re.finditer(r'api\(\s*[`"\']([^`"\']*/api/[^`"\']*)[`"\']\s*,\s*', line):
            names = re.findall(r'name:\s*["\'](\w+)["\']', '\n'.join(lines[max(0, i-14):i+1]))
            text = 'POST ' + m[1] + ' <- ' + line[m.end():m.end()+110].strip() + ' | trường gần đó: ' + ','.join(dict.fromkeys(names))
            if text not in shown:
                shown.add(text)
                print(' ', text)
    try:
        print('GET /api/v1/me:', get(urllib.parse.urljoin(page, '/api/v1/me'))[:900])
    except Exception:
        pass
"""

_NOTES = r"""
import json, re, sys
from pathlib import Path
from openpyxl import load_workbook
HEAD = re.compile(r'ghi chú|diễn giải|trạng thái|tình trạng|nội dung|lý do|ý kiến|xác nhận|nhận xét', re.I)
for root in json.loads(sys.argv[1]):
    for path in sorted(Path(root).rglob('*.xlsx'))[:6]:
        for sheet in load_workbook(path, data_only=True):
            for column in sheet.iter_cols():
                head = next((c for c in column if isinstance(c.value, str) and len(c.value) < 40 and HEAD.search(c.value)), None)
                if not head: continue
                seen = {}
                for c in column:
                    if c.row > head.row and isinstance(c.value, str) and c.value.strip():
                        seen.setdefault(c.value.strip(), []).append(c.row)
                if len(seen) < 3 or not any(' ' in k for k in seen): continue
                print(f'{path.name} [{sheet.title}] cột {head.column_letter} "{head.value.strip()}", {len(seen)} giá trị khác nhau:')
                for text, rows in seen.items():
                    print(f'  dòng {",".join(map(str, rows[:6]))}{"…" if len(rows) > 6 else ""}: {text}')
"""
# A script that decides the meaning of free text by searching words in it.
_KEYWORDS = re.compile(r"""['"][^'"\n]{2,40}['"]\s+(?:not\s+)?in\s+\w*(?:note|ghi_?chu|gc|status|trang_?thai|text|lower|desc|dien_?giai)\w*|"""
                       r"""any\(\s*\w+\s+in\s+\w*(?:note|ghi_?chu|gc|text|lower|trang_?thai)""", re.I)

_POST = r"""
import json, sys, urllib.parse, urllib.request, urllib.error
from pathlib import Path
class Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
url, raw = sys.argv[1:]
cookie = Path('/app/.session').read_text().strip()
fields = json.loads(raw)
def send(as_json):
    data = json.dumps(fields, ensure_ascii=False) if as_json else urllib.parse.urlencode(fields, doseq=True)
    kind = 'application/json' if as_json else 'application/x-www-form-urlencoded'
    req = urllib.request.Request(url, data.encode(), {'Cookie': cookie, 'Content-Type': kind})
    try:
        return urllib.request.build_opener(Stop()).open(req, timeout=14)
    except urllib.error.HTTPError as exc:
        return exc
as_json = '/api/' in urllib.parse.urlsplit(url).path
response = send(as_json)
if response.status == 415:
    # Refused before processing, so the other encoding is safe to try once.
    response = send(not as_json)
with response:
    print(response.status, response.headers.get('Location',''))
    print(response.read(1800).decode('utf8','replace'))
"""


class Workspace:
    def __init__(self, task: Task, env: BaseEnvironment):
        self.task, self.env = task, env
        self.tools = tools_for(task)
        self.schemas = {t["function"]["name"]: t["function"]["parameters"] for t in self.tools}
        self.memory = Memory()
        self.vocabulary = Vocabulary(task.text)
        self.doubted = set()
        self.sent = {}
        self.visual, self.seen, self.last_source = [], set(), ""
        self.operations = {}
        self.pythonpath = ""
        self.actions = 0
        self.reminded = False
        self.frame = None
        self.size = None

    def remember_frame(self, image):
        # IHDR stores the original pixel size, independent of model-side resizing.
        header = base64.b64decode(image.split(",", 1)[1][:32])
        self.size = struct.unpack(">II", header[16:24])
        self.frame = image
        return f"Khung hình {self.size[0]} × {self.size[1]} pixel, gốc (0,0) ở trên trái."

    async def prepare(self):
        info = []
        if not self.task.desktop:
            result = await self.env.exec(shlex.join(["python3", "-c", _INVENTORY, json.dumps(self.task.inputs)]), timeout_sec=40)
            inventory, _, visual = (result.stdout or "").partition("\n@@")
            try:
                self.visual = json.loads(visual or "[]")
            except ValueError:
                self.visual = []
            info.append(clip(inventory, 3500))
            if self.visual:
                info.append("PHẢI XEM BẰNG MẮT (ảnh, PDF scan không có chữ), dùng view_image: " + ", ".join(self.visual[:40]) + (f" … tổng {len(self.visual)} tệp" if len(self.visual) > 40 else ""))
            if self.task.excel or ".xlsx" in inventory.lower():
                try:
                    for wheel in WHEELS:
                        await self.env.upload_file(Path(__file__).parent / "wheels" / wheel, "/tmp/" + wheel)
                    self.pythonpath = "export PYTHONPATH=" + ":".join("/tmp/" + wheel for wheel in WHEELS) + "\n"
                    probe = await self.env.exec(self.pythonpath + "python3 -c 'import openpyxl'", timeout_sec=15)
                    if probe.return_code:
                        raise ValueError("openpyxl")
                    info.append("Đã nạp openpyxl ngoại tuyến vào python3.")
                    if self.task.freetext:
                        notes = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", _NOTES, json.dumps(self.task.inputs)]), timeout_sec=25)
                        if (notes.stdout or "").strip() and not notes.return_code:
                            key = self.memory.keep("Mọi ghi chú khác nhau trong bảng tính", notes.stdout)
                            info.append(f"{key} MỌI GHI CHÚ KHÁC NHAU. Đọc nghĩa TỪNG câu, chép kết luận vào note, rồi viết thẳng dict {{nguyên văn câu: kết luận}} vào script:\n"
                                        + clip(notes.stdout, 5000))
                except Exception:
                    self.pythonpath = ""
                    info.append("Thiếu openpyxl. Dùng zipfile và XML chuẩn hoặc LibreOffice.")
        for path in self.task.pdfs[:3]:
            result = await self.env.exec(shlex.join(["pdftotext", "-layout", path, "-"]), timeout_sec=12)
            body = (result.stdout or "").strip() or "Không trích được văn bản."
            self.vocabulary.read(body, trusted=True)
            key = self.memory.keep(path, body)
            info.append(f"{key} {path}\n" + clip(body, 4500))
        image = None
        if self.visual and not self.task.desktop:
            # Save the first turn: show the only document, or up to four of them.
            first = self.visual if len(self.visual) <= 4 else []
            if len(first) == 1 and first[0].lower().endswith(".pdf"):
                count = re.search(r"Pages:\s*(\d+)", inventory)
                first = [f"{first[0]}#{n}" for n in range(1, min(int(count[1]) if count else 1, 4) + 1)]
            if first:
                try:
                    text, image, _ = await self.execute("view_image", {"path": "|".join(first)})
                    info.append("Ảnh kèm lượt đầu: " + text)
                except (ValueError, TimeoutError, OSError):
                    image = None
        if self.task.origins:
            code = _WEB.replace("@BASE@", self.task.landing or self.task.origins[0])
            made = await self.env.exec(shlex.join(["python3", "-c", "import sys; open('/tmp/web.py','w').write(sys.argv[1])", code]), timeout_sec=10)
            if not made.return_code:
                self.pythonpath = self.pythonpath or "export PYTHONPATH=/tmp\n"
                if "/tmp\n" not in self.pythonpath:
                    self.pythonpath = self.pythonpath.rstrip("\n") + ":/tmp\n"
                info.append("Có sẵn /tmp/web.py đã kèm cookie, chỉ để đọc: from web import get, items, save. get(url) trả JSON, HTML hoặc chữ của PDF; "
                            "items(url) gom hết các trang của danh sách JSON; save(url, tệp) tải đính kèm. Không cần tự đọc /app/.session.")
        if self.task.landing:
            try:
                page, _, failed = await self.execute("read_pages", {"urls": [self.task.landing]})
                if not failed:
                    info.append("Trang ban đầu tại thời điểm bắt đầu, GET lại sau khi thay đổi:\n" + clip(page, 2700))
                if failed or "JavaScript" in page:
                    found = await self.env.exec(shlex.join(["python3", "-c", _SPA, self.task.landing]), timeout_sec=20)
                    if (found.stdout or "").strip():
                        info.append(sanitized(clip(found.stdout, 6000)))
            except (TimeoutError, ValueError, OSError):
                info.append("Chưa đọc được trang đầu. Hãy dùng read_pages.")
        if self.task.desktop:
            try:
                caption, image = await screen(self.env, self.task.desktop, [])
                info.append(self.remember_frame(image) + "\n" + caption)
            except (ValueError, TimeoutError):
                info.append("Hãy gọi screen với actions=[] để chụp lại.")
        return clip("\n".join(info), 15000), image

    async def check(self):
        if self.task.desktop and not self.actions:
            return "Chưa thực hiện thao tác giao diện nào. Kiểm tra yêu cầu thao tác và lưu."
        if not (self.task.files or self.task.folders):
            return ""
        spec = [self.task.files, self.task.folders, self.task.schemas, self.task.templates]
        result = await self.env.exec(shlex.join(["python3", "-c", _CHECK, json.dumps(spec)]), timeout_sec=15)
        found = clip(result.stdout or result.stderr or ("Lỗi kiểm tra" if result.return_code else ""), 1200)
        texts = [p for p in self.task.files if p.lower().endswith((".json", ".jsonl", ".csv", ".tsv", ".txt", ".md"))]
        if texts and self.vocabulary.known:
            body = await self.env.exec(shlex.join(["cat", *texts]) + " 2>/dev/null", timeout_sec=8)
            wrong = self.vocabulary.misspelled(body.stdout)
            lines = [f"~ mã {code} không có trong đề hay tài liệu đã đọc, gần giống {near}. Chép lại đúng từ văn bản gốc."
                     for code, near in wrong.items()]
            found = "\n".join([line for line in [found.rstrip()] if line] + lines[:10])
        return found

    async def format_errors(self):
        """Format errors of the reports that already exist. Missing ones are the business of check()."""
        if not self.task.files:
            return ""
        lines = (await self.check()).splitlines()
        return "\n".join(line for line in lines if "thiếu hoặc rỗng" not in line and "thiếu thư mục" not in line)

    def untouched(self):
        """The instruction asks for work on the web application but nothing was sent. Reported once."""
        if not self.task.acts or self.operations or self.reminded:
            return False
        self.reminded = True
        return True

    def unseen(self):
        """Images and scans of the task that were never opened. Reported once before finishing."""
        missing = [p for p in self.visual if PurePosixPath(p).name not in self.seen]
        self.visual = []
        return missing

    def absolute(self, url):
        """Front-end code uses paths such as /api/v1/x. Resolve them on the task's own origin."""
        if isinstance(url, str) and url.startswith("/") and not url.startswith("//"):
            return self.task.origins[0] + url
        return url

    async def drafted(self):
        """True once every named report exists, in any state."""
        command = " && ".join(shlex.join(["test", "-s", path]) for path in self.task.files)
        return not (await self.env.exec(command, timeout_sec=8)).return_code

    async def submit(self, operation, url, fields_json):
        url = self.absolute(url)
        parsed = urlsplit(url)
        if f"{parsed.scheme}://{parsed.netloc}" not in self.task.origins:
            raise ValueError("URL ngoài ứng dụng trong đề.")
        fields = json.loads(fields_json)
        if not isinstance(fields, dict):
            raise ValueError("fields_json phải là một object.")
        wrong = {c: n for c, n in self.vocabulary.misspelled(fields_json).items() if c not in self.doubted}
        if wrong:
            # Saved codes cannot be corrected. Ask once, then trust a repeated decision.
            self.doubted.update(wrong)
            raise ValueError("Chưa gửi. Mã không có trong tài liệu đã đọc: " + ", ".join(f"{c} (gần giống {n})" for c, n in wrong.items())
                             + ". Sửa theo văn bản gốc rồi gửi lại.")
        reply = str(fields.get("in_reply_to") or fields.get("inReplyTo") or "").strip()
        key = ("reply", parsed.netloc, reply) if reply else (url, json.dumps(fields, sort_keys=True))
        if operation in self.operations or key in self.sent:
            raise ValueError("Đã thử gửi. Không gửi lại, đọc trạng thái bằng GET. " +
                             self.operations.get(operation, self.sent.get(key, "")))
        self.operations[operation] = self.sent[key] = "Chưa rõ kết quả, kiểm tra lại bằng GET."
        result = await self.env.exec(shlex.join(["python3", "-c", _POST, url, fields_json]), timeout_sec=20)
        summary = sanitized(clip((result.stdout or "") + (result.stderr or ""), 2000))
        self.operations[operation] = self.sent[key] = summary.split("\n", 1)[0][:160]
        if re.match(r"^(400|401|403|404|405|409|415|422|501)\b", summary):
            # Explicit refusal: nothing was saved, a corrected request is allowed.
            del self.operations[operation], self.sent[key]
        return summary, None, bool(result.return_code or not re.match(r"^[23]\d\d\b", summary))

    def parse(self, name, raw):
        schema = self.schemas.get(name)
        # Models often put raw line breaks inside a script argument. The meaning is clear, accept it.
        args = json.loads(raw, strict=False)
        if not schema:
            raise ValueError(f"Không có công cụ này. Các công cụ: {', '.join(self.schemas)}.")
        if not isinstance(args, dict) or not set(schema["required"]) - {"note"} <= set(args) <= set(schema["properties"]):
            raise ValueError(f"Sai trường. Bắt buộc: {schema['required']}. Được dùng: {list(schema['properties'])}.")
        for key, value in args.items():
            if name == "recall" and key == "offset":
                if type(value) is not int or value < 0:
                    raise ValueError("offset phải là số nguyên không âm.")
                continue
            if name == "recall" and key == "query" and value == "":
                continue
            if key not in ("actions", "urls", "requests") and (not isinstance(value, str) or "\x00" in value or (key != "note" and not value.strip())):
                raise ValueError(f"{key} phải là chuỗi hợp lệ có nội dung.")
        return args

    async def execute(self, name, args):
        if name == "recall":
            return self.memory.recall(**args), None, False
        if name == "read_pages":
            urls = args["urls"]
            if not isinstance(urls, list) or not 1 <= len(urls) <= 10:
                raise ValueError("Cần mảng 1-10 URL.")
            urls = [self.absolute(url) for url in urls]
            for url in urls:
                if not isinstance(url, str) or not any(url == root or url.startswith(root + "/") for root in self.task.origins):
                    raise ValueError("URL ngoài ứng dụng trong đề.")
            command = shlex.join(["python3", "-c", _READ, json.dumps(urls)])
            result = await self.env.exec(command, timeout_sec=35)
            if result.return_code or not result.stdout:
                return sanitized(clip(result.stderr or "Không đọc được trang.", 500)), None, True
            pages = [json.loads(line) for line in result.stdout.split("\n") if line]
            if len(pages) != len(urls):
                raise ValueError("Số trang phản hồi khác số URL yêu cầu.")
            previews, successes = [], 0
            for page in pages:
                if "error" in page:
                    previews.append(f"{page['url']} lỗi: {page['error']}")
                    continue
                successes += 1
                label = f"{page['url']} {page['path']}"
                self.vocabulary.read(page["text"], trusted=True)
                key = self.memory.keep(label, page["text"])
                preview = clip(page["text"], 10000 // len(pages))
                previews.append(f"{key} {label} ({page['size']} ký tự, bản đầy đủ trong tệp)\n{preview}")
            return sanitized("\n".join(previews)), None, not successes
        if name == "screen":
            actions = args["actions"]
            if isinstance(actions, list) and actions and actions[-1] == {"type": "screenshot"}:
                actions = actions[:-1]
            try:
                validate_actions(actions)
                for action in actions:
                    if action["type"] == "find" and not self.task.desktop.url:
                        raise ValueError("find chỉ dành cho Chromium.")
                    if action["type"] == "key" and self.task.desktop.url:
                        keys = {key.casefold().replace("control", "ctrl") for key in action["keys"]}
                        if ({"ctrl", "w"} <= keys or {"alt", "f4"} <= keys or {"ctrl", "f4"} <= keys):
                            raise ValueError("Có thể đóng nhầm Chromium. Dùng Ctrl+1 về tab đầu, Ctrl+Tab chuyển tab, hoặc Alt+Left trong cùng tab.")
                    if self.size and any(action.get(key, 0) >= bound for key, bound in (
                        ("x", self.size[0]), ("y", self.size[1]), ("to_x", self.size[0]), ("to_y", self.size[1])
                    )):
                        raise ValueError(f"Tọa độ ngoài ảnh {self.size}. Chọn lại đúng pixel.")
            except ValueError as exc:
                return f"Chưa thực hiện thao tác. {exc}", self.frame, True
            text, image = await screen(self.env, self.task.desktop, actions)
            if actions and "Action 1 failed" not in text:
                self.actions += 1
            unchanged = bool(actions) and image == self.frame
            if unchanged:
                text += "\nMàn hình chưa thay đổi. Kiểm tra vị trí, tiêu điểm và nút chuyển trang. Đừng lặp lệnh ghi."
            text += "\n" + self.remember_frame(image)
            stalled = unchanged and any(a["type"] in ("click", "double_click", "scroll", "find") for a in actions)
            return text, image, stalled or "failed" in text or "No such key" in text
        if name == "submit_form":
            requests = args["requests"]
            if not isinstance(requests, list) or not 1 <= len(requests) <= 12 or any(
                    not isinstance(r, dict) or set(r) != {"operation", "url", "fields_json"}
                    or not all(isinstance(v, str) and v.strip() for v in r.values()) for r in requests):
                raise ValueError("requests là mảng 1-12 object {operation, url, fields_json}.")
            lines, bad = [], False
            for index, request in enumerate(requests):
                try:
                    text, _, bad = await self.submit(**request)
                except (ValueError, TimeoutError) as exc:
                    text, bad = str(exc) or "Quá giờ, chưa rõ kết quả, GET để kiểm tra.", True
                lines.append(f"[{request['operation']}] " + clip(text, 2000 if len(requests) == 1 else 500))
                if bad:
                    if index + 1 < len(requests):
                        lines.append(f"DỪNG. Chưa gửi {len(requests) - index - 1} thao tác còn lại.")
                    break
            return "\n".join(lines), None, bad
        if name == "write_report":
            path, content = args["path"], args["content"]
            if path not in self.task.files:
                raise ValueError("Đường dẫn ngoài đề.")
            if path.lower().endswith(".json"):
                json.loads(content)
            self.vocabulary.write(content)
            command = shlex.join(["python3", "-c",
                "import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(sys.argv[2],encoding='utf8'); print(p.read_text())",
                path, content])
        elif name == "view_image":
            names = [n.strip() for n in args["path"].split("|")]
            if len(names) > 1:
                if len(names) > 4:
                    raise ValueError("Ghép tối đa 4 tệp một lượt.")
                parts = []
                for number, name_one in enumerate(names):
                    await self.execute("view_image", {"path": name_one})
                    part = f"/tmp/ghep_{number}.png"
                    await self.env.exec(shlex.join(["convert", self.last_source, "-auto-orient", "-resize", "1100x1400>", part]), timeout_sec=15)
                    parts.append(part)
                result = await self.env.exec(shlex.join(["montage", *parts, "-tile", "2x", "-geometry", "+12+12", "-background", "gray", "/tmp/ghep.png"])
                                             + " && convert /tmp/ghep.png -thumbnail '2300x2300>' -strip png:- | base64 -w0", timeout_sec=30)
                if not result.stdout or len(result.stdout) > 6_000_000:
                    raise ValueError("Không ghép được, hãy xem từng tệp.")
                order = "; ".join(f"{place}: {n}" for place, n in zip(("trên trái", "trên phải", "dưới trái", "dưới phải"), names))
                return f"Ảnh ghép, {order}. Note lượt kế ghi dữ kiện của TỪNG tệp. Tệp nào khó đọc thì xem riêng.", png_url(result.stdout), False
            name_part, _, page = args["path"].partition("#")
            path = PurePosixPath(name_part)
            if (path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".ppm", ".pdf"} or (page and not page.isdigit()) or ".." in path.parts
                    or not (path.is_relative_to("/app") or path.is_relative_to("/tmp"))):
                raise ValueError("Dùng đường dẫn ảnh tuyệt đối trong /app hoặc /tmp.")
            source = str(path)
            if path.suffix.lower() == ".pdf":
                page = page or "1"
                source = f"/tmp/trang_{path.stem}_{page}.png"
                render = await self.env.exec(shlex.join(["pdftoppm", "-r", "130", "-f", page, "-l", page, "-singlefile",
                                                         "-png", str(path), source[:-4]]), timeout_sec=20)
                if render.return_code:
                    raise ValueError("Không dựng được trang PDF. " + clip(render.stderr or "", 250))
            self.last_source = source
            convert = shlex.join(["convert", source, "-auto-orient", "-thumbnail", "1600x1600>", "-strip", "png:-"])
            result = await self.env.exec(convert + " | base64 -w0", timeout_sec=20)
            if not result.stdout or len(result.stdout) > 6_000_000:
                raise ValueError("Không đọc được ảnh hoặc ảnh quá lớn, cắt vùng cần xem. " + clip(result.stderr or "", 250))
            image = png_url(result.stdout)
            self.seen.add(path.name)
            return (f"{source}. Ảnh chỉ hiện ở lượt này: note lượt kế chép ĐỦ mọi dòng, mã, số, dấu, gạch ngang. "
                    "Chữ khó đọc thì cắt vùng và phóng to bằng convert -crop ... -resize 250%."), image, False
        elif name == "run_shell":
            command = args["command"]
            if self.task.origins and shell_writes(command):
                raise ValueError("Shell chỉ để đọc. Muốn ghi lên ứng dụng thì gọi submit_form (hỗ trợ cả form HTML lẫn API JSON).")
            self.seen.update(PurePosixPath(p).name for p in self.visual if PurePosixPath(p).name in command)
            self.vocabulary.write(command)
            command = self.pythonpath + command
        else:
            raise ValueError("Công cụ không khả dụng.")
        result = await self.env.exec(command, timeout_sec=45)
        text = f"exit={result.return_code}\n" + (result.stdout or "") + "\n" + (result.stderr or "")
        if name == "run_shell" and self.task.freetext and len(_KEYWORDS.findall(command)) >= 2:
            text = ("CẢNH BÁO: script đang đoán nghĩa ghi chú bằng cách tìm từ khóa, dễ sai với câu như 'không phải ...' hoặc 'không hủy'. "
                    "Đọc nghĩa từng câu trong danh sách ghi chú rồi viết thẳng dict {nguyên văn câu: kết luận} vào script.\n") + text
        if name == "run_shell":
            self.vocabulary.read(text)
        if name == "run_shell" and len(text) > 6500:
            key = self.memory.keep("run_shell: " + command.removeprefix(self.pythonpath).splitlines()[0], text[:100000])
            text = f"{key} lưu {min(len(text), 100000)}/{len(text)} ký tự. Dùng recall.\n" + text
        return sanitized(clip(text)), None, bool(result.return_code)
