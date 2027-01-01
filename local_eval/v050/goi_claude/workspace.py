"""Operations executed in the isolated task environment."""

import asyncio
import base64
import copy
import json
import re
import shlex
import struct
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from harbor.environments.base import BaseEnvironment

from .desktop import ACTION_SCHEMA, pixel_actions, png_url, screen, validate_actions
from .evidence import Vocabulary
from .memory import Memory, sanitized
from .task import Task
from .vision import SCRIPT, Reader, load, shared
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
    if not task.desktop:
        # On the desktop every note is already part of the prompt, a recall would only cost a turn.
        tools.append(recall)
    if task.desktop:
        schema = copy.deepcopy(ACTION_SCHEMA)
        browser_help = ""
        if task.desktop.url:
            browser_help = "open(text) tự tìm chữ trên trang rồi bấm liên kết/nút đó. set(text, values) tìm chữ neo rồi điền các ô kế tiếp. visit(texts) mở lần lượt các mã. Ưu tiên ba thao tác này hơn click theo tọa độ. "
        else:
            for kind in ("find", "open", "set"):
                schema["items"]["properties"]["type"]["enum"].remove(kind)
            for name in ("texts", "values"):
                del schema["items"]["properties"][name]
        if task.desktop.url:
            # Typing at a guessed position is what used to go wrong. set does the same by the words on the page.
            for kind in ("find", "fill", "type", "double_click", "drag", "row", "pick"):
                schema["items"]["properties"]["type"]["enum"].remove(kind)
            for name in ("to", "rows", "n"):
                del schema["items"]["properties"][name]
        tools.append(tool("screen", browser_help + "Tối đa 14 thao tác một lượt, ảnh cuối tự trả về. scan (at trong vùng cuộn) chụp trọn trang dài từ đầu đến cuối. visit (" + ("texts" if task.desktop.url else "rows") + ") mở lần lượt từng dòng/liên kết, chụp rồi quay lại. Chèn {'type':'look'} giữa các thao tác để chụp thêm ảnh trung gian, "
                          "vd đọc nhiều trang trong một lượt: bấm Trang sau, look, bấm Trang sau, look. actions=[] để xem lại. at=[x,y] trên thang 0-1000 của ảnh. "
                          + ("Gõ chữ vào ô nào cũng bằng set. " if task.desktop.url else "fill(at,text) bấm rồi thay toàn bộ ô một dòng. type dùng text. ") +
                          "key dùng keys=['ctrl','a'], scroll cần at và dy từ -20 đến 20, dương là xuống.", actions=schema))
        if task.files:
            tools.append(tool("write_report", "Ghi tệp kết quả theo đề. content là CHUỖI toàn bộ nội dung tệp.",
                              path={"type": "string", "enum": list(task.files)}, content=STRING))
    else:
        tools.extend([
            tool("run_shell", "Chạy shell hoặc python3 heredoc trong container, tối đa 45 giây. Chỉ GET để đọc web.", command=STRING),
            tool("view_images", "Xem lại bằng mắt tối đa 8 ảnh trong MỘT lượt: ảnh PNG/JPEG hoặc trang PDF (path '/app/files/a.pdf#2'). region=[x1,y1,x2,y2] trên thang 0-1000 "
                 "để cắt và phóng to một vùng. Ảnh chỉ còn trong lượt kế tiếp.",
                 images={"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "object", "properties": {
                     "path": STRING, "region": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}}, "required": ["path"], "additionalProperties": False}}),
            tool("read_images", "Chép chữ của nhiều ảnh hoặc PDF scan (tối đa 60 tệp hoặc thư mục, vd vừa tải từ web) thành văn bản trong một lượt. Kết quả lưu tại /tmp/doc.",
                 paths={"type": "array", "items": STRING, "minItems": 1, "maxItems": 60}),
        ])
        if task.origins:
            tools.append(tool("read_pages", "GET cùng lúc nhiều trang/chi tiết và PDF có cookie. Truyền danh sách URL tuyệt đối, giữ liên kết và form, tối đa 10.",
                              urls={"type": "array", "items": STRING, "minItems": 1, "maxItems": 10}))
        if task.origins and not task.readonly:
            tools.append(tool("submit_form", "Gửi 1-12 POST lần lượt, tự kèm cookie, dừng ở lỗi đầu tiên. url tuyệt đối theo form HTML "
                              "hoặc API JSON (/api/ tự gửi JSON). fields_json là chuỗi JSON object tên trường -> giá trị. "
                              "operation là mã nghiệp vụ duy nhất vd 'duyet:YC01'. Gửi thử một thao tác đúng trước, đối chiếu bằng GET, "
                              "rồi gộp các thao tác còn lại.",
                              file={"type": "string", "description": "Khi có nhiều hơn 6 thao tác: đường dẫn tệp JSON do script của bạn ghi, chứa mảng requests cùng cấu trúc (tối đa 150). Dùng file thì bỏ requests."},
                              requests={"type": "array", "minItems": 1, "maxItems": 12, "items": {
                                  "type": "object", "additionalProperties": False,
                                  "properties": {"operation": STRING, "url": STRING, "fields_json": STRING},
                                  "required": ["operation", "url", "fields_json"]}}))
            tools[-1]["function"]["parameters"]["required"] = ["note"]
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
                    text = f'PDF scan không có chữ, đã tải về. Dùng view_images hoặc read_images với {scan}#1'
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
                text = f'Ảnh đã tải về. Dùng view_images hoặc read_images với {picture}'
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

# Read-only helper module for the agent's own scripts: cookie, paging, PDF text.
_WEB = r"""
import json, re, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path
sys.path.insert(0, '/tmp')
from tien_ich import cong_thang, ngay, so
from trang import Page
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
        return Page(text).text
def html(url):
    return raw(url).decode('utf8', 'replace')
def doc(name):
    # Text of an input file, attachment, picture or scan, by any part of its name.
    found = [p for p in sorted(Path('/tmp/doc/chu').glob('*.txt')) if name.strip('/').replace('/', '__') in p.name]
    assert found, 'không có tệp ' + name + ', có: ' + ', '.join(p.name for p in Path('/tmp/doc/chu').glob('*.txt'))[:1500]
    return '\n'.join(p.read_text('utf8') for p in found)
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
def pages():
    # Every page collected at the start: {url: {title, text, tables:[{cot, dong}], forms}} or {url: {json}}.
    return json.loads(Path('/tmp/web/trang.json').read_text('utf8'))
def real_section(section):
    # 'm=phieu-chi', '/phieu-chi', 'phieu-chi' name the same section, whatever the address style of the application.
    known = [urllib.parse.unquote(u) for u in pages()]
    if not any(section in u for u in known):
        word = re.split(r'[=/]', section.rstrip('/'))[-1]
        if word and any(word in u for u in known):
            return word
    return section
def rows(section, moi=False):
    section = real_section(section)
    # All rows of a list, all result pages joined, as dicts by column name. section is part of the address, e.g. 'm=ho-tro' or '/api/v1/orders'. moi=True reads the pages again.
    out = []
    for url, page in pages().items():
        path = urllib.parse.unquote(url)
        if section not in path or re.search(r'[?&](?:id|ma)=', path):
            continue
        if moi and 'json' in page:
            page = {'json': {'items': items(url)}} if isinstance(page['json'], dict) and 'items' in page['json'] else {'json': get(url)}
        elif moi:
            page = {'tables': Page(html(url)).tables}
        if 'json' in page:
            if isinstance(page['json'], dict) and path.endswith(section):
                out += page['json'].get('items', [])
        else:
            for t in page['tables']:
                if t['cot']:
                    out += [dict(zip(t['cot'], d)) for d in t['dong']]
    if not out:
        print('KHÔNG CÓ DÒNG cho', section, '. Các trang danh sách:', [u for u in pages() if not re.search(r'[?&](?:id|ma)=', u)][:30])
    unique = {json.dumps(o, ensure_ascii=False): o for o in out}
    return list(unique.values())
def record(code):
    # Detail pages of one code: [(url, text or json)]. Not collected at the start: read it with get(url).
    return [(u, p.get('text') or p.get('json')) for u, p in pages().items() if re.search(r'(?:=|/)' + re.escape(code) + r'$', urllib.parse.unquote(u))]
def cards(section, moi=False):
    section = real_section(section)
    # Detail pages of a section as dicts: {code: {'Nhãn': 'giá trị', ..., 'bang': [table rows as dicts], 'text': whole text}}.
    out = {}
    for u, p in pages().items():
        path = urllib.parse.unquote(u)
        code = re.search(r'(?:[?&](?:id|ma)=|/)([^/=&?]*\d[^/=&?]*)$', path)
        if section not in path or not code:
            continue
        if 'json' in p:
            out[code[1]] = get(u) if moi else p['json']
            continue
        if moi:
            q = Page(html(u)); p = {'text': q.text, 'tables': q.tables}
        card = {}
        for line in p['text'].split('\n'):
            for part in line.split(' · '):
                k, colon, v = part.partition(':')
                if colon and len(k) < 40:
                    card.setdefault(k.strip(), v.strip())
        card['bang'] = [dict(zip(t['cot'], d)) for t in p['tables'] for d in t['dong'] if t['cot']]
        card['text'] = p['text']
        out[code[1]] = card
    if not out:
        print('KHÔNG CÓ CHI TIẾT cho', section, '. Ví dụ địa chỉ:', list(pages())[:30])
    return out
"""

_SHEETS = r"""
import json, sys
from pathlib import Path
from openpyxl import load_workbook
for root in json.loads(sys.argv[1]):
    base = Path(root)
    for path in (sorted(base.rglob('*.xlsx')) if base.is_dir() else [base] if base.suffix == '.xlsx' else [])[:8]:
        book = load_workbook(path)
        for ws in book:
            print(f'{path} [{ws.title}] {ws.dimensions}' + ('' if ws.sheet_state == 'visible' else ' ẨN') + (f' ô gộp {[str(m) for m in list(ws.merged_cells.ranges)[:12]]}' if ws.merged_cells.ranges else ''))
            count = ws.max_row
            for row in ws.iter_rows(max_row=min(count, 60 if count * ws.max_column < 500 else 9)):
                cells = [f'{c.coordinate}={c.value!r}' for c in row if c.value is not None]
                if cells: print('  ' + '; '.join(cells)[:600])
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
import html, json, re, sys, urllib.parse, urllib.request, urllib.error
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
def show(response):
    with response:
        body = response.read(400000).decode('utf8','replace')
    print(response.status, response.headers.get('Location',''))
    text = body
    if '<' in body[:200]:
        try:
            sys.path.insert(0, '/tmp')
            from trang import Page
            text = Page(body).text
        except Exception:
            text = re.sub(r'(?s)<style.*?</style>|<[^>]+>', ' ', body)
    print(text[:1500])
    return body
def confirmation(body):
    # A page that only repeats the request and asks to press one confirm button. Same address, same values, one extra hidden field.
    if response.status != 200 or not re.search(r'xác nhận|confirm|bạn sắp|are you sure', body, re.I):
        return None
    for form in re.findall(r"(?is)<form[^>]*>.*?</form>", body):
        hidden = {html.unescape(n): html.unescape(v) for tag in re.findall(r'(?i)<input[^>]*>', form) if re.search(r"type=['\"]?hidden", tag, re.I)
                  for n in re.findall(r"name=['\"]([^'\"]*)", tag) for v in (re.findall(r"value=(?:'([^']*)'|\"([^\"]*)\")", tag) or [('', '')])[0:1] for v in [v[0] or v[1]]}
        label = re.sub(r'<[^>]+>', '', ' '.join(re.findall(r'(?is)<button.*?</button>', form))).strip()
        action = html.unescape((re.findall(r"action=['\"]([^'\"]*)", form) or [url])[0])
        target = urllib.parse.urljoin(url, action)
        same = all(str(hidden.get(k, '')) == str(v) for k, v in fields.items())
        if same and len(hidden) > len(fields) and target == url and re.search(r'xác nhận|đồng ý|tiếp tục|confirm|yes', label, re.I):
            return hidden
body = show(response)
again = confirmation(body) if not as_json else None
if again:
    print('--- Trang trên chỉ hỏi lại. Harness đã bấm nút xác nhận, kết quả thật:')
    fields = again
    response = send(False)
    show(response)
"""


def fit(blocks, total):
    """Share the space: short texts stay whole, only the long ones are clipped."""
    left, room, limits = len(blocks), total, {}
    for index, (_, text, _) in sorted(enumerate(blocks), key=lambda x: len(x[1][1])):
        limits[index] = min(len(text), max(200, room // left))
        room, left = room - limits[index], left - 1
    out = []
    for index, (title, text, path) in enumerate(blocks):
        cut = len(text) > limits[index]
        out.append(f"### {title}" + (f" (dài {len(text)} ký tự, toàn văn: {path})" if cut else "") + "\n" + (clip(text, limits[index]) if cut else text))
    return "\n".join(out)


_VIEW = r"""
import json, subprocess, sys
from pathlib import Path
Path('/tmp/doc').mkdir(exist_ok=True)
for source, page, region, target in json.loads(sys.argv[1]):
    if source.lower().endswith('.pdf'):
        base = target[:-4] + '_goc'
        subprocess.run(['pdftoppm', '-r', '200' if region else '120', '-f', str(page), '-l', str(page), '-singlefile', '-png', source, base], check=True, timeout=20)
        source = base + '.png'
    w, h = map(int, subprocess.run(['identify', '-format', '%w %h ', source + '[0]'], capture_output=True, text=True, check=True).stdout.split()[:2])
    crop = []
    if region:
        x1, y1, x2, y2 = [round(v * s / 1000) for v, s in zip(region, (w, h, w, h))]
        w, h = max(8, x2 - x1), max(8, y2 - y1)
        crop = ['-crop', f'{w}x{h}+{x1}+{y1}', '+repage']
    scale = min(1500 / max(w, h), 4.0 if region else 2.0)
    subprocess.run(['convert', source + '[0]', '-auto-orient', *crop, '-filter', 'Lanczos', '-resize', f'{max(5, round(scale * 100))}%', '-strip', target], check=True, timeout=20)
"""


class Workspace:
    def __init__(self, task: Task, env: BaseEnvironment, reader: Reader | None = None):
        self.task, self.env, self.reader = task, env, reader
        self.tools = tools_for(task)
        self.schemas = {t["function"]["name"]: t["function"]["parameters"] for t in self.tools}
        self.memory = Memory()
        self.vocabulary = Vocabulary(task.text)
        self.doubted = set()
        self.sent = {}
        self.visual, self.seen = [], set()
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
        return "Tọa độ at=[x,y] theo thang 0-1000 của ảnh."

    async def install(self):
        folder = Path(__file__).parent / "container"
        await self.env.upload_file(folder / "tai_lieu.py", SCRIPT)
        if not self.task.desktop:
            await self.env.upload_file(folder / "relativedelta.py", "/tmp/relativedelta.py")
            await self.env.upload_file(folder / "tien_ich.py", "/tmp/tien_ich.py")
            await self.env.exec("mkdir -p /tmp/bo_tro && cp /tmp/tien_ich.py /tmp/bo_tro/; python3 -c 'import dateutil' 2>/dev/null || (mkdir -p /tmp/bo_tro/dateutil && touch /tmp/bo_tro/dateutil/__init__.py "
                                "&& cp /tmp/relativedelta.py /tmp/bo_tro/dateutil/relativedelta.py)", timeout_sec=15)
        if self.task.origins:
            await self.env.upload_file(folder / "trang.py", "/tmp/trang.py")
            await self.env.upload_file(folder / "thu_thap.py", "/tmp/thu_thap.py")

    async def documents(self, roots):
        """Text of every input file, plus the list of pictures and scanned pages to read by eye."""
        result = await self.env.exec(shlex.join(["python3", SCRIPT, "list", json.dumps(roots)]), timeout_sec=90)
        return json.loads(result.stdout)

    async def collect(self):
        """Read the whole web application once, before the first model turn."""
        code = "import pathlib,sys; pathlib.Path('/tmp/de.txt').write_text(sys.argv[1])"
        await self.env.exec(shlex.join(["python3", "-c", code, self.task.text]), timeout_sec=10)
        result = await self.env.exec(shlex.join(["python3", "/tmp/thu_thap.py", self.task.landing or self.task.origins[0] + "/", "/tmp/de.txt"]), timeout_sec=60)
        return json.loads(result.stdout)

    async def transcribe(self, shots, twice=True):
        """[(title, text, path)] for pictures. The full text is stored in the container and in memory."""
        if not shots or not self.reader:
            return []
        found = await self.reader.read(shots, ["v-flash", "v-swift"], ["v-swift", "v-flash"] if twice and len(shots) <= 24 else None)
        merged = {}
        for shot in shots:
            text = found.get(shot["image"], "[CHƯA ĐỌC ĐƯỢC, dùng view_images]")
            merged.setdefault(shot["path"], []).append((f"--- trang {shot['page']} ---\n" if shot["pages"] > 1 else "") + text)
            if shot["image"] in found:
                self.seen.add(PurePosixPath(shot["path"]).name)
        blocks, whole = [], []
        for path, parts in merged.items():
            text = "\n".join(parts)
            target = "/tmp/doc/chu/" + path.strip("/").replace("/", "__") + ".txt"
            self.vocabulary.read(text, trusted=True)
            self.memory.keep(f"chữ trong ảnh {path}", text)
            blocks.append((path, text, target))
            whole.append((target, text))
        # Files keep the whole text. The prompt shows what is particular to each picture.
        common, short = shared([(p, t) for p, t, _ in blocks])
        blocks = [(p, t, target) for (p, t), (_, _, target) in zip(short, blocks)]
        if common:
            blocks.insert(0, ("Dòng giống nhau ở hầu hết các ảnh, đã lược bên dưới", " / ".join(common)[:900], ""))
        store = "import json,pathlib,sys\nfor p,t in json.loads(sys.stdin.read() if len(sys.argv)<2 else sys.argv[1]):\n q=pathlib.Path(p); q.parent.mkdir(parents=True,exist_ok=True); q.write_text((q.read_text('utf8')+'\\n[CHỮ TRONG ẢNH]\\n' if q.exists() and '[CHỮ TRONG ẢNH]' not in q.read_text('utf8') else '')+t,encoding='utf8')"
        for start in range(0, len(whole), 12):
            await self.env.exec(shlex.join(["python3", "-c", store, json.dumps(whole[start:start + 12])]), timeout_sec=15)
        return blocks

    async def excel(self, info):
        try:
            for wheel in WHEELS:
                await self.env.upload_file(Path(__file__).parent / "wheels" / wheel, "/tmp/" + wheel)
            self.pythonpath = "export PYTHONPATH=" + ":".join("/tmp/" + wheel for wheel in WHEELS) + "\n"
            probe = await self.env.exec(self.pythonpath + "python3 -c 'import openpyxl'", timeout_sec=15)
            if probe.return_code:
                raise ValueError("openpyxl")
            info.append("Đã nạp openpyxl ngoại tuyến vào python3.")
            sheets = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", _SHEETS, json.dumps(self.task.inputs)]), timeout_sec=25)
            if (sheets.stdout or "").strip():
                self.vocabulary.read(sheets.stdout, trusted=True)
                info.append("CẤU TRÚC BẢNG TÍNH:\n" + clip(sheets.stdout, 7000))
            if self.task.freetext:
                notes = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", _NOTES, json.dumps(self.task.inputs)]), timeout_sec=25)
                if (notes.stdout or "").strip() and not notes.return_code:
                    key = self.memory.keep("Mọi ghi chú khác nhau trong bảng tính", notes.stdout)
                    info.append(f"{key} MỌI GHI CHÚ KHÁC NHAU. Đọc nghĩa TỪNG câu, chép kết luận vào note, rồi viết thẳng dict {{nguyên văn câu: kết luận}} vào script:\n"
                                + clip(notes.stdout, 5000))
        except Exception:
            self.pythonpath = ""
            info.append("Thiếu openpyxl. Dùng zipfile và XML chuẩn hoặc LibreOffice.")

    async def prepare(self):
        info = []
        if self.task.desktop:
            return await self.prepare_desktop()
        await self.install()
        jobs = [self.documents(list(self.task.inputs))] + ([self.collect()] if self.task.origins else [])
        docs, *web = await asyncio.gather(*jobs, return_exceptions=True)
        web = web[0] if web and isinstance(web[0], dict) else None
        if not isinstance(docs, dict):
            docs = {"files": [], "texts": {}, "visual": [], "same": []}
        shots = docs["visual"]
        if web and web["files"]:
            try:
                extra = await self.documents(list(web["files"].values()))
                docs["texts"].update(extra["texts"])
                shots = shots + extra["visual"]
            except (ValueError, TimeoutError):
                pass
        names = [f["path"] for f in docs["files"]]
        if names:
            listed = [f"{f['path']} {f['size']}" + (f" LỖI ĐỌC: {f['error']}" if f["error"] else "") for f in docs["files"]]
            info.append(f"TỆP ĐẦU VÀO: {len(names)}\n" + "\n".join(listed[:70]) + (f"\n… còn {len(listed) - 70} tệp" if len(listed) > 70 else ""))
        if docs["same"]:
            info.append("Các tệp trùng từng byte: " + "; ".join(" = ".join(group) for group in docs["same"][:20]))
        if any(n.lower().endswith((".xlsx", ".xlsm")) for n in names) or self.task.excel:
            await self.excel(info)
        # The policies named in the instruction come before the other files.
        order = {path: i for i, path in enumerate(self.task.pdfs)}
        texts = sorted(docs["texts"].items(), key=lambda kv: order.get(kv[0], 99))
        blocks = []
        for path, text in texts:
            self.vocabulary.read(text, trusted=True)
            if len(texts) <= 40:
                self.memory.keep(path, text)
            blocks.append((path, text, "/tmp/doc/chu/" + path.strip("/").replace("/", "__") + ".txt"))
        if blocks:
            info.append(f"CHỮ TRÍCH TỪ {len(blocks)} TỆP (toàn văn mọi tệp ở /tmp/doc/chu/):\n" + fit(blocks[:120], 16000))
        self.visual = list(dict.fromkeys(s["path"] for s in shots))
        try:
            read = await self.transcribe(shots[:160])
        except Exception as exc:
            read = []
            info.append("Chưa đọc sẵn được ảnh: " + clip(sanitized(str(exc)), 200))
        if read:
            info.append(f"CHỮ TRONG {len(read)} ẢNH VÀ PDF SCAN, đã đọc sẵn bằng mắt (toàn văn ở /tmp/doc/chu/). Chỗ nào ghi HAI LẦN ĐỌC KHÁC NHAU hoặc quyết định kết quả "
                        "thì kiểm tra lại bằng view_images có region:\n" + fit(read, 15000))
        if self.task.origins:
            code = _WEB.replace("@BASE@", self.task.landing or self.task.origins[0])
            made = await self.env.exec(shlex.join(["python3", "-c", "import sys; open('/tmp/web.py','w').write(sys.argv[1])", code]), timeout_sec=10)
            if not made.return_code:
                self.pythonpath = self.pythonpath or "export PYTHONPATH=/tmp\n"
                if "/tmp\n" not in self.pythonpath:
                    self.pythonpath = self.pythonpath.rstrip("\n") + ":/tmp\n"
                info.append("Trong python3 có sẵn: from web import rows, cards, record, doc, get, items, save, html. rows('m=ho-tro') trả mọi dòng của một danh sách dạng dict theo tên cột; "
                            "cards('m=ho-tro') trả {mã: {nhãn: giá trị, 'bang': [dòng bảng], 'text': toàn văn}} của mọi hồ sơ đã tải; thêm moi=True để đọc lại sau khi ghi; "
                            "record('MÃ') trả [(url, nội dung)]; doc('tên tệp') trả chữ của tệp, ảnh, đính kèm; get(url) trả chữ của trang mới nhất hoặc JSON; save(url, tệp) tải đính kèm. Các hàm này tự gửi cookie; curl -b tệp thì KHÔNG, đừng dùng curl.")
        if web:
            for block in web["overview"]:
                self.vocabulary.read(block, trusted=True)
            blocks = [(b.split("\n", 1)[0].lstrip("# "), b.split("\n", 1)[-1], f"/tmp/web/muc_{i + 1}.txt") for i, b in enumerate(web["overview"])]
            info.append(f"ỨNG DỤNG WEB đã đọc sẵn {web['pages']} trang lúc bắt đầu (GET lại sau khi thay đổi):\n" + fit(blocks, 17000))
            if web["files"]:
                info.append("Đính kèm đã tải: " + ", ".join(web["files"].values())[:2500])
            actions = web["forms"] + web["calls"]
            if actions and not self.task.readonly:
                info.append("THAO TÁC GHI của ứng dụng (gửi bằng submit_form, đúng tên trường, {mã} thay bằng mã thật, ô chọn gửi phần trước dấu =):\n" + clip("\n".join(actions), 6000))
        elif self.task.origins:
            info.append("Chưa đọc sẵn được ứng dụng. Dùng read_pages với " + (self.task.landing or self.task.origins[0]))
        return clip("\n".join(info), 52000), []

    async def prepare_desktop(self):
        info = []
        try:
            await self.install()
            docs = await self.documents(["/app/files"])
            if docs["files"]:
                info.append("TỆP TRÊN MÁY: " + ", ".join(f["path"] for f in docs["files"]))
            blocks = [(p, t, "") for p, t in docs["texts"].items()]
            for _, text, _ in blocks:
                self.vocabulary.read(text, trusted=True)
            if blocks:
                info.append(fit(blocks, 16000))
            read = await self.transcribe(docs["visual"][:60])
            if read:
                info.append("CHỮ TRONG ẢNH VÀ PDF SCAN trên máy:\n" + fit(read, 9000))
        except Exception as exc:
            info.append("Chưa đọc được tệp trên máy: " + clip(sanitized(str(exc)), 150))
        images = []
        try:
            caption, images = await screen(self.env, self.task.desktop, [])
            place = self.remember_frame(images[-1])
            if self.task.desktop.url:
                # Every browser task starts by reading the open page and the policy linked on it.
                middle = {"x": 640, "y": 440}
                try:
                    caption, images = await screen(self.env, self.task.desktop, [{"type": "scan", **middle}, {"type": "open", "text": ".pdf"}, {"type": "scan", **middle},
                                                                                {"type": "key", "keys": ["ctrl", "1"]}])
                except (ValueError, TimeoutError):
                    pass
                caption = ("Đã chụp sẵn: trọn trang đang mở từ đầu đến cuối, rồi tệp PDF có liên kết trên trang (nếu có), ảnh CUỐI là màn hình hiện tại. "
                           "Ghi note mọi quy tắc và danh sách đọc được vì ảnh chỉ hiện ở lượt này.")
            info.append(place + "\n" + caption)
        except (ValueError, TimeoutError):
            info.append("Hãy gọi screen với actions=[] để chụp lại.")
        return clip("\n".join(info), 30000), images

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

    @property
    def visual_task(self):
        return bool(self.seen)

    async def written(self):
        """The saved text reports, so the final review does not need a turn to open them."""
        texts = [p for p in self.task.files if p.lower().endswith((".json", ".jsonl", ".csv", ".tsv", ".txt", ".md"))]
        if not texts:
            return ""
        body = await self.env.exec(shlex.join(["head", "-c", "5000", *texts]), timeout_sec=8)
        return "Nội dung đầu ra đang có:\n" + clip(body.stdout or "", 5000)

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

    async def keep_output(self):
        """Copy of the outputs that passed every check, taken before the final review touches them."""
        await self.env.exec("rm -rf /tmp/ban_chot && cp -a /app/output /tmp/ban_chot", timeout_sec=10)

    async def restore_output(self):
        """A review that did not end leaves half-made changes. Go back to the checked copy."""
        await self.env.exec("[ -d /tmp/ban_chot ] && cp -a /tmp/ban_chot/. /app/output/", timeout_sec=10)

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
        if key in self.sent:
            raise ValueError("Đã thử gửi đúng thao tác này. Không gửi lại, đọc trạng thái bằng GET. " + self.sent[key])
        if operation in self.operations:
            # The same label for another record, e.g. "duyet" for every slip, is a different action.
            operation = clip(f"{operation} {fields_json}", 160) + f" #{len(self.operations)}"
        self.operations[operation] = self.sent[key] = "Chưa rõ kết quả, kiểm tra lại bằng GET."
        result = await self.env.exec(shlex.join(["python3", "-c", _POST, url, fields_json]), timeout_sec=20)
        summary = sanitized(clip((result.stdout or "") + (result.stderr or ""), 3200))
        self.operations[operation] = self.sent[key] = summary.rsplit("kết quả thật:\n", 1)[-1].split("\n", 1)[0][:160]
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
            if key not in ("actions", "urls", "requests", "images", "paths") and (not isinstance(value, str) or "\x00" in value or (key != "note" and not value.strip())):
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
            try:
                actions = pixel_actions(args["actions"], self.size)
                validate_actions(actions)
                for action in actions:
                    if not self.task.desktop.url and (action["type"] in ("find", "open", "set") or any(isinstance(p, str) for p in action.get("points", []))):
                        raise ValueError("find, open, set và visit theo texts chỉ dành cho Chromium. Ở đây dùng click, points, fill.")
                    if action["type"] == "key" and self.task.desktop.url:
                        keys = {key.casefold().replace("control", "ctrl") for key in action["keys"]}
                        if ({"ctrl", "w"} <= keys or {"alt", "f4"} <= keys or {"ctrl", "f4"} <= keys):
                            raise ValueError("Có thể đóng nhầm Chromium. Dùng Ctrl+1 về tab đầu, Ctrl+Tab chuyển tab, hoặc Alt+Left trong cùng tab.")
            except (ValueError, TypeError) as exc:
                return f"Chưa thực hiện thao tác. {exc}", [self.frame] if self.frame else [], True
            text, images = await screen(self.env, self.task.desktop, actions)
            if actions and "Action 1 failed" not in text:
                self.actions += 1
            unchanged = bool(actions) and len(images) == 1 and images[-1] == self.frame
            if unchanged:
                text += "\nMàn hình chưa thay đổi. Kiểm tra vị trí, tiêu điểm và nút chuyển trang. Đừng lặp lệnh ghi."
            if not self.task.desktop.url and any(a["type"] == "visit" for a in actions):
                text += "\nẢnh có viền đỏ là ảnh GHÉP đủ bốn góc của hồ sơ. Không thấy dấu hay chữ nào trong đó thì hồ sơ KHÔNG có, không cuộn hay kéo để tìm nữa."
            if len(images) > 1:
                text += f"\n{len(images)} ảnh theo thứ tự, ảnh CUỐI là màn hình hiện tại. Ghi note dữ kiện đọc được ở từng ảnh."
            text += "\n" + self.remember_frame(images[-1])
            stalled = unchanged and any(a["type"] in ("click", "double_click", "scroll", "find", "visit") for a in actions)
            return text, images, stalled or "failed" in text or "No such key" in text
        if name == "submit_form":
            requests = args.get("requests") or []
            if args.get("file"):
                read = await self.env.exec(shlex.join(["cat", args["file"]]), timeout_sec=8)
                requests = json.loads(read.stdout or "null")
            if isinstance(requests, dict):
                requests = requests.get("requests") or [requests]
            for request in requests if isinstance(requests, list) else []:
                # Fields given as an object mean the same as the JSON text of that object.
                if isinstance(request, dict) and "fields_json" not in request and "fields" in request:
                    request["fields_json"] = request.pop("fields")
                if isinstance(request, dict) and isinstance(request.get("fields_json"), dict):
                    request["fields_json"] = json.dumps(request["fields_json"], ensure_ascii=False)
            if not isinstance(requests, list) or not 1 <= len(requests) <= 150 or any(
                    not isinstance(r, dict) or set(r) != {"operation", "url", "fields_json"}
                    or not all(isinstance(v, str) and v.strip() for v in r.values()) for r in requests):
                raise ValueError("Cần requests là mảng object {operation, url, fields_json}, hoặc file là tệp JSON chứa mảng đó.")
            lines, bad = [], False
            for index, request in enumerate(requests):
                try:
                    text, _, bad = await self.submit(**request)
                except (ValueError, TimeoutError) as exc:
                    text, bad = str(exc) or "Quá giờ, chưa rõ kết quả, GET để kiểm tra.", True
                lines.append(f"[{request['operation']}] " + clip(text, 2000 if len(requests) == 1 else 500 if len(requests) < 8 else 220))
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
        elif name == "view_images":
            wanted = args["images"] if isinstance(args["images"], list) else [args["images"]]
            jobs = []
            for number, item in enumerate(wanted[:8]):
                item = {"path": item} if isinstance(item, str) else item
                name_part, _, page = str(item.get("path", "")).partition("#")
                path = PurePosixPath(name_part)
                if (path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".ppm", ".pdf"} or (page and not page.isdigit()) or ".." in path.parts
                        or not (path.is_relative_to("/app") or path.is_relative_to("/tmp"))):
                    raise ValueError("Dùng đường dẫn ảnh tuyệt đối trong /app hoặc /tmp.")
                region = item.get("region")
                if region and not (len(region) == 4 and all(type(n) in (int, float) and 0 <= n <= 1000 for n in region) and region[0] < region[2] and region[1] < region[3]):
                    raise ValueError("region=[x1,y1,x2,y2] trên thang 0-1000, x1<x2, y1<y2.")
                jobs.append([str(path), int(page or 1), region, f"/tmp/doc/xem_{number}.png"])
                self.seen.add(path.name)
            result = await self.env.exec(shlex.join(["python3", "-c", _VIEW, json.dumps(jobs)]), timeout_sec=40)
            pictures = await load(self.env, [j[3] for j in jobs]) if not result.return_code else {}
            images = [pictures[j[3]] for j in jobs if j[3] in pictures]
            if not images:
                raise ValueError("Không đọc được ảnh. " + clip(result.stderr or "", 250))
            return ("Ảnh theo thứ tự: " + "; ".join(j[0] + (f"#{j[1]}" if j[0].endswith(".pdf") else "") + (f" vùng {j[2]}" if j[2] else "") for j in jobs)
                    + ". Ảnh chỉ hiện ở lượt này, ghi note dữ kiện của từng ảnh."), images, False
        elif name == "read_images":
            paths = args["paths"] if isinstance(args["paths"], list) else [args["paths"]]
            if any(not isinstance(p, str) or ".." in p or not p.startswith(("/app/", "/tmp/")) for p in paths):
                raise ValueError("Dùng đường dẫn tuyệt đối trong /app hoặc /tmp.")
            docs = await self.documents(paths[:60])
            blocks = await self.transcribe(docs["visual"][:120])
            blocks += [(p, t, "/tmp/doc/chu/") for p, t in docs["texts"].items()]
            if not blocks:
                raise ValueError("Không có ảnh hay PDF nào đọc được trong các đường dẫn này.")
            return fit(blocks, 15000), None, False
        elif name == "run_shell":
            command = args["command"]
            if self.task.origins and shell_writes(command):
                raise ValueError("Shell chỉ để đọc. Muốn ghi lên ứng dụng thì gọi submit_form (hỗ trợ cả form HTML lẫn API JSON).")
            self.seen.update(PurePosixPath(p).name for p in self.visual if PurePosixPath(p).name in command)
            self.vocabulary.write(command)
            command = self.pythonpath + "export PYTHONPATH=$PYTHONPATH:/tmp/bo_tro\n" + command
        else:
            raise ValueError("Công cụ không khả dụng.")
        result = await self.env.exec(command, timeout_sec=45)
        text = f"exit={result.return_code}\n" + (result.stdout or "") + "\n" + (result.stderr or "")
        if name == "run_shell" and self.task.freetext and len(_KEYWORDS.findall(command)) >= 2:
            text = ("CẢNH BÁO: script đang đoán nghĩa ghi chú bằng cách tìm từ khóa, dễ sai với câu như 'không phải ...' hoặc 'không hủy'. "
                    "Đọc nghĩa từng câu trong danh sách ghi chú rồi viết thẳng dict {nguyên văn câu: kết luận} vào script.\n") + text
        if name == "run_shell":
            self.vocabulary.read(text)
        if name == "run_shell" and len(text) > 12000:
            key = self.memory.keep("run_shell: " + command.removeprefix(self.pythonpath).splitlines()[0], text[:100000])
            text = f"{key} lưu {min(len(text), 100000)}/{len(text)} ký tự. Dùng recall.\n" + text
        return sanitized(clip(text, 12000)), None, bool(result.return_code)
