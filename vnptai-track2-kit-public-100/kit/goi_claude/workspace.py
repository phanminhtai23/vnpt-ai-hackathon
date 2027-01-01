"""Operations executed in the isolated task environment."""

import asyncio
import base64
import collections
import copy
import json
import re
import shlex
import unicodedata
import struct
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from harbor.environments.base import BaseEnvironment

from .checks import GRID, LEFT, LOOKUP, ODD, PAIRS, absent, blind_pick, claimed, code_pairs, denied, forgotten, lacking, misfiled, received, rehome, rosters, settled_before, split_lines, states, stray_fields, surplus, touched, typed_pairs, undone, unread, month_first, wrong_button
from .desktop import ACTION_SCHEMA, hasty, pixel_actions, png_url, screen, validate_actions
from .evidence import Vocabulary, slipped
from .memory import Memory, sanitized
from .task import Task
from .vision import SCRIPT, Reader, load, shared
from .web_guard import shell_writes, with_cookie

WHEELS = ("et_xmlfile-2.0.0-py3-none-any.whl", "openpyxl-3.1.5-py2.py3-none-any.whl")
SPARE = ("beautifulsoup4-4.12.3-py3-none-any.whl", "soupsieve-2.6-py3-none-any.whl")
STRING = {"type": "string"}


def tool(name, description, **fields):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {
            **fields, "note": {"type": "string", "description": "Ghi nhớ ngắn các dữ kiện đã xác minh, mã và tiến độ mới."}},
            "required": [*fields, "note"], "additionalProperties": False},
    }}


def report_tool(task):
    return tool("write_report", "Ghi tệp kết quả theo đề. content là CHUỖI toàn bộ nội dung tệp.",
                path={"type": "string", "enum": list(task.files)}, content=STRING)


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
            for kind in ("find", "open", "set", "decide"):
                schema["items"]["properties"]["type"]["enum"].remove(kind)
            for name in ("texts", "values", "press", "reason", "label"):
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
        tools.append(tool("tinh", "Chạy python3 chỉ để TÍNH từ số liệu đã đọc trên màn hình và print kết quả: tổng tiền, chiết khấu theo bậc, số dư lũy kế, hạn mức, ngày quá hạn. Có sẵn ngay, so, lam_tron, "
                          "dem_ngay_lam_viec, cong_ngay_lam_viec, cong_thang, chi_phi_noi_nhan (so báo giá giao nhiều kho). Gọi cùng lượt với công cụ khác được. Không tính nhẩm.", code=STRING))
        if task.files:
            tools.append(report_tool(task))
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
    # The first cells of the hidden table rows: a name that is not shown must not pass for a name that does not exist.
    hidden = [line.strip().strip("|").split("|")[0].strip()[:40] for line in text[limit // 2:-(limit // 2)].split("\n")[1:] if "|" in line]
    hidden = list(dict.fromkeys(h for h in hidden if re.search(r"\w", h)))
    names = f" Có {len(hidden)} dòng bảng bị ẩn: {'; '.join(hidden[:12])}{'…' if len(hidden) > 12 else ''}." if hidden else ""
    return text[:limit // 2] + f"\n[…đã rút gọn, hãy lọc phần cần đọc…{names}]\n" + text[-(limit // 2):]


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
        elif shape.get('code') and (x in NAMES or re.search(r'\.(?:pdf|png|jpe?g|docx|xlsx|txt|csv)$', x, re.I)):
            out.append(f'{at} = {x!r} là tên tệp, mẫu cần mã ("<mã>"). Dùng mã loại hay mã đối tượng mà quy định nêu')
        elif shape['like'] and not re.fullmatch(shape['like'], x):
            out.append(f'{at} = {x!r} sai định dạng ngày giờ của mẫu')

files, folders, schemas, templates = json.loads(sys.argv[1])
NAMES = {n for p in Path('/app').rglob('*') if p.is_file() and not str(p).startswith('/app/output') for n in (p.name, p.stem)} if '"code"' in sys.argv[1] else set()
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
import json, re, subprocess, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path
sys.path.insert(0, '/tmp')
from tien_ich import *
from trang import Page
BASE = '@BASE@'
FORMS = json.loads(@FORMS@)
def only_post(url):
    # The form behind an address that cannot be opened, from the forms collected at the start.
    path = urllib.parse.urlsplit(urllib.parse.urljoin(BASE, url)).path.rstrip('/')
    for form in FORMS:
        address = urllib.parse.urlsplit(form.split(' <- ')[0].split(' ', 1)[-1]).path.rstrip('/')
        if form.startswith('POST ') and re.fullmatch('[^/]+'.join(re.escape(s) for s in re.split(r'\{[^{}]*\}', address)), path):
            return form
def raw(url):
    req = urllib.request.Request(urllib.parse.urljoin(BASE, url), headers={'Cookie': Path('/app/.session').read_text().strip()})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read()
def get(url):
    try:
        data = raw(url)
    except urllib.error.HTTPError as exc:
        form = only_post(url) if exc.code in (404, 405) else None
        if not form:
            raise
        return 'ĐỊA CHỈ NÀY KHÔNG MỞ ĐƯỢC, chỉ nhận dữ liệu gửi lên. Đây là toàn bộ form, đừng tìm thêm, gửi bằng submit_form:\n' + form
    if data[:4] == b'%PDF':
        return subprocess.run(['pdftotext', '-layout', '-', '-'], input=data, capture_output=True).stdout.decode()
    text = data.decode('utf8', 'replace')
    try:
        return json.loads(text)
    except ValueError:
        page = Page(text)
        shown = [f"[form POST {f['action'] or url}: " + '; '.join(i['name'] + '=' + str(i['value']) + (' trong ' + '/'.join(i['options'][:12]) if i.get('options') else '') for i in f['fields']) + ']' for f in page.forms if f['method'] == 'post']
        return page.text + ('\n' + '\n'.join(shown[:5]) if shown else '')
def html(url):
    return raw(url).decode('utf8', 'replace')
def doc(name):
    # Text of an input file, attachment, picture or scan, by any part of its name.
    if name.startswith('http'):
        return str(get(name))
    found = [p for p in sorted(Path('/tmp/doc/chu').glob('*.txt')) if name.strip('/').replace('/', '__') in p.name]
    if not found:
        # The code or the address of a record instead of a file name.
        code = re.split(r'[=/]', name.rstrip('/'))[-1]
        kept = pages() if Path('/tmp/web/trang.json').exists() else {}
        near = [u for u in kept if urllib.parse.unquote(u).endswith(name)] or (links(code) if kept and re.search(r'\d', code) else [])
        if near:
            return '\n'.join(str(kept[u].get('text') or kept[u].get('json')) if u in kept else str(get(u)) for u in near)
        stem = re.sub(r'\W|_', '', Path(name).stem).lower()
        found = [p for p in sorted(Path('/tmp/doc/chu').glob('*.txt')) if len(stem) > 5 and stem in re.sub(r'\W|_', '', p.name).lower()]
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
    # 'kho' is the stock list, not also /kho/phieu or m=kho-phieu. Those are read under their own name.
    kept = {u: p for u, p in pages().items() if section in urllib.parse.unquote(u) and not re.search(r'[?&](?:id|ma)=', urllib.parse.unquote(u))}
    exact = {u: p for u, p in kept.items() if re.search(re.escape(section) + r'/?(?=$|[?&])', urllib.parse.unquote(u))}
    if len(exact) < len(kept) and any('json' in p or any(t['cot'] and t['dong'] for t in p['tables']) for p in exact.values()):
        print('rows(' + repr(section) + ') chỉ lấy đúng trang này. Trang khác cùng tên:', sorted({re.sub(r'[?&](?:trang|page|p|offset|tu|den)=[^&]*', '', urllib.parse.unquote(u)) for u in kept if u not in exact})[:6], file=sys.stderr)
        kept = exact
    for url, page in kept.items():
        path = urllib.parse.unquote(url)
        if moi and 'json' in page:
            page = {'json': {'items': items(url)}} if isinstance(page['json'], dict) and 'items' in page['json'] else {'json': get(url)}
        elif moi:
            page = {'tables': Page(html(url)).tables}
        if 'json' in page:
            if isinstance(page['json'], dict) and path.endswith(section):
                out += page['json'].get('items', [])
        else:
            # Several tables with the same columns on one page: only the heading above tells whose rows they are.
            same = [t for t in page['tables'] if t['cot'] and t['dong']]
            many = len({t.get('muc', '') for t in same}) > 1 and len({tuple(t['cot']) for t in same}) < len(same)
            for t in same:
                out += [{**({'muc': t.get('muc', '')} if many else {}), **dict(zip(t['cot'], d))} for d in t['dong']]
    if not out:
        print('KHÔNG CÓ DÒNG cho', section, '. Các trang danh sách:', [u for u in pages() if not re.search(r'[?&](?:id|ma)=', u)][:30])
    unique = {json.dumps(o, ensure_ascii=False): o for o in out}
    return list(unique.values())
def links(code):
    # Addresses of the detail pages of a code, opened at the start or not.
    known = json.loads(Path('/tmp/web/lien_ket.json').read_text('utf8'))
    found = [u for u in pages() if re.search(r'(?:=|/)' + re.escape(code) + r'$', urllib.parse.unquote(u))]
    return list(dict.fromkeys(found + [records[code] for records in known.values() if code in records]))
def record(code, moi=False):
    # Detail pages of one code: [(url, text or json)]. A page that was not collected at the start is fetched now.
    kept, out = pages(), []
    for u in links(code):
        out.append((u, get(u) if moi or u not in kept else kept[u].get('text') or kept[u].get('json')))
    if not out:
        print('KHÔNG CÓ trang chi tiết nào của mã', code, 'trong các liên kết của ứng dụng. Mã có thể chỉ nằm trong danh sách, xem bằng rows().')
    return out
def __getattr__(name):
    if name == 'submit_form':
        import builtins
        return builtins.submit_form
    return gan_dung(name, globals())
def card_of(p):
    card = {}
    for line in p['text'].split('\n'):
        for part in line.split(' · '):
            k, colon, v = part.partition(':')
            if colon and len(k) < 40:
                card.setdefault(k.strip(), v.strip())
    card['bang'] = [dict(zip(t['cot'], d)) for t in p['tables'] for d in t['dong'] if t['cot']]
    card['text'] = p['text']
    return card
def cards(section, moi=False, ma=None):
    # ma=['PX-1', 'PX-2']: exactly these records, fetched when they were not collected at the start.
    if ma:
        kept, out = pages(), {}
        for code in [ma] if isinstance(ma, str) else ma:
            for u in links(code):
                p = kept.get(u)
                if p is None or moi:
                    data = raw(u).decode('utf8', 'replace')
                    try:
                        p = {'json': json.loads(data)}
                    except ValueError:
                        q = Page(data); p = {'text': q.text, 'tables': q.tables}
                if section.split('=')[-1].strip('/') in urllib.parse.unquote(u) or code not in out:
                    out[code] = p['json'] if 'json' in p else card_of(p)
            if code not in out:
                print('KHÔNG CÓ trang chi tiết của', code)
        return out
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
        out[code[1]] = card_of(p)
    known = json.loads(Path('/tmp/web/lien_ket.json').read_text('utf8'))
    more = max((len(set(v) - set(out)) for k, v in known.items() if section in urllib.parse.unquote(k)), default=0)
    if out and more:
        print(f'cards({section!r}): mới có {len(out)} hồ sơ mở sẵn, còn {more} hồ sơ chưa mở. Cần hồ sơ nào thì cards({section!r}, ma=[các mã]).')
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
def forms_after(place):
    # What a person would see next: the page of the saved record and the forms on it.
    sys.path.insert(0, '/tmp')
    from trang import Page
    address = urllib.parse.urljoin(url, place)
    if urllib.parse.urlsplit(address).netloc != urllib.parse.urlsplit(url).netloc:
        return
    with urllib.request.urlopen(urllib.request.Request(address, headers={'Cookie': cookie}), timeout=6) as got:
        page = Page(got.read(400000).decode('utf8', 'replace'))
    for form in page.forms:
        names = [f['name'] + ('=' + f['value'] if f['type'] == 'hidden' else '') for f in form['fields']]
        if form['method'] == 'post' and any(f['type'] not in ('hidden', 'submit', 'button') for f in form['fields']):
            print('@@FORM@@', json.dumps([urllib.parse.urljoin(address, form['action'] or address), names], ensure_ascii=False))
if not as_json and 300 <= response.status < 400 and response.headers.get('Location'):
    try:
        forms_after(response.headers['Location'])
    except Exception:
        pass
"""


def new_form(line, known):
    """A form seen on the page of a saved record as text, "" when the collected list already has it."""
    address, names = json.loads(line)
    shape = re.sub(r"[A-Za-z]{1,6}(?:-[A-Za-z0-9]+)*-\d+|(?<=/)\d+(?=/|$)|(?<==)\d+", "{mã}", address)
    plain = [n for n in names if "=" not in n]
    for entry in known:
        if entry.startswith("POST " + shape + " <-") and all(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", entry) for n in plain):
            return ""
    return f"POST {address} <- " + "; ".join(names)


def reply_code(fields):
    """Code of the letter that this form answers, "" for anything else. Applications name the field in_reply_to, inReplyTo, tra_loi, MOI[TRA_LOI]..."""
    for name, value in fields.items():
        if re.search(r"in_?reply|reply_?to|tra_?loi", name, re.I) and isinstance(value, str) and re.fullmatch(r"[\w.-]*\d", value.strip()):
            return value.strip()
    return ""


def recipient(fields):
    """The one address in a form, "" without it."""
    return next((v.strip().casefold() for v in fields.values() if isinstance(v, str) and re.fullmatch(r"\s*[\w.+-]+@[\w.-]+\s*", v)), "")


def order_lines(fields):
    """Sum of quantity x unit price of the order lines in a form or an API body, 0 without any."""
    def number(value):
        text = re.sub(r"[.,\s]|đ$", "", str(value))
        return int(text) if text.isdigit() else None
    total = 0
    if isinstance(fields, dict):
        many = next((number(v) for k, v in fields.items() if re.fullmatch(r"(?:.*_)?(?:qty|quantity|so_?luong|sl)", k, re.I)), None)
        price = next((number(v) for k, v in fields.items() if re.fullmatch(r"(?:unit_?)?price|don_?gia", k, re.I)), None)
        total = (many or 0) * (price or 0)
    for value in fields.values() if isinstance(fields, dict) else fields if isinstance(fields, list) else ():
        if isinstance(value, (dict, list)):
            total += order_lines(value)
    return total


def stated_totals(fields):
    """Amounts written as `Tổng cộng: 1.000 đ` in the texts of a form."""
    text = unicodedata.normalize("NFC", "\n".join(v for v in fields.values() if isinstance(v, str)))
    return {int(re.sub(r"\D", "", n)) for n in re.findall(r"[Tt]ổng(?: cộng| tiền| giá trị)?[^:\n\d]{0,25}:\s*(\d[\d.,\s]*)(?:đ|VN|₫)", text)}


_RECORD = re.compile(r"([^\W\d_]{1,6}-)\d[\w-]*")
_BUTTON = re.compile(r"(?i)(không duyệt|duyệt|từ chối|xác nhận|lưu|gửi|đồng ý|hủy|huỷ|xóa|xoá|tạo|cập nhật|lọc|tìm|đóng|quay lại|áp dụng|nộp|ghi|pdf)\b")


def absent_labels(instruction, fields):
    """Labels such as `Số tài liệu hợp lệ: <...>` that the instruction puts in the letter and the letter does not have, letter by letter."""
    labels = dict.fromkeys(m.strip() for m in re.findall(r"`([^`:\n]{4,40}):[^`\n]*`", unicodedata.normalize("NFC", instruction)) if " " in m.strip() and not m.isascii())
    body = unicodedata.normalize("NFC", "\n".join(v for v in fields.values() if isinstance(v, str)))
    return [label + ":" for label in labels if label + ":" not in body]


def _shape(template):
    """A pattern for the value in `Nhãn: <NCC-... cách nhau dấu phẩy, hoặc Không>`, None when the template leaves it free."""
    template = template.strip()
    inner = re.fullmatch(r"<([^<>]+)>(.*)", template)
    if not inner:
        return None
    words, unit = inner[1].strip(), inner[2].strip()
    other = re.search(r",?\s*hoặc ([^,|]+)$", words)
    head = words[:other.start()].strip() if other else words
    if re.fullmatch(r"\w+(?:\s*\|\s*\w+)+", head):
        core = "(?:" + "|".join(re.escape(w.strip()) for w in head.split("|")) + ")"
    elif code := re.match(r"([A-ZĐ]{1,6}-)(?:\.\.\.|…)", head):
        core = re.escape(code[1]) + r"[\w-]+"
        if "phẩy" in head:
            core += rf"(?:\s*,\s*{core})*"
        elif head[code.end():].strip():
            return None
    elif head.startswith("số nguyên"):
        core = r"-?\d+"
    elif head == "YYYY-MM-DD":
        core = r"\d{4}-\d\d-\d\d"
    else:
        return None
    if unit:
        core += r"\s*" + re.escape(unit)
    return "(?:" + core + ("|" + re.escape(other[1].strip()) if other else "") + ")"


def misshapen(instruction, text):
    """Lines `Nhãn: giá trị` of a letter whose value does not have the form that the instruction gives for that label."""
    text = unicodedata.normalize("NFC", text)
    wrong = []
    for label, template in dict(re.findall(r"`([^`:\n]{4,40}):\s*(<[^`\n]*)`", unicodedata.normalize("NFC", instruction))).items():
        shape = _shape(template)
        for value in re.findall(rf"(?m)^[ \t]*{re.escape(label.strip())}:[ \t]*(.*?)[ \t\r]*$", text) if shape else []:
            if value and not re.fullmatch(shape, value):
                wrong.append(f"'{label.strip()}: {value}' phải theo mẫu {template}")
    return wrong


def per_piece(code, read):
    """Offers in chi_phi_noi_nhan whose box price was multiplied: the price is nowhere in what was read, the price divided by the box size is."""
    known = {re.sub(r"\D", "", n) for n in re.findall(r"\d[\d.,]*\d", read)}
    wrong = []
    for offer in re.findall(r"[({]([^(){}]*gia_kien[^(){}]*)[)}]", code):
        found = dict(re.findall(r"(chiec_moi_kien|gia_kien)['\"]?\s*[=:]\s*([\d_]+)", offer))
        if len(found) == 2:
            size, price = (int(found[k].replace("_", "")) for k in ("chiec_moi_kien", "gia_kien"))
            if size > 1 and not price % size and str(price) not in known and str(price // size) in known:
                wrong.append((price, price // size))
    return wrong


def letters_of(overview):
    """{code: (sender, receiver, text)} of the letters in the pages read at the start."""
    found = {}
    for block in overview:
        for code, sender, receiver, rest in re.findall(r"(?m)^- ([A-Z]{1,5}-?\d+): [^\n]*?Từ: *([\w.+-]+@[\w.-]+)[^\n]*?Đến: *([\w.+-]+@[\w.-]+)([^\n]*)$", block):
            found.setdefault(code, (sender.casefold(), receiver.casefold(), rest.strip(" ·/")))
        # The same letters as rows of an API list. A body can go over several lines.
        if re.search(r"(?mi)^\w+ \| (?:from|sender)\w* \| (?:to|recipient|receiver)\w* \|", block):
            row = r"^([A-Z]{1,5}-?\d+) \| ([\w.+-]+@[\w.-]+) \| ([\w.+-]+@[\w.-]+) \| "
            for code, sender, receiver, rest in re.findall(r"(?ms)" + row + r"(.*?)(?=" + re.sub(r"\((?!\?)", "(?:", row) + r"|^#|\Z)", block):
                found.setdefault(code, (sender.casefold(), receiver.casefold(), re.sub(r"\s*\n\s*", " / ", rest.strip(" |\n"))))
    return found


def outdated(task, mail, code, ignored=()):
    """The newer letter of the same sender when the instruction wants the newest one answered, "" otherwise."""
    if code not in mail or not re.search(r"thư[^.;\n]{0,40}mới nhất", task, re.I):
        return ""
    day, at = day_of(task), lambda c: (re.findall(r"Nhận lúc: *(\d{4}-\d\d-\d\d[ T]\d\d:\d\d)", mail[c][2]) or re.findall(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d", mail[c][2]) or [""])[-1]
    newer = [c for c in mail if c not in ignored and mail[c][0] == mail[code][0] and at(code) and at(c) > at(code) and (not day or at(c).startswith(day))]
    return max(newer, key=at, default="")


def reply_only(task, mail, requests):
    """Letters without an attachment that this batch answers while it makes fewer records than answers, though the instruction says that a request may stand
    in the letter itself. "No order form attached" is then no reason to make nothing."""
    if not re.search(r"(?:trong|ở) (?:phần |nội dung )?thân thư", task, re.I):
        return {}
    replies, made = [], 0
    for request in requests:
        try:
            fields = json.loads(request["fields_json"], strict=False)
            code = reply_code(fields)
        except (ValueError, AttributeError, KeyError, TypeError):
            continue
        if code:
            replies.append(code)
        elif not recipient(fields):
            made += 1
    if not 0 < made < len(set(replies)):
        return {}
    return {code: mail[code][2] for code in dict.fromkeys(replies) if code in mail and not re.search(r"đính kèm|\.(?:pdf|xlsx?|csv|docx?|png|jpe?g)\b", mail[code][2], re.I)}


def day_of(text):
    """The one day the instruction is about, as YYYY-MM-DD, "" without one."""
    day = re.search(r"ngày (\d\d?)/(\d\d?)/(\d{4})", text)
    return f"{day[3]}-{int(day[2]):02d}-{int(day[1]):02d}" if day else ""


def ordered(text):
    """{item: quantity} of the ticked rows of an order form, {} when a row has no clear mark."""
    rows = re.findall(r"(?m)^\W*\d+\s*\|\s*([A-Z][A-Z0-9-]{2,})\s*\|[^|\n]*\|\s*([\d.]+)\s*\|([^\n]*)$", text)
    if not rows or any(not re.search(r"[✓✔☑✗✘☒]", rest) for _, _, rest in rows):
        return {}
    return {item: int(count.replace(".", "")) for item, count, rest in rows if re.search(r"[✓✔☑]", rest)}


def struck(text):
    """Items on the crossed rows of an order form."""
    return [m for m in re.findall(r"(?m)^\W*\d+\s*\|\s*([A-Z][A-Z0-9-]{2,})\s*\|[^\n]*[✗✘☒]", text)]


def standing(lines, wanted):
    """Numbers of the lines of records in another state, for a list copied with one cell per line: a code alone on its line, then its cells."""
    starts = [n for n, line in enumerate(lines) if re.fullmatch(r"\s*[A-Z]{2,}-\d+\s*", line)]
    out, blocks, seen = [], 0, set()
    for start, following in zip(starts, [*starts[1:], len(lines)]):
        end = next((n for n in range(start + 1, following) if not lines[n].strip()), following)
        block = [line.strip() for line in lines[start:end]]
        # The last record on a picture can run into other text. Only whole, ordinary records go.
        if 4 <= len(block) <= 10 and (wanted.casefold() not in " ".join(block).casefold() or tuple(block) in seen):
            out += range(start, end)
            blocks += 1
        seen.add(tuple(block))
    return out if blocks >= 4 else []


def pending_only(info, instruction):
    """Without the rows of a long list whose state is not the one the instruction is about."""
    wanted = re.search(r"trạng thái\s*[\"“]([^\"”\n]{3,40})[\"”]", unicodedata.normalize("NFC", instruction))
    if not wanted:
        return info
    out, left, dropped = [], 0, [n for n, line in enumerate(info.splitlines()) if line.count("|") >= 4 and re.match(r"\W*[A-Z]{2,}-\d+", line) and wanted[1].casefold() not in line.casefold()]
    if len(dropped) < 8:
        dropped = standing(info.splitlines(), wanted[1])
    if len(dropped) < 8:
        return info
    dropped = set(dropped)
    for n, line in enumerate(info.splitlines()):
        if n in dropped:
            left += 1
            continue
        if left and n - 1 in dropped:
            out.append(f"(lược {left} dòng ở trạng thái khác hoặc lặp lại, không cần xét)")
            left = 0
        out.append(line)
    return "\n".join(out)


def circulation(texts):
    """{package: True when its line in the transcribed logs ends with a cross, False with a tick}. One cross in any reading counts."""
    found = {}
    for text in texts:
        for name, rest in re.findall(r"(?m)^[|\s]*([\w.-]+\.tar\.gz)\b([^\n]*)$", text):
            last = ([c.strip(" []") for c in rest.split("|") if c.strip()] or [""])[-1]
            if last in ("✗", "X", "x", "×", "✘", "✓", "✔", "V", "v"):
                found[name] = found.get(name, False) or last in ("✗", "X", "x", "×", "✘")
    return found


def table_of(text):
    """Data rows of a small delimited file as lists of cells, [] when it is not one."""
    lines = [line for line in text.splitlines() if line.strip()]
    for mark in (";", "\t", ","):
        rows = [[c.strip().strip('"') for c in line.split(mark)] for line in lines]
        if len(rows) >= 4 and len(rows[0]) >= 3 and all(len(row) == len(rows[0]) for row in rows):
            return rows[1:] if len(rows) <= 400 else []
    return []


def retyped(command, tables):
    """{path: lines} of the data files whose rows were typed again by hand in a script."""
    found = {}
    lines = [set(re.findall(r"[^\s'\"\[\](){},;:=|]+", line)) for line in command.splitlines()]
    for path, rows in tables.items():
        name = re.escape(PurePosixPath(path).name)
        if re.search(rf"/{name}|['\"]{name}['\"]", command):
            continue  # The script reads the file. A name in a comment or a title is not reading.
        wanted = [{c for c in row if c and " " not in c} for row in rows]
        wanted = [w for w in wanted if len(w) >= 3]
        count = sum(any(len(w & line) >= max(3, 0.6 * len(w)) for w in wanted) for line in lines if len(line) >= 3)
        if wanted and count >= 3 and count >= 0.4 * len(wanted):
            found[path] = count
    return found


_RULES = re.compile(r"quy[ _]?ch[eế]|quy[ _]?[dđ][iị]nh|quy tắc|ch[ií]nh[ _]s[aá]ch|th[uư][ _]m[oờ]i|c[oô]ng[ _]v[aă]n|ph[uụ][ _]l[uụ]c|l[aà]m[ _]r[oõ]|[dđ][ií]nh[ _]ch[ií]nh|h[uư][oớ]ng[ _]d[aẫ]n|"
                    r"th[oô]ng[ _]b[aá]o|n[oộ]i[ _]quy|b[oổ][ _]sung|^\W*[dđ]iều \d", re.I | re.M)


def fit(blocks, total):
    """Share the space: rules stay whole, then short texts, only the long ones are clipped."""
    limits, spare = {}, 9000
    for index, (title, text, _) in sorted(enumerate(blocks), key=lambda x: len(x[1][1])):
        # A clause lost in the middle of a policy costs the task. These come on top of the shared space.
        if len(text) <= min(6000, spare) and _RULES.search(title.rsplit("/", 1)[-1] + "\n" + text[:300]):
            limits[index], spare = len(text), spare - len(text)
    # A lone file is a lookup table or a list, one of a numbered series is one record among many. Clip the series first.
    series = collections.Counter(re.sub(r"\d+", "#", title.rsplit("/", 1)[-1]) for title, _, _ in blocks)
    room, lone = total, total * 6 // 10
    for index, (title, text, _) in sorted(enumerate(blocks), key=lambda x: len(x[1][1])):
        if index not in limits and series[re.sub(r"\d+", "#", title.rsplit("/", 1)[-1])] == 1 and len(text) <= min(3000, lone):
            limits[index], room, lone = len(text), room - len(text), lone - len(text)
    left = len(blocks) - len(limits)
    for index, (_, text, _) in sorted(enumerate(blocks), key=lambda x: len(x[1][1])):
        if index in limits:
            continue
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
for source, page, region, target, *most in json.loads(sys.argv[1]):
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
    scale = min((most or [1500])[0] / max(w, h), 4.0 if region else 2.0)
    subprocess.run(['convert', source + '[0]', '-auto-orient', *crop, '-filter', 'Lanczos', '-resize', f'{max(5, round(scale * 100))}%', '-strip', target], check=True, timeout=20)
"""


_JOURNAL = r"""
import collections, sys
sys.path.insert(0, '/tmp')
from tien_ich import nhat_ky
found = nhat_ky(sys.argv[1])
bad = [r for r in found if r['muc'] in ('ERROR', 'FATAL', 'CRITICAL')]
if found and len(bad) <= 90:
    print(f'{len(found)} bản ghi, {len(bad)} dòng mức lỗi: giờ VN | tên gốc | mã | dòng nguyên văn')
    for r in bad:
        print(r['luc'].strftime('%Y-%m-%d %H:%M:%S'), '|', r['dich_vu'], '|', r['ma'], '|', r['dong'][:170])
    hours = collections.defaultdict(set)
    for r in found:
        hours[r['luc'].strftime('%Y-%m-%d'), r['dich_vu']].add(r['luc'].hour)
    if len(hours) <= 60:
        print('Giờ VN có ít nhất một dòng, theo ngày và tên gốc:')
        for (day, name), h in sorted(hours.items()):
            print(day, name, sorted(h))
"""
PAPERS = re.compile(r"hóa đơn|phiếu thu|phiếu chi|viết tay|biên lai|biên nhận|ảnh chụp|bản chụp", re.I)
# Pure arithmetic for desktop tasks: nothing here may reach files, the network or other programs.
_UNSAFE = re.compile(r"\b(?:open|exec|eval|compile|input|getattr|setattr|globals|vars|breakpoint|__\w+__|os|sys|subprocess|socket|urllib|requests|http|pathlib|shutil|ctypes|importlib|builtins|van_ban|nhat_ky|du_lieu_ca_nhan)\b")
_IMPORT = re.compile(r"^\s*(?:from|import)\s+(?!(?:tien_ich|math|datetime|decimal|fractions|itertools|collections|json|re|statistics)\b)", re.M)


class Already(ValueError):
    """The same action was saved before, under `key`."""

    def __init__(self, text, key):
        super().__init__(text)
        self.key = key


_SCAN = r"""
import sys
sys.path.insert(0, '/tmp')
from tien_ich import du_lieu_ca_nhan
out = du_lieu_ca_nhan(sys.argv[1])
for name, rows in out.items():
    kinds = sorted({r['loai'] for r in rows if r['hieu_luc']})
    why = '; '.join(f"{r['loai']}: {r['ly_do']}" for r in rows if not r['hieu_luc'])
    again = ' | '.join(sorted({p for r in rows for p in ('nhìn lại', 'kiểm tra lại') if p in r['dong']}))
    print(name, '=>', ', '.join(kinds) or 'KHÔNG CÓ', f'(đã bỏ {why})' if why else '', f'[{again}]' if again else '')
print(len(out), 'tệp,', sum(any(r['hieu_luc'] for r in rows) for rows in out.values()), 'tệp có dữ liệu còn hiệu lực')
"""


class Workspace:
    def __init__(self, task: Task, env: BaseEnvironment, reader: Reader | None = None):
        self.task, self.env, self.reader = task, env, reader
        self.tools = tools_for(task)
        self.schemas = {t["function"]["name"]: t["function"]["parameters"] for t in [*self.tools, report_tool(task)]}
        self.memory = Memory()
        self.vocabulary = Vocabulary(task.text)
        self.doubted, self.judged = set(), set()
        self.held_letters = {}  # texts of the letters held back
        self.told, self.closed = set(), {}  # letters held back once, letters that a second vote refused as well
        self.refused = {}  # {letter: why it gets no answer}, found but not yet told to the model
        self.tables, self.forms, self.further, self.labelled = {}, [], [], set()
        self.priced = self.empty = self.ledger = False
        self.redo = 0  # records cancelled and not made again yet
        self.sums, self.stated = {}, set()  # value of the order lines saved per address, totals named in the letters
        self.boxed = False
        self.mail, self.passed = {}, set()  # Letters read at the start, codes whose silence was already questioned.
        self.shaped = set()  # Labelled lines already objected to.
        self.answered, self.warned = {}, set()  # recipient: codes of the letters answered
        self.broken = []  # preparations that failed, for the trace
        self.names = []  # input files found on the machine
        self.sent, self.same, self.replied, self.letters = {}, {}, 0, False
        self.log = []
        self.wary = False
        self.menu, self.lists = None, {}
        self.rosters = rosters([task.text])
        self.visual, self.seen = [], set()
        self.operations = {}
        self.deadline = float("inf")
        self.edited = set()  # output files that differed from their source at an earlier finish
        self.waiting, self.done, self.opened = [], [], set()  # records of the first list by their state, and those looked at since
        self.gone = []  # files the rules mention with "nếu có" and that do not exist
        self.pythonpath = ""
        self.actions = 0
        self.miscoded = {}  # {code read wrong from a picture: what the page really says, "" when unknown}
        self.said = ""  # the note of the call that is running
        self.used = []  # clicks in a window application: [x, y, a reason was chosen before]
        self.anchor = None  # a point inside the list of a window application, known from the last row action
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
        await self.env.upload_file(folder / "tien_ich.py", "/tmp/tien_ich.py")
        if not self.task.desktop:
            await self.env.upload_file(folder / "relativedelta.py", "/tmp/relativedelta.py")
            await self.env.exec("mkdir -p /tmp/bo_tro && cp /tmp/tien_ich.py /tmp/bo_tro/; python3 -c 'import dateutil' 2>/dev/null || (mkdir -p /tmp/bo_tro/dateutil && touch /tmp/bo_tro/dateutil/__init__.py "
                                "&& cp /tmp/relativedelta.py /tmp/bo_tro/dateutil/relativedelta.py)", timeout_sec=15)
            # Python started from run_shell loads this by itself. The check of the command text cannot see a request built at run time.
            await self.env.upload_file(folder / "nen.py", "/tmp/bo_tro/sitecustomize.py")
            for wheel in SPARE:
                try:
                    await self.env.upload_file(folder.parent / "wheels" / wheel, "/tmp/bo_tro/" + wheel)
                except Exception:
                    break  # A convenience. The task can do without it.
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

    async def strips(self, shot, count):
        """One picture cut into overlapping horizontal bands, as wide as the model can use."""
        edges = {2: ((0, 560), (440, 1000)), 3: ((0, 420), (300, 720), (600, 1000)),
                 6: tuple((max(0, round(k * 1000 / 6) - 40), min(1000, round((k + 1) * 1000 / 6) + 40)) for k in range(6))}[count]
        name = "/tmp/doc/dai_" + shot["image"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        jobs = [[shot["path"], 1, [0, a, 1000, b], f"{name}_{count}_{n}.png", {2: 1800, 3: 2800, 6: 2000}[count]] for n, (a, b) in enumerate(edges)]
        result = await self.env.exec(shlex.join(["python3", "-c", _VIEW, json.dumps(jobs)]), timeout_sec=40)
        pictures = await load(self.env, [j[3] for j in jobs]) if not result.return_code else {}
        return [pictures[j[3]] for j in jobs if j[3] in pictures]

    async def transcribe(self, shots, twice=True, close=False):
        """[(title, text, path)] for pictures. The full text is stored in the container and in memory."""
        if not shots or not self.reader:
            return []
        found = await self.reader.read(shots, ["v-flash", "v-swift"], ["v-swift", "v-flash"] if twice and len(shots) <= 24 else None)
        papers = [s for s in shots if s["pages"] == 1 and s["path"].lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        if close and 0 < len(papers) <= 12 and PAPERS.search(self.task.text):
            try:
                found |= await self.reader.closer(papers, found, self.strips, bool(re.search(r"viết tay|chữ tay", self.task.text, re.I)))
            except (ValueError, TimeoutError, OSError):
                pass  # the first readings stay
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

    async def journal(self, info, names):
        """Every error line of the log files with its time in Vietnam, and the hours in which each name wrote anything."""
        folders = {str(PurePosixPath(n).parent) for n in names if re.search(r"\.(?:log|jsonl)(?:\.\d+)?(?:\.gz)?$", n)}
        if not folders:
            return
        root = min(folders, key=len)
        if any(not (f + "/").startswith(root + "/") for f in folders):
            return
        result = await self.env.exec(shlex.join(["python3", "-c", _JOURNAL, root]), timeout_sec=20)
        if not result.return_code and result.stdout.strip():
            key = self.memory.keep("Bảng lỗi trích từ nhật ký", result.stdout)
            info.append(f"{key} NHẬT KÝ đã đọc hết mọi tệp kể cả .gz bằng nhat_ky({root!r}), giờ đã đổi sang UTC+7, dòng lặp đã bỏ. KHÔNG cần zcat hay tự viết bộ đọc. "
                        "Tên là tên GỐC trong tệp, còn phải áp quy chế: ánh xạ tên, bàn giao, nhãn loại trừ, bảo trì, ngày báo cáo:\n" + clip(result.stdout, 9000))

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
        names = self.names = [f["path"] for f in docs["files"]]
        if names:
            listed = [f"{f['path']} {f['size']}" + (f" LỖI ĐỌC: {f['error']}" if f["error"] else "") for f in docs["files"]]
            info.append(f"TỆP ĐẦU VÀO: {len(names)}\n" + "\n".join(listed[:70]) + (f"\n… còn {len(listed) - 70} tệp" if len(listed) > 70 else ""))
        if docs["same"]:
            info.append("Các tệp trùng từng byte: " + "; ".join(" = ".join(group) for group in docs["same"][:20]))
        if any(n.lower().endswith((".xlsx", ".xlsm")) for n in names) or self.task.excel:
            await self.excel(info)
        try:
            await self.journal(info, names)
        except Exception:
            pass
        # The policies named in the instruction come before the other files.
        order = {path: i for i, path in enumerate(self.task.pdfs)}
        texts = sorted(docs["texts"].items(), key=lambda kv: order.get(kv[0], 99))
        blocks = []
        for path, text in texts:
            self.vocabulary.read(text, trusted=True)
            if path.lower().endswith((".csv", ".tsv", ".txt")) and (rows := table_of(text)):
                self.tables[path] = rows
            if len(texts) <= 40:
                self.memory.keep(path, text)
            blocks.append((path, text, "/tmp/doc/chu/" + path.strip("/").replace("/", "__") + ".txt"))
        if blocks:
            info.append(f"CHỮ TRÍCH TỪ {len(blocks)} TỆP (toàn văn mọi tệp ở /tmp/doc/chu/):\n" + fit(blocks[:120], 16000))
        self.visual = list(dict.fromkeys(s["path"] for s in shots))
        try:
            read = await self.transcribe(shots[:160], close=True)
        except Exception as exc:
            read = []
            info.append("Chưa đọc sẵn được ảnh: " + clip(sanitized(str(exc)), 200))
        self.rosters += rosters([*docs["texts"].values(), *(b[1] for b in read)])
        if read:
            info.append(f"CHỮ TRONG {len(read)} ẢNH VÀ PDF SCAN, đã đọc sẵn bằng mắt (toàn văn ở /tmp/doc/chu/). Chỗ nào ghi HAI LẦN ĐỌC KHÁC NHAU hoặc quyết định kết quả "
                        "thì kiểm tra lại bằng view_images có region:\n" + fit(read, 15000))
        if re.search(r"dữ liệu cá nhân", self.task.text, re.I) and re.search(r"CCCD|HO_CHIEU|\bSDT\b", self.task.text):
            await self.personal(info)
        if not self.task.origins:
            await self.missing(info, [*docs["texts"].values(), *(b[1] for b in read)])
        self.mail = letters_of(web["overview"]) if web else {}
        for made in (self.backups, self.remainder):
            await made(info, [*docs["texts"].items(), *((b[0], b[1]) for b in read)])
        if self.task.origins:
            code = _WEB.replace("@BASE@", self.task.landing or self.task.origins[0]).replace("@FORMS@", repr(json.dumps(web["forms"] if web else [], ensure_ascii=False)))
            made = await self.env.exec(shlex.join(["python3", "-c", "import sys; open('/tmp/web.py','w').write(sys.argv[1])", code]), timeout_sec=10)
            if not made.return_code:
                self.pythonpath = self.pythonpath or "export PYTHONPATH=/tmp\n"
                if "/tmp\n" not in self.pythonpath:
                    self.pythonpath = self.pythonpath.rstrip("\n") + ":/tmp\n"
                info.append("Trong python3 có sẵn: from web import rows, cards, record, doc, get, items, save, html. rows('m=ho-tro') trả mọi dòng của một danh sách dạng dict theo tên cột (trang có nhiều bảng cùng cột thì thêm khóa 'muc' = tiêu đề ngay trên bảng, vd tên kho); "
                            "cards('m=ho-tro') trả {mã: {nhãn: giá trị, 'bang': [dòng bảng], 'text': toàn văn}} của mọi hồ sơ đã tải; thêm moi=True để đọc lại sau khi ghi; "
                            "record('MÃ') trả [(url, nội dung)] của mọi trang chi tiết của mã, tự tải nếu chưa mở; cards('…', ma=['MÃ1','MÃ2']) tải đúng các hồ sơ đó; doc('tên tệp') trả chữ của tệp, ảnh, đính kèm; get(url) trả chữ của trang mới nhất hoặc JSON; save(url, tệp) tải đính kèm. Các hàm này tự gửi cookie; curl -b tệp thì KHÔNG, đừng dùng curl.")
        if web:
            for block in web["overview"]:
                self.vocabulary.read(block, trusted=True)
            blocks = [(b.split("\n", 1)[0].lstrip("# "), b.split("\n", 1)[-1], f"/tmp/web/muc_{i + 1}.txt") for i, b in enumerate(web["overview"])]
            info.append(f"ỨNG DỤNG WEB đã đọc sẵn {web['pages']} trang lúc bắt đầu (GET lại sau khi thay đổi):\n" + fit(blocks, 17000))
            if web["files"]:
                info.append("Đính kèm đã tải: " + ", ".join(web["files"].values())[:2500])
            actions = web["forms"] + web["calls"]
            self.forms = web["forms"]
            if actions and not self.task.readonly:
                info.append("THAO TÁC GHI của ứng dụng (gửi bằng submit_form, đúng tên trường, {mã} thay bằng mã thật, ô chọn gửi phần trước dấu =):\n" + clip("\n".join(actions), 6000))
        elif self.task.origins:
            info.append("Chưa đọc sẵn được ứng dụng. Dùng read_pages với " + (self.task.landing or self.task.origins[0]))
        return clip("\n".join(info), 52000), []

    async def missing(self, info, texts):
        """Say which optional files do not exist, so that nobody asks for approval of a change to them."""
        listed = await self.env.exec("find /app -path /app/output -prune -o -type f -printf '%f\\n' 2>/dev/null | head -5000", timeout_sec=10)
        names = (listed.stdout or "").split("\n")
        gone = absent(texts, names) if len(names) > 1 else []
        if gone:
            self.gone = gone
            info.insert(0, "MÁY ĐÃ KIỂM: văn bản có nhắc 'nếu có' nhưng tệp KHÔNG tồn tại trên máy: " + ", ".join(gone[:12]) + ". Vế về tệp đó không áp dụng: không tạo tệp, "
                        "và KHÔNG đòi thẩm quyền hay dấu tích cho tệp đó khi xét phiếu.")

    async def backups(self, info, texts):
        """Compute the state of a backup folder with packages in chains, so that the model does not write the chain rules again."""
        listed = next((p for p, t in texts if p.endswith("muc_luc.csv") and "goi_cha" in t[:300] and "sha256" in t[:300].lower()), None)
        moment = next((m[1] for _, t in [("", self.task.text), *texts] for m in [re.search(r"[Mm]ốc[^\n\d]{0,40}(\d{4}-\d\d-\d\d|\d\d?/\d\d?/\d{4})", t)] if m), None)
        if not listed or not moment:
            return
        marks = circulation([t for p, t in texts if p != listed])
        stopped = sorted(name for name, crossed in marks.items() if crossed)
        folder = str(PurePosixPath(listed).parent)
        code = ("import json,sys; from tien_ich import sao_luu; r=sao_luu(sys.argv[1],sys.argv[2],json.loads(sys.argv[3])); "
                "r['tep']={k: len(v) for k,v in r['tep'].items()}; print(json.dumps(r, ensure_ascii=False))")
        result = await self.env.exec(self.pythonpath + "cd /tmp && " + shlex.join(["python3", "-c", code, folder, moment, json.dumps(stopped)]), timeout_sec=30)
        if result.return_code or not (result.stdout or "").strip():
            self.broken.append("tính sao lưu: " + clip((result.stderr or result.stdout or "").strip()[-300:], 300))
            return
        unread = [name for name in json.loads(result.stdout)["chuoi"] if marks and name not in marks]
        info.append(f"TÍNH SẴN KHÔI PHỤC SAO LƯU bằng sao_luu({folder!r}, moc={moment!r}, dinh_chi={stopped}): đã so SHA-256 thật, chỉ dùng MỘT chuỗi từ bản TOAN_PHAN hợp lệ mới nhất. "
                    "Gói TOAN_PHAN vẫn dùng được khi gói GIA_TANG nối sau nó hỏng hay bị ✗: chỉ bỏ từ gói đó trở đi. KHÔNG viết lại phần chọn chuỗi và giải nén. "
                    "Việc còn lại: kiểm mốc và danh sách gói bị ✗ có khớp ảnh nhật ký không, xác định thư mục được phép, rồi xóa thư mục đích cũ và ghi mọi mục của sao_luu(...)['tep'] (bytes) thuộc thư mục đó.\n"
                    + (f"CHƯA đọc được dấu Lưu hành của {unread}: tìm trang nhật ký của gói đó, bị ✗ thì chạy lại sao_luu với dinh_chi mới.\n" if unread else "")
                    + clip(result.stdout.strip(), 5000))

    async def personal(self, info):
        """Scan the shared folders for personal data, so that the model judges a finished table instead of writing its own patterns."""
        roots = sorted({m.rstrip("/") for m in re.findall(r"/app/(?!output|files)[\w.-]+/?", self.task.text) if "." not in m.rsplit("/", 1)[-1]})[:3]
        for root in roots:
            result = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", _SCAN, root]), timeout_sec=40)
            if result.return_code:
                self.broken.append("quét dữ liệu cá nhân: " + clip((result.stderr or result.stdout or "").strip()[-300:], 300))
            if not result.return_code and (result.stdout or "").strip():
                info.append(f"QUÉT SẴN DỮ LIỆU CÁ NHÂN trong {root} bằng du_lieu_ca_nhan('{root}') theo định dạng, giá trị miễn trừ trong /app/files, nhãn mã số thuế, dấu ✓ ✗, gạch và từ điển mã có hiệu lực. "
                            "KHÔNG viết lại phần quét. Việc còn lại: so bảng với quy chế (loại nào, ngoại lệ nào khác), nhìn lại bằng view_images đúng các tệp ghi 'nhìn lại' hay 'kiểm tra lại', rồi MỘT script gọi hàm đó, "
                            "sửa các tệp cần sửa, xóa thư mục đầu ra cũ và ghi lại TẤT CẢ đầu ra từ cùng một biến để báo cáo và tệp sao chép luôn khớp nhau.\n" + clip(result.stdout, 12000))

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
                rules = []
                try:
                    caption, images = await screen(self.env, self.task.desktop, [{"type": "scan", **middle}])
                    # Links say "quy_che.pdf" or "Quy chế (PDF)". The search does not mind capitals.
                    caption, rules = await screen(self.env, self.task.desktop, [{"type": "open", "text": "pdf"}, {"type": "scan", **middle}, {"type": "key", "keys": ["ctrl", "1"]}])
                except (ValueError, TimeoutError):
                    pass
                caption = ("Đã chụp sẵn: trọn trang đang mở từ đầu đến cuối, rồi tệp PDF có liên kết trên trang (nếu có), ảnh CUỐI là màn hình hiện tại. "
                           "Ghi note mọi quy tắc và danh sách đọc được vì ảnh chỉ hiện ở lượt này.")
                if self.reader and (rules or len(images) > 1):
                    # Pictures leave the history after a turn, the rules must stay readable to the end. A long list must not use up the answer.
                    text = "\n\n".join(t for t in await asyncio.gather(*(self.reader.copy(part) for part in (rules[:-1][:6], images[:8]) if part)) if t)
                    if text:
                        self.vocabulary.read(text, trusted=True)
                        if re.search(r"chờ (?:duyệt|xử lý|xét)", self.task.text, re.I):
                            self.waiting, self.done = settled_before(states(text))
                        if self.done:
                            info.append(f"MÁY ĐỌC DANH SÁCH: đang chờ xử lý (gồm cả bộ phận khác): {', '.join(self.waiting[:30])}. {len(self.done)} hồ sơ còn lại trên trang này đã duyệt hoặc từ chối TỪ TRƯỚC khi bạn bắt đầu, "
                                        "không phải do bạn làm: KHÔNG đổi trạng thái của chúng, không ghi vào báo cáo. Bạn CHƯA duyệt hồ sơ nào.")
                        info.append("CHÉP SẴN các ảnh lúc đầu (NGUYÊN VĂN quy chế rồi tới danh sách, dùng lại mọi lượt, KHÔNG mở lại quy chế nếu nó đã có ở đây; mã khó đọc thì nhìn ảnh):\n" + clip(pending_only(text, self.task.text), 9000))
                images = [*images, *rules]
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

    def time_left(self):
        return self.deadline - asyncio.get_running_loop().time()

    def untimely(self, actions):
        """Why this batch should not write yet: records that were settled before, or whose papers nobody has opened. Said once for each set."""
        press = lambda text: bool(re.match(r"\W*(?:duyệt|từ chối|không duyệt|lưu|gửi|xác nhận)\b", text, re.I)) and len(text.split()) <= 2
        old = touched(actions, self.done, press)
        unread = []
        if re.search(r"chứng từ|con dấu|chữ ký|đính kèm", self.task.text, re.I):
            unread = [c for c in touched([a for a in actions if a["type"] in ("set", "decide")], self.waiting, press) if c not in self.opened]
        reason = ""
        if old and (key := "cũ " + " ".join(sorted(old))) not in self.warned:
            self.warned.add(key)
            reason = (f"{', '.join(old[:10])} đã duyệt hoặc từ chối TỪ TRƯỚC khi bạn bắt đầu (theo danh sách chụp lúc đầu), không phải hồ sơ đang chờ. Đổi trạng thái của chúng là thao tác thừa, làm hỏng cả bài. "
                      f"Chỉ xử lý hồ sơ đang chờ thuộc phạm vi đề, trong số: {', '.join(self.waiting[:20])}.")
        elif unread and (key := "chưa mở " + " ".join(sorted(unread))) not in self.warned:
            self.warned.add(key)
            reason = f"Chưa mở {', '.join(unread[:10])} để nhìn chứng từ mà đề yêu cầu xem. visit các mã đó trong một lượt, nhìn từng ô chữ ký và con dấu, rồi mới điền quyết định."
        for action in actions:
            if not reason and action["type"] in ("open", "visit"):
                self.opened |= {str(t).strip() for t in [action.get("text"), *action.get("points", [])] if isinstance(t, str)}
        return reason

    def untouched(self):
        """The instruction asks for work on the web application but nothing was sent. Reported once."""
        if not self.task.acts or self.operations or self.reminded:
            return False
        self.reminded = True
        return True

    def unanswered(self):
        """The instruction asks for reply letters and none was sent. Reported once."""
        asked = re.search(r"(?:gửi|trả lời)[^.\n]{0,40}(?:thư|email)|thư trả lời", self.task.text, re.I)
        if not asked or not self.task.acts or self.replied or self.letters:
            return False
        self.letters = True
        return True

    def unequal(self, requests):
        """Reason to hold a batch whose order lines do not add up to any total stated in the letters, "" when they do. Said once for each order."""
        sums, stated = dict(self.sums), set(self.stated)
        for request in requests:
            try:
                fields = json.loads(request["fields_json"], strict=False)
                stated |= stated_totals(fields)
                if order_lines(fields):
                    sums[request["url"]] = sums.get(request["url"], 0) + order_lines(fields)
            except (ValueError, AttributeError):
                continue
        wrong = {url: total for url, total in sums.items() if total not in stated and url not in self.warned} if stated else {}
        self.warned.update(wrong)
        if not wrong:
            return ""
        return ("Chưa gửi thao tác nào trong lô này. Đơn hàng và thư không khớp nhau: " + "; ".join(f"{url} cộng các dòng số lượng × đơn giá = {total:,} đ" for url, total in wrong.items())
            + ", trong khi thư ghi tổng " + ", ".join(f"{n:,} đ" for n in sorted(stated)) + ". Một bên đã gõ sai số: so lại từng số lượng và đơn giá với kết quả script đã tính, "
            "sửa rồi gửi lại cả lô. Dùng biến của script để sinh tệp JSON, không gõ tay số.")

    def repeated(self, requests):
        """{position: reason} of letters to one person that answer different letters while the instruction wants only the newest answered. Held once."""
        if not re.search(r"thư[^.;\n]{0,40}mới nhất", self.task.text, re.I):
            return {}
        groups = {}
        for index, request in enumerate(requests):
            try:
                fields = json.loads(request["fields_json"], strict=False)
                code = reply_code(fields)
            except (ValueError, AttributeError):
                continue
            to = recipient(fields)
            if code and to:
                groups.setdefault(to, []).append((index, code))
        out = {}
        for to, letters in groups.items():
            codes = {code for _, code in letters} | self.answered.get(to, set())
            if len(codes) > 1 and to not in self.warned:
                self.warned.add(to)
                done = self.answered.get(to)
                out |= {index: f"{to} đang được trả lời nhiều thư ({', '.join(sorted(codes))}" + (f", đã gửi {', '.join(sorted(done))}" if done else "") + ") mà đề bảo trả lời theo thư MỚI NHẤT"
                        for index, code in letters if not done or code not in done}
        return out

    def forgotten(self, requests):
        """{letter: (sender, text)} of that day from outside whose sender gets no answer in this batch, though the instruction wants every one of a kind answered."""
        if not re.search(r"(?:mỗi|từng|tất cả|các) (?:khách|thư)\b(?! trả lời)", self.task.text, re.I):
            return {}
        senders, codes = set(self.answered), set()
        for request in requests:
            try:
                fields = json.loads(request["fields_json"], strict=False)
                code = reply_code(fields)
            except (ValueError, AttributeError):
                continue
            if code:
                codes.add(code)
                senders.add(recipient(fields))
        if not codes:
            return {}
        day = day_of(self.task.text)
        return {code: (sender, text) for code, (sender, receiver, text) in self.mail.items()
                   if sender.split("@")[1] != receiver.split("@")[1] and sender not in senders and code not in codes | self.passed and (not day or day in text or not re.search(r"\d{4}-\d\d-\d\d", text))}

    def left_out(self, requests):
        """What to say about forgotten letters. Said once."""
        missing = self.forgotten(requests)
        self.passed.update(missing)
        if not missing or len(missing) > 8:
            return ""
        return ("Lô này không trả lời các thư sau. Đọc lại TỪNG thư theo đề: thư đặt hàng, xin xử lý có thể viết ngay trong thân thư, không cần tệp đính kèm. "
                "Thư thuộc diện đề yêu cầu thì làm đủ mọi việc cho nó, thư không thuộc diện thì bỏ qua đúng như đang làm:\n"
                + "\n".join(f"- {code} từ {sender}: {clip(text, 700)}" for code, (sender, text) in missing.items()))

    async def remainder(self, info, texts):
        """Quantities still to deliver of an order with an appendix, computed with the tested function."""
        texts = dict(texts)
        books, day = [p for p in dict.fromkeys([*self.task.inputs, *self.names]) if p.lower().endswith(".xlsx")][:4], day_of(self.task.text)
        for path, text in texts.items():
            if "so_luong_chot" not in text[:200] or not path.lower().endswith(".csv") or not books or not day:
                continue
            letter = next(((code, body) for code, (_, _, body) in self.mail.items() if PurePosixPath(path).name in body), None)
            number = re.search(r"\b(DDH[\w-]*\d)\b", letter[1]) if letter else None
            order = next((t for p, t in texts.items() if number and PurePosixPath(p).stem == number[1]), "")
            items = ordered(order)
            if not items:
                continue
            code = "import sys,json; from tien_ich import con_giao; con_giao(json.loads(sys.argv[1]), *sys.argv[2:])"
            for book in books:
                # Only one of the workbooks holds the list of deliveries.
                result = await self.env.exec(self.pythonpath + "cd /tmp && " + shlex.join(["python3", "-c", code, json.dumps(items), number[1], path, book, day]), timeout_sec=20)
                if not result.return_code:
                    break
            if result.return_code or "CÒN GIAO:" not in (result.stdout or ""):
                self.broken.append("tính phần còn giao: " + clip((result.stderr or result.stdout or "").strip()[-300:], 300))
                continue
            self.ledger = True
            info.append(f"TÍNH SẴN PHẦN CÒN GIAO của {number[1]} (thư {letter[0]}) bằng con_giao({items}, {number[1]!r}, {path!r}, {book!r}, {day!r}), đối chiếu với quy chế rồi DÙNG LUÔN, không tự viết lại:\n"
                        + clip(result.stdout.strip(), 2500) + f"\nThư {letter[0]} thay cho thư đặt {number[1]} trước đó của cùng khách: lập đúng MỘT đơn theo số CÒN GIAO, không lập đơn theo số gốc, và chỉ trả lời thư {letter[0]}."
                        + (f" Dòng ✗ trên đơn là dòng khách KHÔNG đặt ({', '.join(crossed)}): không lập, và cũng không phải hàng khách đặt mà bị từ chối." if (crossed := struck(order)) else ""))

    async def unwanted(self, requests):
        """{position: reason} of the reply letters that the instruction does not ask for. A letter that is sent again gets a second vote on its own, and that vote decides:
        in every run so far the one who argued against the first vote was wrong."""
        replies = {}
        for index, request in enumerate(requests):
            try:
                fields = json.loads(request["fields_json"], strict=False)
                code = reply_code(fields)
            except (ValueError, AttributeError):
                continue
            if code in self.told:
                self.told.discard(code)
                try:
                    self.closed |= await self.reader.sorted_letters(self.task.text, {code: self.held_letters[code]})
                except Exception:
                    pass
            if code and (code not in self.judged or code in self.refused or code in self.closed):
                replies[index] = code
        codes = [c for c in dict.fromkeys(replies.values()) if c not in self.judged][:14]
        self.judged.update(replies.values())
        if codes and self.reader and self.pythonpath:
            await self.sort_out(codes)
        return {index: self.refused.get(code) or "ĐÃ XÉT LẠI LẦN HAI, vẫn không thuộc diện trả lời, " + self.closed[code] + ". Bỏ hẳn thư này, đừng gửi nữa, làm tiếp việc còn lại"
                for index, code in replies.items() if code in self.refused or code in self.closed}

    def stale(self, requests):
        """Answers that are filed under an older letter of the person. Said once for each letter."""
        found = []
        for request in requests:
            try:
                code = reply_code(json.loads(request["fields_json"], strict=False))
            except (ValueError, AttributeError):
                continue
            newest = outdated(self.task.text, self.mail, code, self.passed) if code else ""
            if newest and ("thư cũ", code) not in self.warned:
                self.warned.add(("thư cũ", code))
                found.append(f"{code} không phải thư mới nhất của {self.mail[code][0]}, còn {newest} gửi sau: {clip(self.mail[newest][2], 400)}")
        return "Đề bảo trả lời theo mã thư MỚI NHẤT. " + "; ".join(found) + ". Xem lại mã thư được trả lời, dù thư mới chỉ nhắc tới việc của thư cũ." if found else ""

    async def triage(self, requests):
        """Before any remark about letters: have the ones in question sorted, so that no remark asks for an answer the instruction does not want."""
        codes = []
        for request in requests:
            try:
                codes.append(reply_code(json.loads(request["fields_json"], strict=False)))
            except (ValueError, AttributeError):
                continue
        codes = [c for c in codes if c]
        if codes and self.reader and self.pythonpath and self.time_left() > 120:
            codes = [c for c in dict.fromkeys([*codes, *self.forgotten(requests)]) if c not in self.judged][:14]
            self.judged.update(codes)
            if codes:
                await self.sort_out(codes)

    async def sort_out(self, codes):
        """Remember which of these letters the instruction gives no answer to. No later check may then ask for an answer to them."""
        try:
            read = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c",
                "import json,sys; from web import record; print(json.dumps({c: str([x[1] for x in record(c)][:1])[:1500] for c in sys.argv[1:]}, ensure_ascii=False))", *codes]), timeout_sec=15)
            letters = {c: t for c, t in json.loads(read.stdout.strip().rsplit("\n", 1)[-1]).items() if len(t) > 10}
            reasons = await self.reader.sorted_letters(self.task.text, letters) if letters else {}
        except Exception:
            return  # Without a verdict the letters are sent as decided.
        self.refused.update(reasons)
        self.held_letters.update((code, letters[code]) for code in reasons)
        self.passed.update(reasons)
        self.warned.update(("thân thư", code) for code in reasons)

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

    async def contradicted(self, faults):
        """Look up in the full texts whatever an objection says does not exist. The lines found go along with the objection."""
        claims = [(f, denied(str(f.get("bang_chung")) + ". " + str(f.get("gia_tri_dung")))) for f in faults]
        names = list(dict.fromkeys(n for _, found in claims for n in found))[:12]
        if not names:
            return
        try:
            result = await self.env.exec("python3 -I -c " + shlex.quote(LOOKUP) + " " + shlex.quote(json.dumps(names, ensure_ascii=False)), timeout_sec=15)
            lines = json.loads(result.stdout or "{}")
        except (ValueError, TimeoutError, OSError):
            return
        for fault, found in claims:
            # Only the documents this objection names. The same code in another document proves nothing.
            seen = [line for n in found for line in lines.get(n, []) if line.split(": ")[0].lower() in str(fault.get("bang_chung")).lower()][:5]
            if seen:
                fault["tim_thay"] = " // ".join(seen)

    async def restore_output(self, exact=False):
        """A review that did not end leaves half-made changes. Go back to the checked copy. exact: also drop files that were added since."""
        drop = "find /app/output -mindepth 1 -delete; " if exact else ""
        await self.env.exec("[ -d /tmp/ban_chot ] && { diff -r /tmp/ban_chot /app/output >/dev/null 2>&1 || { " + drop + "cp -a /tmp/ban_chot/. /app/output/; }; }", timeout_sec=10)

    async def outcome(self, submission=None):
        """What the auditor has to judge: operations, reports and the list of files made."""
        parts = []
        if submission is not None:
            requests = submission.get("requests") or []
            if submission.get("file"):
                read = await self.env.exec(shlex.join(["cat", submission["file"]]), timeout_sec=8)
                requests = read.stdout
            parts.append("Lần gửi đầu tiên (có thể chỉ là một thao tác thử, bảng quyết định đầy đủ nằm trong ghi chú của người làm):\n" + clip(requests if isinstance(requests, str) else json.dumps(requests, ensure_ascii=False), 9000))
        if self.log:
            parts.append("Thao tác ĐÃ GỬI lên ứng dụng:\n" + clip("\n".join(self.log), 9000))
        elif submission is None and self.task.acts:
            parts.append("CHƯA gửi thao tác nào lên ứng dụng.")
        written = await self.written()
        if written:
            parts.append(written)
        if self.gone:
            parts.append(f"MÁY ĐÃ KIỂM: {', '.join(self.gone[:8])} KHÔNG tồn tại, vế 'nếu có' về tệp đó không áp dụng. Chỉ các tệp có thật và thật sự bị sửa mới cần thẩm quyền.")
        listed = await self.env.exec("cd /app/output 2>/dev/null && find . -type f | sort | head -80", timeout_sec=8)
        if (listed.stdout or "").strip():
            parts.append("Các tệp trong /app/output:\n" + listed.stdout)
        return "\n\n".join(parts) or "(chưa có gì)"

    async def drafted(self):
        """True once every named report exists, in any state."""
        command = " && ".join(shlex.join(["test", "-s", path]) for path in self.task.files)
        return not (await self.env.exec(command, timeout_sec=8)).return_code

    def shapes(self, text):
        """What is wrong with the labelled lines in this letter, said once for each line."""
        wrong = [w for w in misshapen(self.task.text, text) if w not in self.shaped]
        self.shaped.update(wrong)
        return "Dòng nhãn sai mẫu của đề: " + "; ".join(wrong) + ". Chỉ ghi đúng phần trong <...>, không thêm lý do hay chú thích, rồi làm lại." if wrong else ""

    async def batch(self, args):
        """The requests of one submit_form call, given directly or in a file, with form addresses put right. ValueError when they have no usable shape."""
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
        for request in requests:
            try:
                moved = rehome(self.forms, self.absolute(request["url"]), json.loads(request["fields_json"], strict=False))
            except (ValueError, AttributeError, TypeError, KeyError):
                moved = None
            if moved:
                # The page of a form is not where the form posts to. The recorded form says both.
                request["url"], request["fields_json"] = moved[0], json.dumps(moved[1], ensure_ascii=False)
        return requests

    async def holding(self, requests):
        """(reasons to hold the whole batch, remarks). A reason found after the first request would come too late, records cannot be undone.
        Close to the time limit a possible omission does not stop work that is right: nothing sent is worth nothing."""
        await self.triage(requests)
        again = self.repeated(requests)
        firm = [self.stale(requests), "; ".join(dict.fromkeys(again.values())) + ". Xem giờ của các thư đó. Mỗi người chỉ nhận MỘT thư, trả lời thư mới nhất; đơn hay việc của thư cũ đã bị thư mới thay thì cũng không làm. "
                "Người đã có thư trả lời đúng rồi thì thôi." if again else "", self.unequal(requests), *await self.guarded(requests)]
        bare = {c: t for c, t in ({} if self.log else reply_only(self.task.text, self.mail, requests)).items() if ("thân thư", c) not in self.warned}
        self.warned.update(("thân thư", c) for c in bare)
        soft = [self.left_out(requests), await self.incomplete(), "Lô tạo ít bản ghi hơn số thư trả lời. Đề nói yêu cầu có thể nằm ngay trong THÂN THƯ, nên 'không có tệp đơn' không phải lý do để không tạo. "
                "Đọc lại các thư không đính kèm mà lô chỉ trả lời, thư nêu mặt hàng và số lượng muốn mua, muốn làm thì tạo luôn bản ghi, thư chỉ hỏi thì thôi:\n" + "\n".join(f"- {c}: {clip(t, 700)}" for c, t in list(bare.items())[:6]) if bare else ""]
        firm, soft = [r for r in firm if r], [r for r in soft if r]
        return (firm, soft) if self.time_left() < 75 else (firm + soft, [])

    @staticmethod
    def refusal(reasons):
        return "CHƯA GỬI thao tác nào trong lô này.\n" + "\n\n".join(reasons) + "\nSửa lô cho đúng rồi gọi lại submit_form với đủ mọi thao tác."

    async def objections(self, args):
        """What the harness itself finds wrong with a batch, "" when nothing. Free, so it comes before the auditor. Problems of shape are left to the call itself."""
        try:
            reasons, _ = await self.holding(await self.batch(dict(args)))
        except (ValueError, TypeError, KeyError, AttributeError, TimeoutError, OSError, RuntimeError):
            return ""
        return self.refusal(reasons) if reasons else ""

    async def guarded(self, requests):
        try:
            return await self.unfit(requests)
        except (TypeError, ValueError, AttributeError, KeyError, RuntimeError, OSError) as exc:
            self.broken.append("đối chiếu form: " + clip(str(exc), 200))
            return []

    async def unfit(self, requests):
        """Reasons to hold a batch: fields that the form does not have, goods beyond what an order still expects. Each is said once."""
        reasons, strange, asked, where = [], {}, {}, {}
        for request in requests:
            try:
                fields = json.loads(request["fields_json"], strict=False)
                url = self.absolute(request["url"])
                for name, known in stray_fields(self.forms, url, fields).items():
                    if (urlsplit(url).path, name) not in self.warned:
                        strange.setdefault(name, (urlsplit(url).path, known))
                booked = received(url, fields)
                if booked and booked[0] not in self.warned:
                    asked[booked[0]], where[booked[0]] = booked[2], booked[1]
            except (ValueError, AttributeError, TypeError, KeyError):
                continue
        if strange:
            self.warned.update((path, name) for name, (path, _) in strange.items())
            reasons.append("Form KHÔNG có trường: " + "; ".join(f"{name}" + (f" (form còn thiếu: {', '.join(known[:8])})" if known else "") for name, (_, known) in list(strange.items())[:6])
                           + ". Máy chủ lặng lẽ bỏ trường lạ mà vẫn báo đã lưu, bản ghi sẽ TRỐNG chỗ đó. Chép đúng nguyên tên trường trong THAO TÁC GHI, kể cả phần ngoặc vuông.")
        twice = {k: v for k, v in split_lines(requests).items() if ("tách", *k) not in self.warned}
        self.warned.update(("tách", *k) for k in twice)
        if twice:
            reasons.append("Cùng một mã gửi nhiều lần vào cùng một bản ghi: " + "; ".join(f"{', '.join(codes)} ở {urlsplit(url).path}: " + " và ".join(", ".join(f"{k}={n}" for k, n in row.items()) for row in rows) for (url, codes), rows in list(twice.items())[:6])
                           + ". Ứng dụng thường chỉ nhận MỘT dòng cho mỗi mã, dòng đầu đã lưu thì không sửa được. Các phần này phải gộp thì cộng thành một thao tác. Thật sự là các dòng riêng thì gửi lại y như cũ.")
        pairs = code_pairs(requests)
        if pairs:
            result = await self.env.exec(shlex.join(["python3", "-c", GRID, json.dumps(pairs)]), timeout_sec=15)
            try:
                holes = [h for h in json.loads(result.stdout.strip().rsplit("\n", 1)[-1]) if ("trống", h[0], h[1]) not in self.warned]
            except (ValueError, AttributeError, TypeError):
                holes = []
            self.warned.update(("trống", h[0], h[1]) for h in holes)
            if holes:
                reasons.append("Ứng dụng KHÔNG có dòng nào ghép hai mã này: " + "; ".join(f"{a} với {b} ở trang {path}" + (f" ({b} chỉ có ở {', '.join(at)})" if at else "") for a, b, path, at, _ in holes[:8])
                               + ". Không có dòng KHÁC với có dòng mà số lượng bằng 0, đừng tự coi là 0. Đọc lại quy chế xem trường hợp không có dòng thì xử lý thế nào (thường là loại ra và báo mã lý do), "
                                 "sửa cả lô thao tác lẫn tệp kết quả. Quy chế cho phép tạo mới thì gửi lại y như cũ.")
        if asked and self.pythonpath:
            result = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", LEFT, json.dumps(where)]), timeout_sec=15)
            try:
                over = surplus(asked, json.loads(result.stdout.strip().rsplit("\n", 1)[-1]))
            except (ValueError, AttributeError, TypeError):
                over = {}
            self.warned.update(over)
            if over:
                reasons.append("Nhập QUÁ số còn phải giao: " + "; ".join(f"{code} {text}" for code, text in over.items())
                               + ". Đọc lại quy trình: thường chỉ nhập tối đa phần còn phải giao, phần dư ghi vào báo cáo chênh lệch chứ không nhập. Quy trình cho nhập dư thì gửi lại y như cũ.")
        return reasons

    async def leftovers(self, words):
        """Text for the model, "" when nothing is left. A check that breaks must never keep a finished task from ending."""
        try:
            return await self.contradictions(words)
        except (TypeError, ValueError, AttributeError, KeyError, RuntimeError, OSError) as exc:
            self.broken.append("đối chiếu cuối: " + clip(str(exc), 200))
            return ""

    async def incomplete(self):
        """Kinds of a list in the policies that the saved report passes over in silence, each said once."""
        reports = [p for p in self.task.files if p.lower().endswith(".json")]
        if not reports or not self.rosters:
            return ""
        text = (await self.env.exec(shlex.join(["cat", *reports[:1]]) + " 2>/dev/null", timeout_sec=8)).stdout or ""
        missing = [c for c in lacking(text, self.rosters) if ("thiếu", c) not in self.warned]
        self.warned.update(("thiếu", c) for c in missing)
        return (f"Quy định liệt kê cả {', '.join(missing[:8])} cùng bảng với các mã đã có trong báo cáo, mà báo cáo không nhắc tới. Mỗi mục của danh mục phải có kết luận: xét lại từng mục đó "
                "(có bản trùng thì vẫn dùng một bản), cập nhật tệp kết quả, thư và số đếm. Thật sự ngoài phạm vi thì giữ nguyên.") if missing else ""

    async def contradictions(self, words):
        """What the finished work still contradicts, each said once: records called done without any request, codes left out of the report, blank keys, schedules."""
        found = []
        reports = [p for p in self.task.files if p.lower().endswith(".json")]
        report = (await self.env.exec(shlex.join(["cat", *reports]) + " 2>/dev/null", timeout_sec=8)).stdout or "" if reports else ""
        claims = claimed(report) if self.task.acts and "DONE" in self.task.text and re.search(r"DONE`?\W{0,4}đã", self.task.text) else []
        if claims and self.pythonpath:
            read = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c",
                "import json,sys; from web import record; print(json.dumps({c: str([x[1] for x in record(c)][:1])[:4000] for c in sys.argv[1:]}, ensure_ascii=False))", *claims[:20]]), timeout_sec=20)
            try:
                missing = undone(claims, json.loads(read.stdout.strip().rsplit("\n", 1)[-1]), self.log)
            except (ValueError, AttributeError, TypeError):
                missing = {}
            if missing:
                found.append("Báo cáo ghi DONE nhưng CHƯA có thao tác nào gửi lên cho: " + "; ".join(f"{k} (liên quan {', '.join(v[:3])})" for k, v in missing.items())
                             + ". Đóng yêu cầu không phải là làm yêu cầu. Gửi ngay thao tác còn thiếu bằng submit_form rồi xem lại bản ghi.")
        gap = await self.incomplete()
        if gap:
            found.append(gap)
        dropped = forgotten(report, words) if report else []
        if dropped:
            found.append("Lời kết có nhắc trường hợp ngoại lệ nhưng tệp kết quả không có: " + ", ".join(dropped[:8]) + ". Nếu quy chế có mã lý do cho trường hợp đó thì nó PHẢI nằm trong danh sách kèm mã. Ngoài phạm vi thật thì gọi finish lại.")
        for key, (prefix, *codes) in (misfiled(report, self.task.text) if len(reports) == 1 else {}).items():
            found.append(f"Danh sách {key}: mẫu trong đề ghi mã dạng {prefix}..., tệp kết quả lại có {', '.join(codes[:6])}. Đề không yêu cầu liệt kê loại mã đó ở đây thì chỉ xóa mã khỏi danh sách trong báo cáo. "
                         "GIỮ NGUYÊN mọi tệp đã sửa theo các mã đó, KHÔNG hoàn tác về giá trị gốc.")
        if self.gone and re.search(r"từ chối|tu_choi|refus|reject", report + words, re.I):
            found.append(f"Có mục bị từ chối, và quy chế nhắc {', '.join(self.gone[:6])} với điều kiện 'nếu có' trong khi máy KHÔNG có tệp này. Xem lại TỪNG mục bị từ chối: liệt kê đúng các tệp CÓ THẬT "
                         "mà mục đó làm thay đổi, rồi chỉ xét quyền trên các tệp ấy. Đủ quyền thì chuyển sang áp dụng, sửa cả tệp đầu ra lẫn báo cáo. Mục bị từ chối vì lý do khác thì giữ.")
        outputs = [*self.task.files, *self.task.folders]
        if outputs and not self.task.desktop:
            odd = await self.env.exec(self.pythonpath + shlex.join(["python3", "-c", ODD, json.dumps(outputs)]), timeout_sec=25)
            found += [line[2:] for line in (odd.stdout or "").splitlines() if line.startswith("@@")][:6]
            changed = {line[2:] for line in (odd.stdout or "").splitlines() if line.startswith("@=")}
            if back := sorted(self.edited - changed):
                found.append(f"Lần gọi finish trước {', '.join(back[:8])} đã được sửa khác bản gốc, bây giờ lại y hệt bản gốc. Chỉ đúng khi phiếu làm căn cứ sửa thật sự không hợp lệ. "
                             "Bỏ một mã khỏi báo cáo không phải là lý do hoàn tác: quy chế hay phiếu bổ sung bảo cập nhật thì sửa lại các tệp đó.")
            self.edited |= changed
        fresh = [line for line in found if line not in self.warned]
        self.warned.update(fresh)
        return "\n".join("- " + line for line in fresh)

    def trace(self, actions):
        """Which menu entry led to the records of each prefix, from the actions that were carried out."""
        for action in actions:
            named = [action["text"]] if action["type"] in ("open", "decide") and isinstance(action.get("text"), str) else [p for p in action.get("points", []) if isinstance(p, str)] if action["type"] == "visit" else []
            for text in named:
                code = _RECORD.fullmatch(text.strip())
                if code and self.menu:
                    self.lists[code[1]] = self.menu
                elif action["type"] == "open" and not code and not _BUTTON.match(text.strip()):
                    self.menu = text

    async def reopen(self, actions, text, images):
        """The tab with the list of a record is gone: open its menu entry again and carry on with the action that failed."""
        failed = re.search(r"Action (\d+) failed: (?:\S+: không tab nào đang hiện mã này|không thấy chữ)", text)
        index = int(failed[1]) - 1 if failed else len(actions)
        self.trace(actions[:index])
        code = _RECORD.fullmatch(actions[index]["text"].strip()) if index < len(actions) and actions[index]["type"] in ("open", "decide") else None
        menu = self.lists.get(code[1]) if code else None
        if not menu or self.time_left() < 40:
            return text, images
        more, extra = await screen(self.env, self.task.desktop, [{"type": "open", "text": menu}, *actions[index:]])
        if "Action 1 failed" in more or "Action 2 failed" in more and "không thấy chữ" in more:
            return text, images
        self.trace(actions[index:] if "failed" not in more else actions[index:index + 1])
        more = re.sub(r"Action (\d+) failed", lambda m: f"Action {int(m[1]) - 1 + index} failed", more)
        more = re.sub(r"sau (\d+) thao tác, các thao tác từ số (\d+)", lambda m: f"sau {int(m[1]) - 1 + index} thao tác, các thao tác từ số {int(m[2]) - 1 + index}", more)
        kept = [line for line in text.splitlines() if "trang đã nhận" in line]
        return "\n".join([*kept, f"Tab danh sách của {code[0]} đã đóng, máy đã mở lại mục {menu!r} rồi làm tiếp từ thao tác số {index + 1}.", more]), images[:-1] + extra

    def misaddressed(self, text):
        """A mail to a mistyped address cannot be called back. Asked once, a repeated address is a decision."""
        wrong = {a: b for a, b in self.vocabulary.misaddressed(text).items() if a not in self.doubted}
        self.doubted.update(wrong)
        return ("Địa chỉ thư sắp ghi khác bản đã đọc: " + "; ".join(f"sắp ghi {a}, đã đọc {b}" for a, b in wrong.items())
                + ". Một trong hai sai chính tả. Nhìn lại địa chỉ người gửi trên trang, chép đúng từng chữ, rồi gửi lại đủ các thao tác này.") if wrong else ""

    async def submit(self, operation, url, fields_json):
        url = self.absolute(url)
        parsed = urlsplit(url)
        if f"{parsed.scheme}://{parsed.netloc}" not in self.task.origins:
            raise ValueError("URL ngoài ứng dụng trong đề.")
        fields = json.loads(fields_json, strict=False)  # A letter typed with real line breaks is still a letter.
        if not isinstance(fields, dict):
            raise ValueError("fields_json phải là một object.")
        wrong = {c: n for c, n in self.vocabulary.misspelled(fields_json).items() if c not in self.doubted}
        if wrong:
            # Saved codes cannot be corrected. Ask once, then trust a repeated decision.
            self.doubted.update(wrong)
            raise ValueError("Chưa gửi. Mã không có trong tài liệu đã đọc: " + ", ".join(f"{c} (gần giống {n})" for c, n in wrong.items())
                             + ". Sửa theo văn bản gốc rồi gửi lại.")
        astray = self.misaddressed(json.dumps(fields, ensure_ascii=False))
        if astray:
            raise ValueError("Chưa gửi. " + astray)
        reply = reply_code(fields)
        if reply and reply not in self.labelled:
            missing = absent_labels(self.task.text, fields)
            if missing:
                self.labelled.add(reply)  # Said once, a second attempt is a decision.
                raise ValueError("Chưa gửi. Thân thư thiếu dòng nhãn đề yêu cầu, hoặc viết sai dấu tiếng Việt: " + "; ".join(missing) + ". Chép đúng từng chữ có dấu, mỗi nhãn một dòng, rồi gửi lại.")
        wrong = self.shapes("\n".join(v for v in fields.values() if isinstance(v, str)))
        if wrong:
            raise ValueError("Chưa gửi. " + wrong)
        key = ("reply", parsed.netloc, reply) if reply else (url, json.dumps(fields, sort_keys=True))
        if not reply:
            words = {k: v for k, v in fields.items() if not re.search(r"note|ghi_?chu|dien_?giai|mo_?ta|comment|remark|noi_?dung", k, re.I)}
            again = self.same.get((url, json.dumps(words, sort_keys=True))) if words != fields and words else None
            if (again in self.operations or key in self.sent) and self.redo and words:
                self.redo -= 1  # The record was cancelled in between, making it again is meant.
                self.sent.pop(key, None)
            elif again and again in self.operations:
                raise Already(f"Thao tác này trùng với '{again}' đã gửi thành công, chỉ khác phần ghi chú. Gửi nữa sẽ tạo bản ghi thứ hai. Không gửi, đọc lại trạng thái bằng GET.", (url, json.dumps(words, sort_keys=True)))
        if key in self.sent:
            text = "Đã thử gửi đúng thao tác này. Không gửi lại, đọc trạng thái bằng GET. " + self.sent[key]
            raise Already(text, key) if re.match(r"^[23]\d\d\b", self.sent[key]) else ValueError(text)
        if operation in self.operations:
            # The same label for another record, e.g. "duyet" for every slip, is a different action.
            operation = clip(f"{operation} {fields_json}", 160) + f" #{len(self.operations)}"
        self.operations[operation] = self.sent[key] = "Chưa rõ kết quả, kiểm tra lại bằng GET."
        result = await self.env.exec(shlex.join(["python3", "-c", _POST, url, fields_json]), timeout_sec=20)
        shown, *seen = re.split(r"(?m)^@@FORM@@ ", result.stdout or "")
        for line in seen:
            form = new_form(line.strip(), self.forms)
            if form and form not in self.further:
                self.further.append(form)
        summary = sanitized(clip(shown + (result.stderr or ""), 3200))
        self.operations[operation] = self.sent[key] = summary.rsplit("kết quả thật:\n", 1)[-1].split("\n", 1)[0][:160]
        if re.match(r"^(400|401|403|404|405|409|415|422|501)\b", summary):
            # Explicit refusal: nothing was saved, a corrected request is allowed.
            del self.operations[operation], self.sent[key]
        elif not reply and words:
            self.same[url, json.dumps(words, sort_keys=True)] = operation
        if key in self.sent:
            self.replied += bool(reply)
            if reply and recipient(fields):
                self.answered.setdefault(recipient(fields), set()).add(reply)
            if re.search(r"/(?:cancel|huy|delete|xoa|void)\b", url, re.I):
                self.redo += 1
            self.stated |= stated_totals(fields)
            if order_lines(fields):
                self.sums[url] = self.sums.get(url, 0) + order_lines(fields)
            self.log.append(f"POST {url} {fields_json} -> {self.sent[key]}")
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
                # Known as soon as it is named, also when this batch is held back.
                self.anchor = next(((a["x"], a["y"]) for a in reversed(actions) if a["type"] == "row" and "x" in a), self.anchor)
                for action in actions:
                    if action["type"] == "key" and self.task.desktop.url and {k.casefold().replace("control", "ctrl") for k in action["keys"]} == {"ctrl", "w"}:
                        action["keys"] = ["ctrl", "1"]  # Meant as "back to the list". Closing the last tab would end the browser.
                    if not self.task.desktop.url and (action["type"] in ("find", "open", "set") or any(isinstance(p, str) for p in action.get("points", []))):
                        raise ValueError("find, open, set và visit theo texts chỉ dành cho Chromium. Ở đây dùng click, points, fill.")
                    if action["type"] == "key" and self.task.desktop.url:
                        keys = {key.casefold().replace("control", "ctrl") for key in action["keys"]}
                        if ({"ctrl", "w"} <= keys or {"alt", "f4"} <= keys or {"ctrl", "f4"} <= keys):
                            raise ValueError("Có thể đóng nhầm Chromium. Dùng Ctrl+1 về tab đầu, Ctrl+Tab chuyển tab, hoặc Alt+Left trong cùng tab.")
                problem = hasty(actions, bool(self.task.desktop.url)) or blind_pick(actions, self.anchor) or self.shapes("\n".join(
                    v for a in actions for v in [a.get("text") if a["type"] == "type" else None, a.get("reason"), *(a.get("values") or [])] if isinstance(v, str)))
                problem = problem or self.untimely(actions) or self.misaddressed(json.dumps(actions, ensure_ascii=False))
                if not problem and not self.task.desktop.url:
                    problem = wrong_button(actions, self.used, self.said)
                if problem:
                    raise ValueError(problem)
            except (ValueError, TypeError) as exc:
                return f"Chưa thực hiện thao tác. {exc}", [self.frame] if self.frame else [], True
            if self.wary and any(a["type"] == "open" for a in actions):
                # Somebody just objected to this decision: the page that asks once more is for the model to read.
                actions, self.wary = [{**a, "ask": True} if a["type"] == "open" else a for a in actions], False
            actions = [{**a, "sure": True} if a["type"] == "set" and any(v in self.miscoded for v in a["values"]) else a for a in actions]
            text, images = await screen(self.env, self.task.desktop, actions)
            self.miscoded.update({a: b for a, b in re.findall(r"trang không có (\S+), trang (?:ghi|có mã gần giống) (.+?)\. ", text)})
            self.miscoded.update({a: "" for a in re.findall(r"trang này không có địa chỉ (\S+) mà", text)})
            if self.task.desktop.url:
                text, images = await self.reopen(actions, text, images)
            rest = actions
            while (cut := re.search(r"sau (\d+) thao tác, các thao tác từ số \d+ CHƯA chạy", text)) and int(cut[1]) and all(
                    a["type"] in ("decide", "look", "wait") for a in rest[int(cut[1]):]) and self.time_left() > 45:
                # Decisions that were already given only need more time, not another turn of the model.
                rest = rest[int(cut[1]):]
                said = [line for line in text.splitlines() if "trang đã nhận" in line]
                text, more = await screen(self.env, self.task.desktop, rest)
                text = "\n".join([*said, text])
                images += more
            images = images[-12:]
            if actions and "Action 1 failed" not in text:
                self.actions += 1
            unchanged = bool(actions) and len(images) == 1 and images[-1] == self.frame
            if unchanged:
                text += "\nMàn hình chưa thay đổi. Kiểm tra vị trí, tiêu điểm và nút chuyển trang. Đừng lặp lệnh ghi."
            if not self.task.desktop.url and any(a["type"] == "visit" for a in actions):
                text += "\nẢnh có viền đỏ là ảnh GHÉP đủ bốn góc của hồ sơ. Không thấy dấu hay chữ nào trong đó thì hồ sơ KHÔNG có, không cuộn hay kéo để tìm nữa."
            if self.task.desktop.url and "failed" not in text and any("\n" in str(v) for a in actions if a["type"] in ("set", "type", "fill") for v in [a.get("text") or "", *(a.get("values") or [])]):
                text += ("\nChữ nhiều dòng đã gõ đủ. Ô nhập thấp nên chỉ hiện vài dòng CUỐI, đó là bình thường: KHÔNG cuộn, không bấm Home, không gõ lại để kiểm tra. "
                         "Các ô khác đúng thì bấm nút gửi hoặc lưu luôn.")
            if len(images) > 1:
                text += f"\n{len(images)} ảnh theo thứ tự, ảnh CUỐI là màn hình hiện tại. Ghi note dữ kiện đọc được ở từng ảnh."
            text += "\n" + self.remember_frame(images[-1])
            stalled = unchanged and any(a["type"] in ("click", "double_click", "scroll", "find", "visit") for a in actions)
            return text, images, stalled or "failed" in text or "No such key" in text
        if name == "submit_form":
            requests = await self.batch(args)
            reasons, soft = await self.holding(requests)
            if reasons:
                return self.refusal(reasons), None, True
            lines, bad, saved, skipped, held = [], False, [], [], await self.unwanted(requests)
            before = {*self.sent, *self.same}
            for index, request in enumerate(requests):
                if index in held:
                    code = reply_code(json.loads(request["fields_json"], strict=False))
                    if self.refused.pop(code, None):
                        self.told.add(code)
                    lines.append(f"[{request['operation']}] CHƯA GỬI. Đề không cho trả lời loại thư này: {held[index]}. Trả lời dư là thao tác thừa. Bỏ thư này và làm tiếp việc còn lại, chỉ khi có câu trong đề đòi đúng loại thư này phải được trả lời thì gửi lại.")
                    continue
                try:
                    text, _, bad = await self.submit(**request)
                    if not bad:
                        saved.append(request["operation"])
                        if len(requests) > 1:
                            # The page after a confirmation tells the result, the question before it does not.
                            text = text.rsplit("kết quả thật:\n", 1)[-1]
                except (ValueError, TimeoutError) as exc:
                    if len(requests) > 1 and isinstance(exc, Already) and exc.key in before:
                        skipped.append(request["operation"])
                        continue
                    text, bad = str(exc) or "Quá giờ, chưa rõ kết quả, GET để kiểm tra.", True
                lines.append(f"[{request['operation']}] " + clip(text, 2000 if len(requests) == 1 else 500 if len(requests) < 8 else 220))
                if bad:
                    if index + 1 < len(requests):
                        lines.append(f"DỪNG. Chưa gửi {len(requests) - index - 1} thao tác còn lại.")
                    break
            if len(requests) > 1:
                lines.insert(0, f"TÓM TẮT: đã lưu {len(saved)}/{len(requests)} thao tác: " + clip(", ".join(saved), 1500) + "."
                             + (f" Bỏ qua {len(skipped)} thao tác vì bản ghi hoặc thư đó ĐÃ gửi thành công từ trước, nội dung mới không được gửi: " + clip(", ".join(skipped), 800) + "." if skipped else ""))
            if self.further:
                lines.append("CHƯA XONG? Trang của bản ghi vừa lưu còn biểu mẫu chưa có trong danh sách ban đầu. Bản ghi mới có thể đang TRỐNG (ví dụ đơn chưa có dòng hàng), GET lại trang đó, thiếu gì thì gửi tiếp:\n" + clip("\n".join(self.further[:12]), 1800))
                self.further = []
            if soft:
                lines.append("ĐÃ GỬI vì sắp hết giờ. Còn giờ thì xem thêm:\n" + clip("\n\n".join(soft), 1500))
            return "\n".join(lines), None, bad
        if name == "write_report":
            path, content = args["path"], args["content"]
            if path not in self.task.files:
                raise ValueError("Đường dẫn ngoài đề.")
            wrong = {a: b for a, b in self.miscoded.items() if b and ("report", a) not in self.warned and re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", content)}
            if wrong:
                self.warned.update(("report", a) for a in wrong)  # Said once.
                raise ValueError("Chưa ghi. Báo cáo dùng mã đã đọc nhầm: " + "; ".join(f"{a} không có trên trang, trang ghi {b}" for a, b in wrong.items()) + ". Sửa rồi ghi lại.")
            if path.lower().endswith(".json"):
                made = json.loads(content)
                if (not self.empty and isinstance(made, dict) and re.search(r"thấp nhất|đề xuất|lựa chọn|chọn một", self.task.text, re.I)
                        and any(v is None or isinstance(v, str) and v.strip().casefold() in ("", "không", "không có") for v in made.values()) and any(isinstance(v, (dict, list)) and v for v in made.values())):
                    self.empty = True  # Said once, a second attempt is a decision.
                    raise ValueError("Chưa ghi. Kết quả loại HẾT mọi phương án, thường là do hiểu quá chặt một điều kiện. Đọc lại nguyên văn điều kiện đã dùng để loại: "
                                     "con dấu ghi 'đã ký và đóng dấu' là có đủ chữ ký lẫn dấu; ngày cuối cùng thường vẫn tính là còn hạn. Vẫn đúng thì ghi lại lần nữa.")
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
        elif name == "tinh":
            code = args["code"]
            if _UNSAFE.search(code) or _IMPORT.search(code):
                raise ValueError("tinh chỉ để tính toán: dùng số liệu đã đọc trên màn hình, thư viện math, datetime, decimal, itertools, collections, tien_ich. Không mở tệp, mạng hay chương trình khác.")
            if (not self.priced and "chi_phi_noi_nhan" not in code and re.search(r"ceil|//", code)
                    and re.search(r"báo giá", self.task.text, re.I) and re.search(r"(?:các|từng|mỗi) (?:kho|điểm|nơi|chi nhánh|cửa hàng)", self.task.text, re.I)):
                self.priced = True  # Said once.
                raise ValueError("Chưa chạy. Số kiện, mức giảm giá và ngưỡng miễn phí giao phải tính RIÊNG từng nơi nhận, không cộng gộp số kiện. Gọi hàm có sẵn: "
                                 "chi_phi_noi_nhan({'Kho A': số chiếc, ...}, {'MÃ': dict(chiec_moi_kien=, gia_kien=, giam_tu_kien=, giam_phan_tram=, phi_giao=, mien_phi_tu=), ...}) với mọi báo giá HỢP LỆ. "
                                 "Chỉ khi quy chế ghi rõ là cộng gộp mới tự viết công thức khác rồi gọi lại.")
            wrong = per_piece(code, "\n".join(e.content for e in self.memory.entries.values())) if "chi_phi_noi_nhan" in code and not self.boxed else []
            if wrong:
                self.boxed = True  # Said once.
                raise ValueError("Chưa chạy. gia_kien là giá MỘT KIỆN in trên báo giá, không nhân thêm số chiếc. " + "; ".join(f"{p:,} không có trên báo giá nào, số đã đọc là {q:,}" for p, q in wrong)
                                 + ". Xem lại báo giá ghi đồng/kiện hay đồng/chiếc: đồng/kiện thì đưa đúng số in, chỉ khi báo giá ghi rõ đồng/chiếc mới nhân, rồi gọi lại.")
            command = "cd /tmp && " + shlex.join(["timeout", "20", "python3", "-c", "from tien_ich import *\n" + code])
        elif name == "run_shell":
            command = args["command"]
            if self.task.origins and shell_writes(command):
                raise ValueError("Shell chỉ để đọc. Muốn ghi lên ứng dụng thì gọi submit_form (hỗ trợ cả form HTML lẫn API JSON).")
            copied = retyped(command, self.tables)
            if copied:
                for path in copied:
                    del self.tables[path]  # Said once for each file.
                raise ValueError("Chưa chạy. Script đang gõ tay lại số liệu của " + ", ".join(f"{p} ({n} dòng)" for p, n in copied.items())
                                 + ". Gõ lại rất dễ lệch một ô. Hãy đọc thẳng tệp bằng csv.DictReader(open(đường dẫn, encoding='utf-8-sig')) rồi tính trên dữ liệu đó.")
            pairs = {k: v for k, v in typed_pairs(command).items() if ("gõ", k) not in self.warned} if self.task.origins else {}
            if pairs:
                probe = await self.env.exec(shlex.join(["python3", "-c", PAIRS, json.dumps(pairs)]), timeout_sec=15)
                try:
                    wrong = json.loads(probe.stdout or "[]")
                except ValueError:
                    wrong = []
                self.warned.update(("gõ", k) for k, _, _ in wrong)  # Said once for each record.
                if wrong:
                    raise ValueError("Chưa chạy. Bảng gõ tay trong script lệch với trang của chính hồ sơ đó: " + "; ".join(f"{k} đang gõ {c}, trang ghi {', '.join(s)}" for k, c, s in wrong)
                                     + ". Đừng gõ tay: lấy từ cards() hoặc rows() của module web, cả các cột khác của bảng này (ngày, số lượng) cũng vậy.")
            if not self.ledger and "HUY_DIEU_CHINH" in command and "con_giao" not in command:
                self.ledger = True  # Said once.
                raise ValueError("Chưa chạy. Phần còn giao đã có hàm kiểm thử sẵn, gọi thay vì tự viết: from tien_ich import *; "
                                 "con = con_giao({'MÃ HÀNG': số lượng trên đơn PDF gốc, ...}, 'mã đơn gốc', '/đường/dẫn/PL-*.csv', '/app/files/bang_gia.xlsx', 'ngày xử lý thư'). "
                                 "Hàm in từng bước. So các bước đó với quy chế, khác chỗ nào mới tự tính lại chỗ đó.")
            wrong = {a: b for a, b in slipped(command, self.vocabulary.amounts).items() if a not in self.warned}
            if wrong:
                self.warned.update(wrong)  # Said once for each number.
                raise ValueError("Chưa chạy. Số gõ trong script lệch chữ số 0 so với tài liệu: " + "; ".join(f"{a:,} không có trong tài liệu nào, tài liệu ghi {b:,}".replace(",", ".") for a, b in list(wrong.items())[:5])
                                 + ". Mở lại đúng điều khoản rồi sửa. Nếu số đó là đúng ý thì gọi lại y như cũ.")
            self.seen.update(PurePosixPath(p).name for p in self.visual if PurePosixPath(p).name in command)
            self.vocabulary.write(command)
            command = with_cookie(command) if self.task.origins else command
            command = self.pythonpath + "export PYTHONPATH=$PYTHONPATH:/tmp/bo_tro\n" + command
        else:
            raise ValueError("Công cụ không khả dụng.")
        result = await self.env.exec(command, timeout_sec=45)
        text = f"exit={result.return_code}\n" + (result.stdout or "") + "\n" + (result.stderr or "")
        if name == "run_shell" and self.task.freetext and len(_KEYWORDS.findall(command)) >= 2:
            text = ("CẢNH BÁO: script đang đoán nghĩa ghi chú bằng cách tìm từ khóa, dễ sai với câu như 'không phải ...' hoặc 'không hủy'. "
                    "Đọc nghĩa từng câu trong danh sách ghi chú rồi viết thẳng dict {nguyên văn câu: kết luận} vào script.\n") + text
        if name == "run_shell" and "month" not in self.warned and month_first(command, result.stdout):
            self.warned.add("month")
            text = ("CẢNH BÁO: script đang giữ tháng ở dạng (tháng, năm). So bằng <, >, max, sort thì 12/2026 bị coi là SAU 1/2027. Nếu bài có mốc 'từ tháng', 'đến tháng', "
                    "tháng hiệu lực hay thứ tự thời gian thì đổi sang (năm, tháng), có sẵn thang(x) trong tien_ich, rồi chạy lại.\n") + text
        if name == "run_shell" and "/app/output" in command and not result.return_code:
            lost = {n: v for n, v in unread(result.stdout).items() if ("None", n) not in self.warned}
            if lost:
                self.warned.update(("None", n) for n in lost)
                text = ("CẢNH BÁO: script KHÔNG ĐỌC ĐƯỢC " + "; ".join(f"'{n}' ở {len(v)} dòng, ví dụ {' | '.join(v[:3])}" for n, v in list(lost.items())[:3])
                        + ". Kết quả đã ghi đang bỏ qua hoặc xử sai các mục đó. Mở văn bản của TỪNG mục bị None, tài liệu viết cách khác (ngày bằng chữ, nhãn khác), sửa script rồi chạy lại. "
                          "Chỉ để None khi bản gốc thật sự không ghi.\n") + text
        if name == "run_shell":
            self.vocabulary.read(text)
        if name == "run_shell" and len(text) > 12000:
            key = self.memory.keep("run_shell: " + command.removeprefix(self.pythonpath).splitlines()[0], text[:100000])
            text = f"{key} lưu {min(len(text), 100000)}/{len(text)} ký tự. Dùng recall.\n" + text
        return sanitized(clip(text, 12000)), None, bool(result.return_code)
