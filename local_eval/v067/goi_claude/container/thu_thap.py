"""Runs in the task container. Reads the whole web application once with GET and
stores structured copies, so the agent does not spend turns on discovering pages.

thu_thap.py <landing url> <instruction file>
Writes /tmp/web/trang.json, /tmp/web/tep/<attachments>. Prints a compact overview.
"""

import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from trang import Page

LANDING = sys.argv[1]
INSTRUCTION = Path(sys.argv[2]).read_text('utf8')
ROOT = Path('/tmp/web')
(ROOT / 'tep').mkdir(parents=True, exist_ok=True)
COOKIE = Path('/app/.session').read_text().strip() if Path('/app/.session').exists() else ''
ORIGIN = '{0.scheme}://{0.netloc}'.format(urllib.parse.urlsplit(LANDING))
START = time.time()
LIMIT = 26
# The demo servers answer in about 10 ms one at a time and stall when hit by many threads at once.
WORKERS = 2
MANY = 120
CODE = re.compile(r'\b[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]+)*-?\d{2,}\b')
# A GET should be harmless, but never follow a link that names an action.
ACTION = re.compile(r'logout|dang-?xuat|thoat|delete|remove|/xoa|cancel|/huy|approve|reject|close|export', re.I)
PAGING = {'trang', 'page', 'p', 'offset', 'limit'}


class Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        same = urllib.parse.urljoin(req.full_url, newurl).startswith(ORIGIN)
        return super().redirect_request(req, fp, code, msg, headers, newurl) if same else None


OPENER = urllib.request.build_opener(Stop())


def fetch(url):
    try:
        with OPENER.open(urllib.request.Request(url, headers={'Cookie': COOKIE}), timeout=8) as r:
            return r.headers.get_content_type(), r.read(12_000_000)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return 'error', str(exc).encode()


pages, files, queue_seen, homes = {}, {}, set(), {}
LINKS = {}  # section -> record -> address, also of records that were not opened


def clean(url, base):
    url = urllib.parse.urljoin(base, url)
    return urllib.parse.urldefrag(url)[0] if url.startswith(ORIGIN) else ''


def kind(url):
    """(section, record id, paging?) derived from the address only."""
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    record = query.pop('id', '') or query.pop('ma', '')
    paging = any(query.pop(k, None) is not None for k in PAGING)
    path = parts.path.rstrip('/')
    last = urllib.parse.unquote(path.rsplit('/', 1)[-1])
    if not record and re.search(r'\d', last) and path.count('/') > 1:
        record, path = last, path.rsplit('/', 1)[0]
    return path + ('?' + urllib.parse.urlencode(query) if query else ''), record, paging


def attachment(url, mime, data):
    name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)).get('ten') or urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1])
    name = re.sub(r'[^\w.-]', '_', name) or 'tep'
    path = ROOT / 'tep' / name
    path.write_bytes(data)
    files[url] = str(path)


def html_site(first_text):
    queue, details = [LANDING], LINKS
    first = {LANDING: ('text/html', first_text)}
    while queue and time.time() - START < LIMIT:
        batch, queue = queue[:200], queue[200:]
        with ThreadPoolExecutor(WORKERS) as pool:
            for url, (mime, data) in zip(batch, pool.map(lambda u: first.get(u) or fetch(u), batch)):
                if mime == 'error':
                    continue
                if mime != 'text/html':
                    attachment(url, mime, data)
                    continue
                page = Page(data.decode('utf8', 'replace'))
                pages[url] = {'title': page.title, 'text': page.text, 'tables': page.tables, 'forms': page.forms}
                for link in page.links:
                    link = clean(link, url)
                    if not link or link in queue_seen or link.endswith(('.css', '.js', '.ico')) or ACTION.search(urllib.parse.unquote(link)):
                        continue
                    queue_seen.add(link)
                    section, record, _ = kind(link)
                    if record:
                        details.setdefault(section, {})[record] = link
                        homes.setdefault(section, Counter())[kind(url)[0]] += 1
                    else:
                        queue.append(link)
        if not queue:
            queue = wanted(details)


OPEN = re.compile(r'chờ|mới|mở|chưa|một phần|đang (?:xử|giao|mở)|pending|open|new|draft', re.I)


def text_of(page):
    return page['text'] if 'text' in page else json.dumps(page['json'], ensure_ascii=False)


def rows_of(page):
    """(columns, rows of text) of a list page."""
    if 'json' in page:
        items = page['json'].get('items') if isinstance(page['json'], dict) else None
        items = [i for i in items or [] if isinstance(i, dict)]
        return (list(items[0]) if items else []), [['' if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in i.values()] for i in items]
    columns, rows = [], []
    for table in page['tables']:
        if table['cot'] and table['dong']:
            columns = columns or table['cot']
            rows += table['dong']
    return columns, rows


def rare(columns, rows):
    """Rows whose status-like column holds a minority value, for example the few open requests among a thousand closed ones."""
    found, counts = [], []
    for i, name in enumerate(columns):
        values = Counter(r[i] for r in rows if i < len(r))
        if not 2 <= len(values) <= 8 or not re.search(r'tt|trạng|tình|status|state|xử lý', name, re.I):
            continue
        counts.append(name + ': ' + ', '.join(f'{v or "(trống)"}={n}' for v, n in values.most_common()))
        few = {v for v, n in values.items() if n <= 40 and (n <= max(3, len(rows) * 0.03) or OPEN.search(v))}
        found += [r for r in rows if i < len(r) and r[i] in few]
    return found, counts


def day_of(cell):
    m = re.fullmatch(r'(?:\d{1,2}:\d{2}(?::\d{2})? )?(?:(\d{4})-(\d{2})-(\d{2})|(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}))(?:[T ,]+\d{1,2}:\d{2}.*)?', cell.strip())
    if not m:
        return ''
    return '-'.join((m[1], m[2], m[3])) if m[1] else f'{m[6]}-{int(m[5]):02}-{int(m[4]):02}'


def wanted(details):
    """Records to open next: all of a small list. For a long one only records tied to the instruction,
    to short lists, to opened records or to a minority status."""
    long = {s for s, r in details.items() if len(r) > MANY}
    named = set(CODE.findall(INSTRUCTION))
    lists, long_rows = {}, {}
    for url, page in pages.items():
        section, record, _ = kind(url)
        if record:
            named |= set(CODE.findall(text_of(page)))
        else:
            columns, rows = rows_of(page)
            lists.setdefault(section, (columns, [], []))[1].extend(rows)
            lists[section][2].append(text_of(page))
    for section, (columns, rows, texts) in lists.items():
        # A long list is not evidence by itself, only its rare or named rows are.
        # One page of a long list under another address is still a long list.
        part = sum(any(r and r[0] in details[l] for l in long) for r in rows)
        if len(rows) > MANY or part > max(20, len(rows) * 0.6):
            long_rows[section] = (columns, rows)
        else:
            named |= set(CODE.findall('\n'.join(texts)))
    for columns, rows in long_rows.values():
        for r in rare(columns, rows)[0]:
            named |= set(CODE.findall(' '.join(r)))
    # The instruction names a day: what happened from that day on usually decides, for example goods moved after a stock count.
    days = [d for d in map(day_of, re.findall(r'\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}', INSTRUCTION)) if d]
    for columns, rows in long_rows.values() if days else ():
        late = [r for r in rows if any(day_of(c) and day_of(c) >= min(days) for c in r)]
        if len(late) <= 80:
            for r in late:
                named |= set(CODE.findall(r[0])) or set(CODE.findall(' '.join(r)))
    # One hop through long lists: the other rows of the same customer, order or slip.
    hop = set()
    for columns, rows in long_rows.values():
        for r in rows:
            codes = set(CODE.findall(' '.join(r)))
            if codes & named and len(codes) <= 6:
                hop |= codes
    chosen = []
    for section, records in details.items():
        left = {r: u for r, u in records.items() if u not in pages and u not in files and u not in tried}
        if section in long:
            near = {r: u for r, u in left.items() if r in named}
            left = near or {r: u for r, u in left.items() if r in hop}
            left = dict(list(left.items())[:max(0, 150 - sum(u in tried for u in records.values()))])
        for u in left.values():
            tried.add(u)
            chosen.append(u)
    return chosen


tried = set()


def api_site(shell):
    code = ''
    for src in re.findall(r'<script[^>]+src=["\']?([^"\' >]+)', shell):
        url = clean(src, LANDING)
        if url:
            code += fetch(url)[1].decode('utf8', 'replace') + '\n'
    Path('/tmp/app.js').write_text(code)
    paths = sorted(set(re.findall(r'/api/[\w/.-]*\w/?', code)))
    lists = [p for p in paths if not p.endswith('/') and '...' not in p]
    with_detail = {p.rstrip('/') for p in paths if p.endswith('/')}
    details = LINKS

    def whole(path):
        items, offset = [], 0
        while time.time() - START < LIMIT:
            mime, data = fetch(f'{ORIGIN}{path}?offset={offset}')
            try:
                page = json.loads(data)
            except ValueError:
                return None
            if not isinstance(page, dict) or 'items' not in page:
                return page if mime != 'error' else None
            items += page['items']
            following = page.get('nextOffset')
            if not page['items'] or following is None or following <= offset:
                break
            offset = following
        return {'items': items, 'total': len(items)}

    with ThreadPoolExecutor(WORKERS) as pool:
        for path, data in zip(lists, pool.map(whole, lists)):
            if data is None or (isinstance(data, dict) and 'error' in data):
                continue
            pages[ORIGIN + path] = {'title': path, 'json': data}
            if isinstance(data, dict) and path in with_detail:
                for item in data.get('items', []):
                    record = item.get('id') or item.get('code') or item.get('sku') if isinstance(item, dict) else None
                    if record:
                        details.setdefault(path, {})[str(record)] = f'{ORIGIN}{path}/{urllib.parse.quote(str(record))}'
    while time.time() - START < LIMIT:
        batch = wanted(details)
        if not batch:
            break
        with ThreadPoolExecutor(WORKERS) as pool:
            for url, (mime, data) in zip(batch, pool.map(fetch, batch)):
                try:
                    pages[url] = {'title': kind(url)[1], 'json': json.loads(data)}
                except ValueError:
                    pass
    names = {}
    def walk(value, key=''):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif isinstance(value, str) and re.search(r'attach|file|image|scan|photo|url|document', key, re.I) and re.search(r'\.(?:pdf|png|jpe?g|webp|csv|xlsx|txt)$', value, re.I):
            names[value] = clean(value, LANDING) if '/' in value else f'{ORIGIN}/api/v1/attachments/{urllib.parse.quote(value)}'
    for page in list(pages.values()):
        walk(page['json'])
    with ThreadPoolExecutor(WORKERS) as pool:
        for url, (mime, data) in zip(names.values(), pool.map(fetch, names.values())):
            if mime != 'error':
                attachment(url, mime, data)
    return code


def calls(code):
    """Write calls visible in the front-end code: address and the fields of the nearest dialog."""
    lines, shown = code.splitlines(), []
    for i, line in enumerate(lines):
        for m in re.finditer(r'api\(\s*[`"\']([^`"\']*/api/[^`"\']*)[`"\']\s*,\s*', line):
            near = '\n'.join(lines[max(0, i - 14):i]) + line[:m.start()]
            near = near.rsplit('api(', 1)[-1] if 'api(' in near else near
            names = re.findall(r'name:\s*["\'](\w+)["\']', near)
            text = f'POST {m[1]} | trường: {",".join(dict.fromkeys(names)) or "{}"}'
            rest = line[m.end():] if line[m.end():].strip() else lines[i + 1] if i + 1 < len(lines) else ''
            body = re.match(r'\s*(\{[^{}]*\})', rest)
            nested = [n for n in re.findall(r'(?<=[{,\s])(\w+)\s*(?=[,}])', body[1]) if re.search(r'const ' + n + r'\b', near)] if body else []
            for n in nested:
                made = re.search(r'const ' + n + r'\b\s*=\s*([^\n]{1,220})', near)
                text += f' | thân JSON: {" ".join(body[1].split())}, trong đó {n} là mảng dựng bằng: {made[1]}'
            if text not in shown:
                shown.append(text)
    return shown


NAME = re.compile(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+')


def form_shapes():
    shapes = {}
    for url, page in pages.items():
        for form in page.get('forms', []):
            if form['method'] != 'post':
                continue
            action = urllib.parse.urljoin(url, form['action'] or url)
            shape = NAME.sub('{mã}', CODE.sub('{mã}', urllib.parse.unquote(action)))
            fields = shapes.setdefault((shape, next((f['value'] for f in form['fields'] if f['name'] == 'm'), ''), bool(kind(url)[1])), {'url': url, 'fields': {}, 'vd': ''})
            entry_of = fields
            fields = fields['fields']
            for f in form['fields']:
                if f['name'] in PAGING:
                    continue
                name = NAME.sub('{mã}', CODE.sub('{mã}', f['name']))
                extra = '=' + NAME.sub('{mã}', CODE.sub('{mã}', f['value'])) if f['type'] == 'hidden' else f" ({f['hint']})" if f['hint'] and 'options' not in f else ''
                if '{mã}' in name and not entry_of['vd']:
                    entry_of['vd'] = f['name']
                entry = fields.setdefault(name, [extra, []])
                entry[1] += [o for o in f.get('options', []) if o not in entry[1]]
    out = []
    for (shape, _, _), v in shapes.items():
        fields = '; '.join(n + e + (f" [{'/'.join(o[:14])}]" if o else '') for n, (e, o) in v['fields'].items())
        out.append(f"POST {shape} <- {fields or '(không trường)'}   (form ở {v['url']})" + (f" tên trường thật, ví dụ: {v['vd']}" if v['vd'] else ''))
    return out


def shared(records):
    """(lines repeated by most records, records without them). Labels, help texts and letterheads hide the few lines that differ."""
    def key(line):
        return re.sub(r'[\W_]+', ' ', line).casefold().strip()
    split = []
    for _, text in records:
        lines, seen = [], set()
        for line in text.splitlines():
            line = re.sub(r'^-+ trang (\d+) -+$', r'[tr.\1]', line.strip().strip('*').strip())
            # Page headings repeat inside one document too. Rows with digits or marks may be real duplicates.
            again = key(line) in seen and (len(line) > 30 and '|' not in line)
            if line and key(line + ('✓' if re.search('[✓✗]', line) else '')) and not again:
                lines.append(line)
            seen.add(key(line))
        split.append(lines)
    if len(records) < 4:
        return [], [(title, '\n'.join(lines)) for (title, _), lines in zip(records, split)]
    counts = Counter(k for lines in split for k in {key(l) for l in lines})
    # Keep short values such as a status or a check mark even when most records have them.
    def usual(line):
        few = 0.35 if len(line) > 30 else 0.7
        return counts[key(line)] >= max(3, len(records) * few) and ': ' not in line and not re.search(r'[✓✗]|gạch|dấu|\[tr', line)
    common = list({key(l): l for lines in split for l in lines if usual(l)}.values())
    return common, [(title, '\n'.join(l for l in lines if not usual(l))) for (title, _), lines in zip(records, split)]


def overview():
    """Whole content of small sections. For long ones: value counts, minority rows, rows named in the instruction."""
    groups, seen, out = {}, set(), []
    for url, page in pages.items():
        section, record, paging = kind(url)
        groups.setdefault(section, {'list': [], 'detail': []})['detail' if record else 'list'].append((url, page))
    asked = set(CODE.findall(INSTRUCTION))
    core = set(asked)
    for g in groups.values():
        merged = [rows_of(p) for _, p in g['list']]
        rows = [r for _, rs in merged for r in rs]
        if len(rows) > 60:
            for r in rare(next((c for c, _ in merged if c), []), rows)[0]:
                core |= set(CODE.findall(' '.join(r)))
    for section, g in groups.items():
        rows, columns = [], []
        for url, page in g['list']:
            c, r = rows_of(page)
            columns = columns or c
            rows += r
            if not r and len(text_of(page)) > 60 and not (isinstance(page.get('json'), dict) and 'items' in page['json']):
                out.append((2, f'## {url}\n{text_of(page)[:1500]}'))
        rows = [list(r) for r in dict.fromkeys(map(tuple, rows))]
        mark = json.dumps(rows, ensure_ascii=False)
        if rows and mark not in seen:
            seen.add(mark)
            name = f'## DANH SÁCH {section}: {len(rows)} dòng'
            shown = rows
            if len(rows) > 60:
                few, counts = rare(columns, rows)
                about = [r for r in rows if asked & set(CODE.findall(' '.join(r)))][:30]
                shown = [list(r) for r in dict.fromkeys(map(tuple, rows[:2] + about + few[:40]))]
                name += '. Danh sách dài, chỉ in dòng mẫu, dòng có mã trong đề và dòng có trạng thái hiếm. ' + '; '.join(counts)
            linked = LINKS.get(section) or next((v for v in LINKS.values() if rows and rows[0] and sum(r[0] in v for r in rows) > len(rows) / 2), {})
            opened = sum(u in pages for u in linked.values())
            if linked and opened < len(linked):
                sample = next(iter(linked.items()))
                name += f". Mới mở sẵn {opened}/{len(linked)} trang chi tiết. Trang nào chưa mở thì record('MÃ') hoặc cards('…', ma=['MÃ', …]) tự tải, địa chỉ dạng {sample[1]}"
            out.append((1, name + f"\n{' | '.join(columns)}\n" + '\n'.join(' | '.join(r) for r in shown)))
        if g['detail']:
            # Records named by the instruction or by a rare row come first, they survive the clipping.
            texts = sorted(((url, text_of(page)) for url, page in g['detail']), key=lambda x: kind(x[0])[1] not in core)
            common, texts = shared(texts)
            out.append((3 if len(texts) > 40 else 2, f'## CHI TIẾT {section}: đã tải {len(texts)} hồ sơ\n'
                        + (f"(các dòng giống nhau ở hầu hết hồ sơ, đã lược: {' / '.join(common)[:900]})\n" if common else '')
                        + '\n'.join(f"- {kind(u)[1]}: {t.replace(chr(10), ' / ')}" for u, t in texts)))
    return [t for _, t in sorted(out, key=lambda x: x[0])]


mime, data = fetch(LANDING)
text = data.decode('utf8', 'replace')
code = ''
if re.search(r'<script[^>]+src=', text) and len(Page(text).text) < 200 and not re.search(r'<a\s', text):
    code = api_site(text)
else:
    html_site(data)
(ROOT / 'lien_ket.json').write_text(json.dumps(LINKS, ensure_ascii=False), 'utf8')
(ROOT / 'trang.json').write_text(json.dumps(pages, ensure_ascii=False), 'utf8')
blocks = overview()
for i, block in enumerate(blocks):
    (ROOT / f'muc_{i + 1}.txt').write_text(block, 'utf8')
print(json.dumps({
    'pages': len(pages), 'seconds': round(time.time() - START, 1), 'files': files,
    'forms': form_shapes(), 'calls': calls(code) if code else [], 'overview': [b[:16000] for b in blocks],
    'sizes': [len(b) for b in blocks],
}, ensure_ascii=False))
