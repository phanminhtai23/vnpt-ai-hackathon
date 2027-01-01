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
            tool("view_image", "Xem một ảnh PNG/JPEG/WebP từ tệp đề bài hoặc ảnh đã cắt/chuyển đổi.", path=STRING),
        ])
        if task.origins:
            tools.append(tool("read_pages", "GET cùng lúc nhiều trang/chi tiết và PDF có cookie. Truyền danh sách URL tuyệt đối, giữ liên kết và form, tối đa 10.",
                              urls={"type": "array", "items": STRING, "minItems": 1, "maxItems": 10}))
        if task.origins and not task.readonly:
            tools.append(tool("submit_form", "Gửi một POST form, tự kèm cookie. url tuyệt đối theo form HTML, "
                              "fields_json là chuỗi JSON object tên trường -> giá trị. operation là mã nghiệp vụ duy nhất "
                              "vd 'duyet:YC01'. Không gửi lại sau redirect, dùng GET để đối chiếu.",
                              operation=STRING, url=STRING, fields_json=STRING))
    return tools


def clip(text, limit=6500):
    if len(text) <= limit:
        return text
    return text[:limit // 2] + "\n[…đã rút gọn, hãy lọc phần cần đọc…]\n" + text[-limit // 2:]


_CHECK = r"""
import csv, json, math, sys, zipfile, xml.etree.ElementTree as ET
from pathlib import Path

def unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError('trùng khóa JSON')
    return dict(pairs)

def number(x):
    if not math.isfinite(float(x)):
        raise ValueError('số không hữu hạn')
    return float(x)

files, folders, schemas = json.loads(sys.argv[1])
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
                    raise ValueError('PDF ảnh. Tải bằng curl có cookie, dùng pdftoppm và view_image.')
            elif response.headers.get_content_type() == 'text/html':
                text = data.decode('utf8','replace')
                text = re.sub(r'(?is)<(style|script)\b.*?</\1>', '', text)
                text = re.sub(r'(?i)</(?:tr|p|li|pre|h[1-6])>|<br\s*/?>','\n',text)
                text = re.sub(r'(?i)<(?!/?(?:input|form|textarea|button|a|select|option|img)\b)[^>]+>', ' ',text)
                text = html.unescape(re.sub(r'[ \t]+',' ',text))
            elif response.headers.get_content_type() in ('text/plain','application/json','text/csv'):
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

_POST = r"""
import json, sys, urllib.parse, urllib.request, urllib.error
from pathlib import Path
class Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
url, raw = sys.argv[1:]
cookie = Path('/app/.session').read_text().strip()
data = urllib.parse.urlencode(json.loads(raw),doseq=True).encode()
req = urllib.request.Request(url, data, {'Cookie':cookie})
try:
    response = urllib.request.build_opener(Stop()).open(req,timeout=14)
except urllib.error.HTTPError as exc:
    response = exc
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
        self.sent = {}
        self.operations = {}
        self.pythonpath = ""
        self.actions = 0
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
            result = await self.env.exec("if [ -d /app/files ]; then find /app/files -type f | head -80; fi", timeout_sec=10)
            inventory = result.stdout or ""
            info.append(clip(inventory, 2000))
            if self.task.excel or ".xlsx" in inventory.lower():
                try:
                    for wheel in WHEELS:
                        await self.env.upload_file(Path(__file__).parent / "wheels" / wheel, "/tmp/" + wheel)
                    self.pythonpath = "export PYTHONPATH=" + ":".join("/tmp/" + wheel for wheel in WHEELS) + "\n"
                    probe = await self.env.exec(self.pythonpath + "python3 -c 'import openpyxl'", timeout_sec=15)
                    if probe.return_code:
                        raise ValueError("openpyxl")
                    info.append("Đã nạp openpyxl ngoại tuyến vào python3.")
                except Exception:
                    self.pythonpath = ""
                    info.append("Thiếu openpyxl. Dùng zipfile và XML chuẩn hoặc LibreOffice.")
        for path in self.task.pdfs[:3]:
            result = await self.env.exec(shlex.join(["pdftotext", "-layout", path, "-"]), timeout_sec=12)
            body = (result.stdout or "").strip() or "Không trích được văn bản."
            key = self.memory.keep(path, body)
            info.append(f"{key} {path}\n" + clip(body, 4500))
        image = None
        if self.task.landing:
            try:
                page, _, failed = await self.execute("read_pages", {"urls": [self.task.landing]})
                if not failed:
                    info.append("Trang ban đầu tại thời điểm bắt đầu, GET lại sau khi thay đổi:\n" + clip(page, 2700))
            except (TimeoutError, ValueError, OSError):
                info.append("Chưa đọc được trang đầu. Hãy dùng read_pages.")
        if self.task.desktop:
            try:
                caption, image = await screen(self.env, self.task.desktop, [])
                info.append(self.remember_frame(image) + "\n" + caption)
            except (ValueError, TimeoutError):
                info.append("Hãy gọi screen với actions=[] để chụp lại.")
        return clip("\n".join(info), 8000), image

    async def check(self):
        if self.task.desktop and not self.actions:
            return "Chưa thực hiện thao tác giao diện nào. Kiểm tra yêu cầu thao tác và lưu."
        if not (self.task.files or self.task.folders):
            return ""
        spec = [self.task.files, self.task.folders, self.task.schemas]
        result = await self.env.exec(shlex.join(["python3", "-c", _CHECK, json.dumps(spec)]), timeout_sec=15)
        return clip(result.stdout or result.stderr or ("Lỗi kiểm tra" if result.return_code else ""), 1200)

    async def submit(self, operation, url, fields_json):
        parsed = urlsplit(url)
        if f"{parsed.scheme}://{parsed.netloc}" not in self.task.origins:
            raise ValueError("URL ngoài ứng dụng trong đề.")
        fields = json.loads(fields_json)
        if not isinstance(fields, dict):
            raise ValueError("fields_json phải là một object.")
        reply = str(fields.get("in_reply_to", "")).strip()
        key = ("reply", parsed.netloc, reply) if reply else (url, json.dumps(fields, sort_keys=True))
        if operation in self.operations or key in self.sent:
            raise ValueError("Đã thử gửi. Không gửi lại, đọc trạng thái bằng GET. " +
                             self.operations.get(operation, self.sent.get(key, "")))
        self.operations[operation] = self.sent[key] = "Chưa rõ kết quả, kiểm tra lại bằng GET."
        result = await self.env.exec(shlex.join(["python3", "-c", _POST, url, fields_json]), timeout_sec=20)
        summary = sanitized(clip((result.stdout or "") + (result.stderr or ""), 2000))
        self.operations[operation] = self.sent[key] = summary.split("\n", 1)[0][:160]
        if re.match(r"^(400|422)\b", summary):
            del self.operations[operation], self.sent[key]
        return summary, None, bool(result.return_code or not re.match(r"^[23]\d\d\b", summary))

    def parse(self, name, raw):
        schema = self.schemas.get(name)
        args = json.loads(raw)
        if not schema or not isinstance(args, dict) or not set(schema["required"]) - {"note"} <= set(args) <= set(schema["properties"]):
            raise ValueError("Tên hoặc trường công cụ không hợp lệ, đối chiếu schema.")
        for key, value in args.items():
            if name == "recall" and key == "offset":
                if type(value) is not int or value < 0:
                    raise ValueError("offset phải là số nguyên không âm.")
                continue
            if name == "recall" and key == "query" and value == "":
                continue
            if key not in ("actions", "urls") and (not isinstance(value, str) or "\x00" in value or (key != "note" and not value.strip())):
                raise ValueError(f"{key} phải là chuỗi hợp lệ có nội dung.")
        return args

    async def execute(self, name, args):
        if name == "recall":
            return self.memory.recall(**args), None, False
        if name == "read_pages":
            urls = args["urls"]
            if not isinstance(urls, list) or not 1 <= len(urls) <= 10:
                raise ValueError("Cần mảng 1-10 URL.")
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
            return await self.submit(**args)
        if name == "write_report":
            path, content = args["path"], args["content"]
            if path not in self.task.files:
                raise ValueError("Đường dẫn ngoài đề.")
            if path.lower().endswith(".json"):
                json.loads(content)
            command = shlex.join(["python3", "-c",
                "import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(sys.argv[2],encoding='utf8'); print(p.read_text())",
                path, content])
        elif name == "view_image":
            path = PurePosixPath(args["path"])
            if (path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or ".." in path.parts
                    or not (path.is_relative_to("/app") or path.is_relative_to("/tmp"))):
                raise ValueError("Dùng đường dẫn ảnh tuyệt đối trong /app hoặc /tmp.")
            convert = shlex.join(["convert", str(path), "-auto-orient", "-thumbnail", "1600x1600>", "-strip", "png:-"])
            result = await self.env.exec(convert + " | base64 -w0", timeout_sec=20)
            if not result.stdout or len(result.stdout) > 6_000_000:
                raise ValueError("Không đọc được ảnh hoặc ảnh quá lớn, cắt vùng cần xem. " + clip(result.stderr or "", 250))
            return str(path), png_url(result.stdout), False
        elif name == "run_shell":
            command = args["command"]
            if self.task.origins and shell_writes(command):
                raise ValueError("Chỉ tra cứu bằng shell. Dùng submit_form nếu đề cho phép ghi.")
            command = self.pythonpath + command
        else:
            raise ValueError("Công cụ không khả dụng.")
        result = await self.env.exec(command, timeout_sec=45)
        text = f"exit={result.return_code}\n" + (result.stdout or "") + "\n" + (result.stderr or "")
        if name == "run_shell":
            label = command.removeprefix(self.pythonpath).strip().splitlines()[0]
            key = self.memory.keep("run_shell: " + label, text[:100000])
            text = f"{key} lưu {min(len(text), 100000)}/{len(text)} ký tự. Dùng recall.\n" + text
        return sanitized(clip(text)), None, bool(result.return_code)
