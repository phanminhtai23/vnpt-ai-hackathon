"""Loaded by every python3 that run_shell starts (as sitecustomize). It forgives slips that say nothing about the task:
a forgotten import, a library that is not installed, a misspelled helper, a function that an earlier script defined.
It never invents a value: data of an earlier script has to be asked for by name."""

import atexit
import builtins
import http.client
import marshal
import os
import pickle
import sys
import types

HOME = os.path.dirname(os.path.abspath(__file__))
KEPT = os.path.join(HOME, 'ham.bin')
DATA = os.path.join(HOME, 'bien.bin')
WAITING = '/tmp/yeu_cau.json'
main = sys.modules.get('__main__')

# ---- only the tool submit_form writes to the application
_old = http.client.HTTPConnection.putrequest


def _only_read(self, method, url, *a, **k):
    if method.upper() not in ('GET', 'HEAD', 'OPTIONS'):
        raise RuntimeError('Script chỉ được GET. Muốn ghi lên ứng dụng: ghi mảng {operation, url, fields_json} ra tệp JSON rồi gọi công cụ submit_form với file.')
    return _old(self, method, url, *a, **k)


http.client.HTTPConnection.putrequest = _only_read


def submit_form(requests=None, *more, **fields):
    """The tool of the same name cannot be called from a script. Keep the requests for it."""
    import json
    if isinstance(requests, str) and more:
        requests = dict(zip(('operation', 'url', 'fields_json'), (requests, *more)))
    given = requests if isinstance(requests, list) else [requests or fields]
    given = [dict(r) for r in given if isinstance(r, dict) and r]
    submit_form.kept += given
    with open(WAITING, 'w', encoding='utf8') as f:
        json.dump(submit_form.kept, f, ensure_ascii=False, default=str)
    print(f'CHƯA GỬI gì lên ứng dụng: submit_form là công cụ, không phải hàm python. Đã ghi {len(submit_form.kept)} thao tác ra {WAITING}, xem lại rồi gọi công cụ submit_form với file={WAITING}.')


submit_form.kept = []

# ---- names that scripts forget to import
WEB = ('rows', 'cards', 'record', 'doc')
TOOLS = ('van_ban', 'cong_thang', 'lam_tron', 'dem_ngay_lam_viec', 'cong_ngay_lam_viec', 'la_ngay_lam_viec', 'thue_luy_tien', 'tra_hieu_luc', 'du_lieu_ca_nhan',
         'sao_luu', 'nhat_ky', 'khoang_trong', 'chi_phi_noi_nhan', 'con_giao')


def later(module, name):
    def call(*a, **k):
        return getattr(__import__(module), name)(*a, **k)
    call.__name__ = name
    return call


class Lazy:
    """A module that is imported when it is first used."""

    def __init__(self, name):
        self.__dict__['_name'] = name

    def __getattr__(self, attribute):
        return getattr(__import__(self.__dict__['_name']), attribute)


def offer(name, value):
    if not hasattr(builtins, name):
        setattr(builtins, name, value)


for _name in ('os', 'sys', 're', 'json', 'csv', 'math', 'glob', 'shutil', 'hashlib', 'subprocess', 'itertools', 'unicodedata', 'openpyxl', 'zipfile', 'gzip'):
    offer(_name, sys.modules.get(_name) or Lazy(_name))
for _name in TOOLS:
    offer(_name, later('tien_ich', _name))
for _name in WEB if os.path.exists('/tmp/web.py') else ():
    offer(_name, later('web', _name))
offer('load_workbook', later('openpyxl', 'load_workbook'))
offer('submit_form', submit_form)


def _types():
    from collections import Counter, defaultdict
    from datetime import date, datetime, timedelta
    from decimal import Decimal
    from pathlib import Path
    for value in (Counter, defaultdict, date, datetime, timedelta, Decimal, Path):
        offer(value.__name__, value)


_types()


# ---- what earlier scripts defined
def _load(path):
    try:
        with open(path, 'rb') as f:
            return pickle.load(f)
    except Exception:
        return {}


def _store(path, value):
    try:
        with open(f'{path}.{os.getpid()}', 'wb') as f:
            pickle.dump(value, f)
        os.replace(f'{path}.{os.getpid()}', path)
    except Exception:
        pass


for _name, (_code, _defaults, _kw) in _load(KEPT).items():
    try:
        _made = types.FunctionType(marshal.loads(_code), main.__dict__, _name, _defaults)
        _made.__kwdefaults__ = _kw
        offer(_name, _made)
    except Exception:
        pass


def _small(value, room=4000, depth=0):
    """Plain data only, no larger than `room` elements."""
    if value is None or isinstance(value, (bool, int, float)):
        return 1
    if isinstance(value, (str, bytes)):
        return 1 + len(value) // 200
    if type(value).__module__ in ('datetime', 'decimal', 'fractions'):
        return 1
    if isinstance(value, (list, tuple, set, frozenset, dict)) and depth < 7:
        used = 1
        for item in value.items() if isinstance(value, dict) else value:
            one = _small(item, room - used, depth + 1)
            if not one:
                return 0
            used += one
            if used > room:
                return 0
        return used
    return 0


def _keep():
    space = {k: v for k, v in list(main.__dict__.items()) if not k.startswith('_')} if main else {}
    made = {}
    for name, value in space.items():
        if isinstance(value, types.FunctionType) and value.__module__ == '__main__' and not value.__closure__ and value.__globals__ is main.__dict__ and name not in STANDARD:
            try:
                pickle.dumps((value.__defaults__, value.__kwdefaults__))
                made[name] = (marshal.dumps(value.__code__), value.__defaults__, value.__kwdefaults__)
            except Exception:
                pass
    if made:
        _store(KEPT, {**_load(KEPT), **made})
    data = {}
    for name, value in space.items():
        try:
            if not isinstance(value, (types.ModuleType, type, types.FunctionType)) and len(name) > 1 and _small(value):
                pickle.dumps(value)
                data[name] = value
        except Exception:
            pass
    if data:
        _store(DATA, {**_load(DATA), **data})


STANDARD = set(dir(types.ModuleType)) | {n for n in dir(builtins)}
STANDARD -= set(_load(KEPT))
atexit.register(_keep)


# ---- libraries that the machine does not have
class Answer:
    def __init__(self, response):
        self.url, self.status_code, self.headers, self.content = response.geturl(), response.status if hasattr(response, 'status') else response.code, response.headers, response.read()
        self.text, self.ok = self.content.decode('utf8', 'replace'), self.status_code < 400

    def json(self):
        import json
        return json.loads(self.text)

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f'HTTP {self.status_code} {self.url}')


def _fetch(url, params=None, headers=None, cookies=None, timeout=10, **_):
    import urllib.error
    import urllib.parse
    import urllib.request
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params, doseq=True)
    headers = dict(headers or {})
    if cookies:
        headers['Cookie'] = '; '.join(f'{k}={v}' for k, v in dict(cookies).items())
    elif os.path.exists('/app/.session') and not any(k.lower() == 'cookie' for k in headers):
        with open('/app/.session') as f:
            headers['Cookie'] = f.read().strip()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as response:
            return Answer(response)
    except urllib.error.HTTPError as error:
        return Answer(error)


def _refuse(*a, **k):
    raise RuntimeError('Script chỉ được GET. Muốn ghi lên ứng dụng: ghi mảng {operation, url, fields_json} ra tệp JSON rồi gọi công cụ submit_form với file.')


class Session:
    def __init__(self):
        self.headers, self.cookies = {}, {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass

    def get(self, url, headers=None, cookies=None, **k):
        return _fetch(url, headers={**self.headers, **(headers or {})}, cookies={**self.cookies, **(cookies or {})}, **k)

    post = put = patch = delete = staticmethod(_refuse)


class Missing:
    """The last place where python looks for a module."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        from importlib.machinery import ModuleSpec
        if name in ('bs4', 'soupsieve'):
            found = [os.path.join(HOME, f) for f in os.listdir(HOME) if f.startswith(('beautifulsoup4-', 'soupsieve-'))]
            if found and found[0] not in sys.path:
                sys.path += found
                from importlib.util import find_spec
                return find_spec(name)
        elif name in ('requests', 'truoc', 'submit_form') or name in TOOLS or name in WEB:
            return ModuleSpec(name, Missing)

    @staticmethod
    def create_module(spec):
        return None

    @staticmethod
    def exec_module(module):
        name = module.__name__
        if name == 'requests':
            module.__dict__.update(get=_fetch, Session=Session, session=Session, post=_refuse, put=_refuse, patch=_refuse, delete=_refuse)
        elif name == 'submit_form':
            module.submit_form = submit_form
        elif name == 'truoc':
            module.__dict__.update(_load(DATA))
        else:
            source = __import__('web' if name in WEB else 'tien_ich')
            module.__dict__.update({k: v for k, v in source.__dict__.items() if not k.startswith('_')})


sys.meta_path.append(Missing)


# ---- show the values of the line that failed, so that nobody has to print them in another turn
def _brief(value):
    try:
        if isinstance(value, dict):
            return f'dict {len(value)} khóa: {list(value)[:25]!r}'[:420]
        if isinstance(value, (list, tuple, set)):
            some = list(value)[:2]
            return f'{type(value).__name__} {len(value)} phần tử, đầu: {some!r}'[:420]
        return f'{type(value).__name__} {value!r}'[:260]
    except Exception:
        return type(value).__name__


def _hook(kind, error, trace):
    sys.__excepthook__(kind, error, trace)
    try:
        import dis
        last = None
        while trace:
            place = trace.tb_frame.f_code.co_filename
            if place in ('<stdin>', '<string>') or not place.startswith((sys.prefix, sys.base_prefix, '<frozen', HOME, '/tmp/web.py', '/tmp/tien_ich.py', '/tmp/trang.py')) and '.whl' not in place:
                last = trace
            trace = trace.tb_next
        if not last:
            return
        frame, line, names, now = last.tb_frame, last.tb_lineno, [], None
        for step in dis.get_instructions(frame.f_code):
            begun = getattr(step, 'starts_line', None)
            if begun is not None and begun is not False:
                now = begun if begun is not True else getattr(step, 'line_number', now)
            if now == line and step.opname.startswith('LOAD_') and 'ATTR' not in step.opname and 'METHOD' not in step.opname and 'CONST' not in step.opname:
                names += [n for n in (step.argval if isinstance(step.argval, tuple) else [step.argval]) if isinstance(n, str)]
        lines = []
        for name in dict.fromkeys(names):
            space = frame.f_locals if name in frame.f_locals else frame.f_globals
            if name in space and not isinstance(space[name], (types.ModuleType, types.FunctionType, type)):
                lines.append(f'  {name} = {_brief(space[name])}')
        if lines:
            print(f'Giá trị ở dòng {line} lúc lỗi:', *lines[:8], sep='\n', file=sys.stderr)
        if kind is NameError and getattr(error, 'name', None):
            before = _load(DATA)
            if error.name in before:
                print(f'Mỗi script chạy riêng, biến không giữ lại. {error.name!r} của script trước là {_brief(before[error.name])}. Còn đúng thì thêm: from truoc import {error.name}', file=sys.stderr)
        if kind is ValueError and 'isoformat' in str(error):
            print('Ngày không ở dạng 2026-01-31: dùng ngay(x) của tien_ich, nhận mọi kiểu viết.', file=sys.stderr)
    except Exception:
        pass


sys.excepthook = _hook
