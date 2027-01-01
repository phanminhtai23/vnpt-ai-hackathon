"""Screen-only tools for the two desktop transports exposed by the kit."""

import base64
import binascii
import json
import re
import shlex
from dataclasses import dataclass

from harbor.environments.base import BaseEnvironment


@dataclass(frozen=True)
class Desktop:
    url: str = ""
    display: str = ":99"
    token: str = "/app/.gui_token"

    @classmethod
    def detect(cls, text: str) -> "Desktop | None":
        remote = re.search(r"https?://[\w.-]+\.local(?::\d+)?", text, re.I)
        token = re.search(r"/app/(?:[\w-]+/)*\.?gui_token\b", text)
        if remote and (token or "/v1/screenshot" in text or "gui.local" in remote.group()):
            return cls(url=remote.group(), token=token.group() if token else cls.token)
        display = re.search(r"DISPLAY\s*=\s*(:\d+(?:\.\d+)?)", text, re.I)
        if display or re.search(r"xdotool|màn hình ảo|desktop ảo|virtual desktop", text, re.I):
            return cls(display=display.group(1) if display else cls.display)
        return None


ACTION_FIELDS = {
    "click": {"x", "y"}, "double_click": {"x", "y"}, "drag": {"x", "y", "to_x", "to_y"},
    "key": {"keys"}, "type": {"text"}, "fill": {"x", "y", "text"}, "find": {"text"},
    "scroll": {"x", "y", "dy"}, "wait": {"seconds"}, "look": set(),
    "scan": {"x", "y"}, "visit": {"points"}, "open": {"text"}, "set": {"text", "values", "spot"},
    "row": {"x", "y", "n"}, "pick": {"x", "y", "n"},
}
POINT = {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2}
# The vision model locates objects on a 0-1000 scale. Asked for pixels it misses by 100 or more.
ACTION_SCHEMA = {
    "type": "array", "maxItems": 14,
    "items": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": list(ACTION_FIELDS)},
            "at": POINT | {"description": "[x, y] trên thang 0-1000 của ảnh: [0,0] góc trên trái, [1000,1000] góc dưới phải"},
            "to": POINT | {"description": "điểm thả của drag, cùng thang 0-1000"},
            "points": {"type": "array", "minItems": 1, "maxItems": 6, "items": POINT, "description": "visit: các điểm cần mở lần lượt"},
            "texts": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "string"}, "description": "visit trong Chromium: mã hay chữ của các liên kết cần mở lần lượt, chính xác hơn points"},
            "values": {"type": "array", "minItems": 1, "maxItems": 12, "items": {"type": "string"},
                       "description": "set: giá trị cho từng ô kế tiếp sau chữ neo, theo thứ tự trái sang phải, trên xuống dưới. 'chữ' = điền ô nhập; '=TC' = chọn mục TC trong hộp xổ; '+2' = hộp xổ xuống 2 mục; '' = bỏ qua ô"},
            "rows": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "integer"}, "description": "visit trong phần mềm cửa sổ: số thứ tự các dòng cần mở, dòng dữ liệu đầu tiên là 1. at là một điểm trên một dòng bất kỳ của danh sách"},
            "n": {"type": "integer", "description": "row: số thứ tự dòng cần chọn, dòng dữ liệu đầu tiên là 1. pick: số thứ tự mục cần chọn trong hộp xổ, mục đầu là 1"},
            "dy": {"type": "integer"}, "seconds": {"type": "number"},
            "keys": {"type": "array", "items": {"type": "string"}}, "text": {"type": "string"},
        },
        "required": ["type"], "additionalProperties": False,
    },
}
SAME = {"left_click": "click", "triple_click": "double_click", "doubleclick": "double_click", "dblclick": "double_click", 
        "hotkey": "key", "keypress": "key", "input": "type", "press": "open", "open_text": "open", "click_text": "open", "write": "type", "screenshot": "look", "snap": "look", "sleep": "wait"}


def flat(value):
    if isinstance(value, (list, tuple)):
        return [n for item in value for n in flat(item)]
    if isinstance(value, dict):
        return [n for key in ("x", "y") for n in flat(value.get(key))]
    if isinstance(value, str):
        return [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", value)]
    return [value] if type(value) in (int, float) else []


def pixel_actions(raw, size) -> list:
    """Accept the many shapes models use for a point and convert the 0-1000 scale to pixels."""
    if isinstance(raw, str):
        text = raw.strip()
        try:
            raw = json.loads(text, strict=False)
        except ValueError:
            # Seen in real runs: y: 221 and y": 103 inside a quoted list.
            raw = json.loads(re.sub(r'([{,]\s*)"?([A-Za-z_]+)"?\s*:', r'\1"\2":', text), strict=False)
    if isinstance(raw, dict):
        raw = raw.get("actions", [raw])
    if not isinstance(raw, list):
        raise ValueError("actions cần là mảng thao tác.")
    width, height = size or (1280, 720)
    actions = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Mỗi thao tác là một object có type.")
        kind = str(item.get("type") or item.get("action") or "").strip().lower()
        kind = SAME.get(kind, kind)
        if kind == "click" and item.get("text") and not flat(item.get("at")) + flat(item.get("x")):
            kind = "open"
        action = {"type": kind}
        fields = ACTION_FIELDS.get(kind, set())
        if "x" in fields:
            spot = flat(item.get("at")) or flat(item.get("point")) or flat(item.get("x")) + flat(item.get("y"))
            if len(spot) < 2:
                if kind not in ("scroll", "scan"):
                    raise ValueError(f"{kind} cần at=[x,y] trên thang 0-1000.")
                spot = [500, 500]
            if not all(0 <= n <= 1000 for n in spot[:2]):
                raise ValueError(f"at={spot[:2]} ngoài thang 0-1000. Tọa độ tính theo tỉ lệ ảnh, không phải pixel.")
            action["x"], action["y"] = min(width - 1, round(spot[0] * width / 1000)), min(height - 1, round(spot[1] * height / 1000))
        if "n" in fields:
            action["n"] = int((flat(item.get("n")) or flat(item.get("row")) or [0])[0])
        if kind == "visit" and flat(item.get("rows")):
            spot = (flat(item.get("at")) + [100, 110])[:2] if len(flat(item.get("at"))) >= 2 else [100, 110]
            place = [min(width - 1, max(0, round(spot[0] * width / 1000))), min(height - 1, max(0, round(spot[1] * height / 1000)))]
            action["points"] = [[*place, int(n)] for n in flat(item["rows"])[:8]]
        elif kind == "visit" and item.get("texts"):
            names = item["texts"] if isinstance(item["texts"], list) else [item["texts"]]
            action["points"] = [str(name).strip() for name in names[:8]]
        elif "points" in fields:
            spots = [flat(p) for p in item.get("points") or [] ]
            if len(spots) > 1 and all(len(p) == 1 for p in spots):
                spots = [spots[i] + spots[i + 1] for i in range(0, len(spots) - 1, 2)]
            if not spots or any(len(p) != 2 or not all(0 <= n <= 1000 for n in p) for p in spots):
                raise ValueError("visit cần points=[[x,y],...] trên thang 0-1000.")
            action["points"] = [[min(width - 1, round(x * width / 1000)), min(height - 1, round(y * height / 1000))] for x, y in spots[:6]]
        if kind == "set":
            spot = [] if action.get("text") or item.get("text") else flat(item.get("at"))[:2]
            if spot and not all(0 <= n <= 1000 for n in spot):
                raise ValueError("at ngoài thang 0-1000.")
            action["spot"] = [min(s - 1, round(n * s / 1000)) for n, s in zip(spot, (width, height))]
        if "to_x" in fields:
            spot = flat(item.get("to")) or flat(item.get("to_x")) + flat(item.get("to_y"))
            if len(spot) < 2 or not all(0 <= n <= 1000 for n in spot[:2]):
                raise ValueError("drag cần to=[x,y] trên thang 0-1000.")
            action["to_x"], action["to_y"] = min(width - 1, round(spot[0] * width / 1000)), min(height - 1, round(spot[1] * height / 1000))
        if "text" in fields:
            action["text"] = item.get("text") if isinstance(item.get("text"), str) else str(item.get("text") or "")
        if "values" in fields:
            values = item.get("values")
            action["values"] = ["" if v is None else str(v) for v in (values if isinstance(values, list) else [values])]
        if "keys" in fields:
            keys = item.get("keys") or item.get("key") or item.get("text") or []
            action["keys"] = [k.strip() for k in re.split(r"[+\s]+", keys) if k.strip()] if isinstance(keys, str) else [str(k) for k in keys]
        if "dy" in fields:
            amount = (flat(item.get("dy")) or [5])[0]
            action["dy"] = int(max(-20, min(20, amount if abs(amount) <= 20 else amount / 100))) or 1
        if "seconds" in fields:
            action["seconds"] = min(3, max(0, (flat(item.get("seconds")) or [1])[0]))
        actions.append(action)
    while actions and actions[-1]["type"] == "look":
        actions.pop()
    return actions


def validate_actions(actions: list) -> None:
    if not isinstance(actions, list) or len(actions) > 14:
        raise ValueError("actions cần là mảng tối đa 14 thao tác.")
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if not isinstance(kind, str) or kind not in ACTION_FIELDS:
            raise ValueError("type phải thuộc " + ", ".join(ACTION_FIELDS))
        fields = ACTION_FIELDS[kind]
        if set(action) != fields | {"type"}:
            raise ValueError(f"{kind} cần đúng các trường {sorted(fields)} ngoài type.")
        for key in fields & {"x", "y", "to_x", "to_y"}:
            if type(action[key]) is not int or not 0 <= action[key] < 8192:
                raise ValueError("Tọa độ không hợp lệ.")
        if "n" in fields and not 1 <= action["n"] <= 200:
            raise ValueError(f"{kind} cần n là số thứ tự từ 1.")
        if kind == "key":
            keys = action["keys"]
            if not isinstance(keys, list) or not 1 <= len(keys) <= 5 or not all(
                isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_]+", key) for key in keys
            ):
                raise ValueError("keys là mảng tên phím, ví dụ ['ctrl','a'] hoặc ['Tab'].")
        if kind == "visit" and not all(p and len(p) <= 120 if isinstance(p, str) else all(type(n) is int and 0 <= n < 8192 for n in p) for p in action["points"]):
            raise ValueError("points hoặc texts không hợp lệ.")
        if kind == "set":
            if not 1 <= len(action["values"]) <= 12:
                raise ValueError("set cần values là mảng 1-12 giá trị.")
            for value in action["values"]:
                if value.startswith("=") and not re.match(r"=[A-Za-z0-9]", value):
                    raise ValueError(f"Mục {value!r} bắt đầu bằng chữ có dấu nên không gõ chọn được. Dùng '+n' với n là số mục cần đi xuống từ mục đang chọn.")
        if kind in ("type", "fill", "find", "open", "set") and not (kind == "set" and len(action["spot"]) == 2) and (not isinstance(action["text"], str) or not 0 < len(action["text"]) <= 4000):
            raise ValueError("text cần từ 1 đến 4000 ký tự.")
        if kind in ("fill", "find", "open", "set") and ("\n" in action["text"] or "\r" in action["text"]):
            raise ValueError("Chữ cần tìm hoặc fill chỉ một dòng. Ô nhiều dòng: dùng set, hoặc click rồi type.")
        if kind == "scroll" and (type(action["dy"]) is not int or not 1 <= abs(action["dy"]) <= 20):
            raise ValueError("dy là số nấc cuộn có dấu từ 1 đến 20.")
        if kind == "wait" and (type(action["seconds"]) not in (int, float) or not 0 <= action["seconds"] <= 3):
            raise ValueError("seconds cần từ 0 đến 3.")


# This script runs in the task container. Only screenshot data leaves the desktop.
_SCREEN = r"""
import base64, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

url, display, token_path, raw = sys.argv[1:]
os.environ['DISPLAY'] = display
actions = json.loads(raw)

def http(path, data=None):
    token = Path(token_path).read_text().strip()
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    request = urllib.request.Request(url + '/v1/' + path, data, headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise ValueError(f'HTTP {error.code} ' + error.read(300).decode('utf8', 'replace'))

def x11(a):
    def mouse(*args):
        subprocess.run(['xdotool', *map(str, args)], stdout=subprocess.DEVNULL, check=True, timeout=10)
    kind = a['type']
    if 'x' in a:
        mouse('mousemove', a['x'], a['y'])
    if kind in ('click', 'double_click'):
        mouse('click', '--repeat', 2 if kind == 'double_click' else 1, '1')
    elif kind == 'scroll':
        mouse('click', '--repeat', abs(a['dy']), '5' if a['dy'] > 0 else '4')
    elif kind == 'key':
        names = {'tab':'Tab', 'enter':'Return', 'return':'Return', 'escape':'Escape', 'esc':'Escape',
                 'delete':'Delete', 'backspace':'BackSpace', 'home':'Home', 'end':'End',
                 'pageup':'Page_Up', 'pagedown':'Page_Down', 'up':'Up', 'down':'Down',
                 'left':'Left', 'right':'Right'}
        keys = [names.get(k.lower(), k) for k in a['keys']]
        # ['Down', 'Down'] means two presses, only a leading modifier makes a combination.
        combined = keys[0].lower() in ('ctrl', 'control', 'alt', 'shift', 'super')
        mouse('key', '--clearmodifiers', *(['+'.join(keys)] if combined else keys))
    elif kind == 'type':
        text = a['text']
        if text.isascii() and len(text) <= 120 and '\n' not in text:
            mouse('type', '--delay', '15', '--', text)
        else:
            subprocess.run(['xclip','-selection','clipboard'], input=text.encode(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            mouse('key','--clearmodifiers','ctrl+v')
    elif kind == 'drag':
        mouse('mousedown', 1)
        try:
            mouse('mousemove', a['to_x'], a['to_y'])
        finally:
            mouse('mouseup', 1)
    elif kind == 'wait':
        time.sleep(a['seconds'])

def gestures(action):
    if action['type'] == 'find':
        return [{'type':'key', 'keys':['ctrl','f']},
                {'type':'key', 'keys':['ctrl','a']},
                {'type':'type', 'text':action['text']},
                {'type':'wait', 'seconds':0.3}]
    if action['type'] != 'fill':
        return [action]
    # Single-line fields. Home + Shift-End also works in Tk entries whose
    # Control-a binding moves the caret rather than selecting all text.
    return [{'type':'click', 'x':action['x'], 'y':action['y']},
            {'type':'key', 'keys':['Home']},
            {'type':'key', 'keys':['shift','End']},
            {'type':'key', 'keys':['BackSpace']},
            {'type':'type', 'text':action['text']}]

def shot():
    return http('screenshot') if url else subprocess.check_output(['import','-window','root','png:-'])

def step(gesture):
    if url and gesture['type'] == 'scroll' and abs(gesture['dy']) > 10:
        # The service refuses more than ten notches at once.
        half = gesture['dy'] // 2
        step(gesture | {'dy': half})
        return step(gesture | {'dy': gesture['dy'] - half})
    if url:
        result = json.loads(http('action', json.dumps(gesture).encode()))
        if not result.get('ok'):
            raise ValueError(str(result)[:250])
    else:
        x11(gesture)

STARTED = time.time()

def late():
    # The command is killed at 100 seconds and would lose every picture taken so far.
    return time.time() - STARTED > 62

def tiny(image):
    # 96x54 grey picture, enough to tell whether two screens show the same page.
    return subprocess.run(['convert', 'png:-', '-resize', '96x54!', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout

def alike(a, b, share=0.012):
    a, b = tiny(a), tiny(b)
    return len(a) == len(b) > 0 and sum(abs(x - y) > 14 for x, y in zip(a, b)) <= share * len(a)

def scan(x, y, most):
    # Whole page from the top: picture, wheel down, until nothing moves.
    top = shot()
    step({'type': 'scroll', 'x': x, 'y': y, 'dy': -10})
    time.sleep(0.2)
    if shot() != top:
        for _ in range(2):
            step({'type': 'scroll', 'x': x, 'y': y, 'dy': -20})
    found = [settled()]
    while len(found) < most:
        step({'type': 'scroll', 'x': x, 'y': y, 'dy': 4})
        time.sleep(0.25)
        now = settled(1.5)
        if now == found[-1] or alike(now, found[-1], 0.0015):
            break
        found.append(now)
    return found

def matches(image):
    # Boxes that Chromium paints behind search matches: orange for the active one, yellow for the others. In page order.
    size = subprocess.run(['identify', '-format', '%w %h', 'png:-'], input=image, capture_output=True, text=False).stdout.split()
    raw = subprocess.run(['convert', 'png:-', '-depth', '8', 'rgb:-'], input=image, capture_output=True).stdout
    width, boxes = int(size[0]), []
    for active, colour in ((True, b'\xff\x96\x32'), (False, b'\xff\xff\x00')):
        rows, at = {}, raw.find(colour)
        while at >= 0:
            if at % 3 == 0:
                rows.setdefault(at // 3 // width, []).append(at // 3 % width)
            at = raw.find(colour, at + 1)
        mine = []
        for y in sorted(rows):
            runs = []
            for x in rows[y]:
                if runs and x - runs[-1][-1] <= 14:
                    runs[-1].append(x)
                else:
                    runs.append([x])
            for run in runs:
                box = next((b for b in mine if y - b['low'] <= 3 and run[0] <= b['right'] and run[-1] >= b['left']), None)
                if box is None:
                    box = {'top': y, 'left': run[0], 'right': run[-1], 'low': y, 'points': [], 'active': active}
                    mine.append(box)
                box['low'], box['left'], box['right'] = y, min(box['left'], run[0]), max(box['right'], run[-1])
                box['points'] += [(x, y) for x in run]
        boxes += [b for b in mine if len(b['points']) >= 20 and b['low'] - b['top'] >= 7]
    for box in boxes:
        cx, cy = (box['left'] + box['right']) / 2, (box['top'] + box['low']) / 2
        box['spot'] = min(box['points'], key=lambda p: abs(p[0] - cx) + 2 * abs(p[1] - cy))
        # A whole label (button, link, cell) has no letters next to it: the columns there hold one colour each.
        def bare(column):
            if not 0 <= column < width:
                return True
            return len({raw[3 * (row * width + column):3 * (row * width + column) + 3] for row in range(box['top'] + 2, box['low'] - 1)}) <= 1
        right = all(bare(box['right'] + gap) for gap in range(2, 9))
        left = all(bare(box['left'] - gap) for gap in range(2, 9))
        # A menu entry may have an icon in front of its words.
        menu = box['top'] < 170 or box['right'] < 230
        box['rank'] = 0 if right and (left or menu) else 1 if right else 2
    return sorted(boxes, key=lambda b: (b['top'] // 8, b['left']))

def locate(text, label=False, skip=0):
    # Ctrl+F, read where the matches are, close the bar. The active match stays selected, so Tab goes to the next field.
    # With label=True a match that is a whole label wins over one inside a longer text, and `skip` passes over those already tried.
    step({'type': 'key', 'keys': ['ctrl', 'f']})
    step({'type': 'type', 'text': text})
    time.sleep(0.2)
    def seen():
        found = matches(shot())
        return sorted(found, key=lambda b: b['rank']) if label else [b for b in found if b['active']]
    found, end = [], time.time() + 2
    while not found and time.time() < end:
        time.sleep(0.3)
        found = seen()
    for turn in (-20, 6, 10, 10, 10, 10):
        # Chromium does not always scroll to its match, and a toolbar on top of the page can cover it.
        # Long lists load more rows near their end: Enter searches the page again.
        if not found:
            step({'type': 'scroll', 'x': 640, 'y': 420, 'dy': turn})
            time.sleep(0.4)
            found = seen()
            if not found and turn > 0:
                step({'type': 'key', 'keys': ['Return']})
                time.sleep(0.4)
                found = seen()
    for _ in range(4 if label and found and found[0]['rank'] else 0):
        # Only parts of longer texts here. The label may stand further down.
        step({'type': 'key', 'keys': ['Return']})
        time.sleep(0.3)
        found = seen() or found
        if not found[0]['rank']:
            break
    if found and not label:
        # Tab leaves from the active match, and the search may have started below the wanted label: a column title often
        # repeats the words of a filter above it. Move to the first whole label in sight.
        every = matches(shot())
        now = next((k for k, b in enumerate(every) if b['active']), None)
        best = min(range(len(every)), key=lambda k: (every[k]['rank'] > 1, k), default=None)
        if now is not None and best is not None and best != now:
            for _ in range(min(6, abs(best - now))):
                step({'type': 'key', 'keys': ['Return'] if best > now else ['shift', 'Return']})
            time.sleep(0.3)
            found = seen() or found
    step({'type': 'key', 'keys': ['Escape']})
    if not found:
        raise ValueError(f'không thấy chữ {text!r} trên trang đang mở (chưa bấm gì)')
    if skip >= len(found):
        raise ValueError(f'đã bấm mọi chỗ có chữ {text!r} mà màn hình không đổi. Nút có thể đang khóa, hoặc bấm theo tọa độ')
    time.sleep(0.15)
    return found[skip]['spot']

def tabs(image):
    # One row of grey values through the middle of the tab strip, and the number of tabs. Tabs stand 236 pixels apart while they are few.
    strip = subprocess.run(['convert', 'png:-', '-crop', '1130x24+0+8', '+repage', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
    columns = [strip[x::1130] for x in range(1130)]
    last = max((x for x in range(1130) if columns[x] != columns[1129]), default=0)
    return columns, max(1, round((last - 50) / 236))

def new_tab(text):
    # A record opened in its own tab leaves the list, its filter and its scroll position as they are.
    x, y = locate(text, True)
    before = settled()
    columns, count = tabs(before)
    if count > 3:
        # More tabs would get narrower and hide where the new one stands. Close the oldest one that is not in use.
        light = [sum(sum(c) for c in columns[45 + 236 * k:245 + 236 * k]) for k in range(count)]
        active = light.index(max(light)) + 1
        victim = 3 if active == 2 else 2
        for keys in (['ctrl', str(victim)], ['ctrl', 'w'], ['ctrl', str(active - (active > victim))]):
            step({'type': 'key', 'keys': keys})
            time.sleep(0.25)
        before = settled()
        columns, count = tabs(before)
    step({'type': 'click', 'x': x, 'y': y, 'button': 'middle'})
    time.sleep(0.6)
    now, more = tabs(shot())
    if more <= count:
        return None, before, (x, y)
    # The new tab stands where the strip starts to differ.
    first = next((n for n in range(1130) if now[n] != columns[n]), 1130)
    place = min(more, max(2, (first - 26) // 236 + 1))
    step({'type': 'key', 'keys': ['ctrl', str(place)]})
    time.sleep(0.6)
    return settled(3), before, (x, y)

def leave_tab(before):
    step({'type': 'key', 'keys': ['ctrl', 'w']})
    time.sleep(0.4)
    if not alike(settled(), before, 0.05):
        step({'type': 'key', 'keys': ['ctrl', '1']})
        time.sleep(0.3)

def reach(target):
    x, y = target
    step({'type': 'click', 'x': x, 'y': y})
    time.sleep(0.6)

def reacted(before, after, x, y):
    # Did anything change apart from the clicked words themselves (they lose their highlight) and the status line?
    width = 1280
    a, b = (subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=i, capture_output=True).stdout for i in (before, after))
    for row in range(0, 660):
        one, two = a[row * width:(row + 1) * width], b[row * width:(row + 1) * width]
        if abs(row - y) <= 25:
            left, right = max(0, x - 250), x + 250
            one, two = one[:left] + one[right:], two[:left] + two[right:]
        if one != two:
            return True
    return False

def left_behind(before, after, y):
    # The focus ring darkens the rows it enters and lightens those it leaves. Was the field it left the nearer one?
    width = 1280
    a, b = (subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=i, capture_output=True).stdout for i in (before, after))
    groups = []
    for row in range(90, 660):
        one, two = a[row * width:(row + 1) * width], b[row * width:(row + 1) * width]
        if one != two:
            if not groups or row - groups[-1][1] > 3:
                groups.append([row, row, 0])
            groups[-1][1] = row
            groups[-1][2] += sum(two) - sum(one)
    left = [abs((g[0] + g[1]) / 2 - y) for g in groups if g[2] > 0]
    entered = [abs((g[0] + g[1]) / 2 - y) for g in groups if g[2] < 0]
    return bool(left and entered) and min(left) + 12 < min(entered)

def near(before, after, y):
    # Did the focus ring appear on the line of the anchor? Otherwise Tab started from another place of the page.
    width = 1280
    a, b = (subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=i, capture_output=True).stdout for i in (before, after))
    changed = [row for row in range(90, 660) if a[row * width:(row + 1) * width] != b[row * width:(row + 1) * width]]
    return bool(changed) and min(abs(row - y) for row in changed) <= 60

def fill_in(text, values, spot):
    if spot:
        step({'type': 'click', 'x': spot[0], 'y': spot[1]})
        step({'type': 'key', 'keys': ['esc']})  # a list that the click may have opened
    else:
        x, y = locate(text)
        before = settled()
        step({'type': 'key', 'keys': ['tab']})
        time.sleep(0.2)
        after = shot()
        if left_behind(before, after, y):
            # The caret already stood in the field of this label (a dialog puts it there) and Tab moved it on.
            step({'type': 'key', 'keys': ['shift', 'tab']})
        elif not near(before, after, y):
            # Tab started from somewhere else. A click on the label puts the caret in its field, or at least next to it.
            step({'type': 'click', 'x': x, 'y': y})
            time.sleep(0.3)
            now = shot()
            if not near(before, now, y):
                step({'type': 'key', 'keys': ['tab']})
                time.sleep(0.2)
                if not near(now, shot(), y):
                    raise ValueError(f'con trỏ không vào được ô cạnh chữ {text!r}, chưa điền gì. Dùng set với at là tọa độ của ô')
    for number, value in enumerate(values):
        if number:
            step({'type': 'key', 'keys': ['tab']})
        if value.startswith('='):
            # Letters typed one by one select an option of a closed list.
            for letter in value[1:]:
                name = {' ': 'space'}.get(letter, letter)
                if not name.isascii():
                    break
                step({'type': 'key', 'keys': [name]})
        elif value.startswith('+') and value[1:].isdigit():
            for _ in range(min(30, int(value[1:]))):
                step({'type': 'key', 'keys': ['Down']})
        elif not any(values) and number == 0:
            step({'type': 'key', 'keys': ['ctrl', 'a']})
            step({'type': 'key', 'keys': ['delete']})
            step({'type': 'key', 'keys': ['tab']})
        elif value:
            step({'type': 'key', 'keys': ['ctrl', 'a']})
            step({'type': 'type', 'text': value})
        time.sleep(0.12)
    if values[-1] and not values[-1].startswith(('=', '+')):
        # Many filters and checks run only when the caret leaves the field.
        step({'type': 'key', 'keys': ['tab']})

def troughs(image, down=False):
    # Free part of the scroll bars of a window toolkit: long thin runs of one grey. [(from, to, middle across)]
    size = subprocess.run(['identify', '-format', '%w %h', 'png:-'], input=image, capture_output=True).stdout.split()
    width, height = int(size[0]), int(size[1])
    raw = subprocess.run(['convert', 'png:-', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
    open_runs, found = {}, []
    for across in range((width if down else height) + 1):
        line = raw[across::width] if down else raw[across * width:(across + 1) * width]
        now = {m.span() for m in re.finditer(b'\xb3{25,}', line)} if across < (width if down else height) else set()
        for span in [k for k in open_runs if k not in now]:
            thick = across - open_runs.pop(span)
            if 6 <= thick <= 25:
                found.append((*span, across - thick // 2 - 1))
        for span in now:
            open_runs.setdefault(span, across)
    return found

def press(name, times=1):
    for _ in range(times):
        step({'type': 'key', 'keys': [name]})
        time.sleep(0.04)

def go_row(x, y, n, last=None):
    # Select row n of a list by keyboard. Pointing at one of many thin rows often hits its neighbour.
    if last is None:
        for shift in (0, -20, 20, -40, 40, 60):
            step({'type': 'click', 'x': x, 'y': max(0, y + shift)})
            now = settled(1.2)
            press('Down')
            lower = settled(1.2)
            press('Up')
            if lower != now or settled(1.2) != lower:
                break
        else:
            raise ValueError('at không nằm trên danh sách nào chọn được bằng phím. Đưa at vào giữa các dòng, hoặc click theo tọa độ')
        now = settled(1.2)
        for _ in range(40):
            press('Up', 5)
            time.sleep(0.1)
            before, now = now, settled(1.2)
            if now == before:
                break
        last = 1
    if n != last:
        press('Down' if n > last else 'Up', abs(n - last) - 1)
        before = settled(1.5)
        press('Down' if n > last else 'Up')
        time.sleep(0.15)
        if settled(1.5) == before:
            raise ValueError(f'danh sách không có dòng {n}, đang đứng ở dòng cuối, chưa bấm nút nào')

def pick(x, y, n):
    # The wheel over a closed list box changes its value one by one. Over anything else it does no harm.
    for shift in (0, -10, 10, -20, 20, -30, 30):
        spot = {'type': 'scroll', 'x': x, 'y': max(0, y + shift)}
        step(spot | {'dy': -20})
        time.sleep(0.15)
        first = shot()
        step(spot | {'dy': 1})
        time.sleep(0.15)
        if shot() != first:
            step(spot | {'dy': -20})
            if n > 1:
                step(spot | {'dy': n - 1})
            return
    raise ValueError('at không nằm trên hộp xổ nào, chưa chọn gì')

def whole(image, clicked):
    # A record wider or taller than its frame: page to the hidden part with the scroll bars and join the pictures side by side.
    parts, left = [image], None
    def page(bar, down):
        x, y = (bar[2], bar[1] - 3) if down else (bar[1] - 3, bar[2])
        for _ in range(4):
            step({'type': 'click', 'x': x, 'y': y})
            time.sleep(0.06)
        time.sleep(0.25)
    def back(bar, down):
        x, y = (bar[2], bar[0] + 3) if down else (bar[0] + 3, bar[2])
        for _ in range(4):
            step({'type': 'click', 'x': x, 'y': y})
            time.sleep(0.06)
    undo = []
    across = [b for b in troughs(image) if b[0] > clicked]
    if across:
        page(across[0], False)
        parts.append(shot())
        moved = [b for b in troughs(parts[-1]) if b[2] == across[0][2]]
        if moved:
            left = max(0, moved[0][0] - 16)
            undo.append((moved[0], False))
    below = [b for b in troughs(parts[-1], True) if b[2] > clicked + 60]
    if below and (not across or abs(below[0][2] - across[0][1]) < 60):
        page(below[0], True)
        parts.append(shot())
        moved = [b for b in troughs(parts[-1], True) if b[2] == below[0][2]]
        if moved:
            undo.append((moved[0], True))
    for number, (bar, down) in enumerate(undo):
        back(bar, down)
        if len(undo) == 2 and number == 0:
            parts.append(shot())  # lower left quarter
    if len(parts) == 1:
        return image
    folder = Path(tempfile.mkdtemp())
    names = []
    for number, part in enumerate(parts):
        name = str(folder / f'{number}.png')
        Path(name).write_bytes(part)
        if number:
            subprocess.run(['convert', name, '-crop', f'+{clicked + 60 if left is None else left}+0', '+repage', '-bordercolor', 'red', '-border', '3', name], check=True)
        names.append(name)
    return subprocess.run(['convert', *names, '+append', 'png:-'], capture_output=True, check=True).stdout

def visit(points, room):
    # Open each point, take what it shows, come back. On a page without navigation (row selection) nothing has to be undone.
    base, found, last = settled(), [], None
    for number, target in enumerate(points):
        apart = None
        if late():
            print(f'visit: hết thời gian của lượt này, mới mở {number} trong {len(points)} hồ sơ. Mở tiếp phần còn lại ở lượt sau.', file=sys.stderr)
            break
        try:
            if isinstance(target, str):
                try:
                    apart, listing, spot = new_tab(target)
                except ValueError:
                    if number:
                        raise
                    # Asked from another tab: the list stays in the first one.
                    step({'type': 'key', 'keys': ['ctrl', '1']})
                    time.sleep(0.5)
                    settled()
                    apart, listing, spot = new_tab(target)
            if len(target) == 3 and not isinstance(target, str):
                go_row(*target, last)
                last = target[2]
            elif not apart:
                reach(spot if isinstance(target, str) else target)
        except ValueError as problem:
            if len(target) == 2 and not isinstance(target, str):
                raise
            print(f'visit: {problem}', file=sys.stderr)
            if not isinstance(target, str):
                break
            continue
        now = apart or settled()
        found.append(now)
        if not url:
            found[-1] = whole(now, target[0])
        if not url or alike(now, base, 0.002):
            continue
        step({'type': 'scroll', 'x': 700, 'y': 400, 'dy': 6})
        time.sleep(0.25)
        lower = settled(1.5)
        if len(found) < room - (len(points) - number - 1) and lower != now and not alike(lower, now, 0.012):
            found.append(lower)
        if apart:
            leave_tab(listing)
            continue
        step({'type': 'key', 'keys': ['alt', 'left']})
        time.sleep(0.6)
        back = settled()
        if not alike(back, base, 0.03):
            step({'type': 'key', 'keys': ['ctrl', '1']})
            time.sleep(0.4)
            back = settled()
        if not isinstance(target, str) and not alike(back, base, 0.03) and number + 1 < len(points):
            print(f'visit dừng sau điểm {number + 1}: không quay lại được đúng trang ban đầu, xem ảnh cuối.', file=sys.stderr)
            break
    return found

def settled(limit=2.2):
    # Wait until two pictures in a row are equal, so a loading page is not read half drawn.
    end = time.time() + limit
    last = shot()
    while time.time() < end:
        time.sleep(0.3)
        now = shot()
        if now == last and len(now) > 5000:
            break
        last = now
    return last

frames = []
for index, action in enumerate(actions):
    if late():
        print(f'Hết thời gian của lượt này sau {index} thao tác, các thao tác từ số {index+1} CHƯA chạy.', file=sys.stderr)
        break
    try:
        if action['type'] == 'look':
            if len(frames) < 11:
                time.sleep(0.25)
                frames.append(settled())
            continue
        if action['type'] == 'scan':
            frames += scan(action['x'], action['y'], max(1, min(6, 11 - len(frames))))
            continue
        if action['type'] == 'open':
            # Links open in a tab of their own, so the page they stand on is never lost. Buttons get the normal click below.
            now, _, spot = new_tab(action['text'])
            for tried in range(0 if now else 4):
                # The same words may stand in a heading first. Plain text does nothing when clicked, so try the next match,
                # but only when the picture is the same as right before the click: a button that worked must not be followed by another.
                x, y = spot or locate(action['text'], True, tried)
                spot = None
                before = settled()
                step({'type': 'click', 'x': x, 'y': y})
                time.sleep(0.6)
                now = settled(3)
                if not reacted(before, now, x, y):
                    time.sleep(1)
                    now = settled(3)
                if reacted(before, now, x, y):
                    break
            if len(frames) < 11:
                frames.append(now)
            continue
        if action['type'] == 'set':
            fill_in(action['text'], action['values'], action['spot'])
            time.sleep(1.4)  # lists filter themselves a moment after typing
            if len(frames) < 11:
                frames.append(settled())
            continue
        if action['type'] in ('row', 'pick'):
            (go_row if action['type'] == 'row' else pick)(action['x'], action['y'], action['n'])
            time.sleep(0.2)
            continue
        if action['type'] == 'visit':
            frames += visit(action['points'], max(1, 11 - len(frames)))
            continue
        for gesture in gestures(action):
            step(gesture)
            time.sleep(0.12)
    except Exception as exc:
        print(f'Action {index+1} failed: {exc}. Check the new screen before retrying.', file=sys.stderr)
        break
time.sleep(0.35)
last = settled(5 if not actions else 2.2)
if not frames or last != frames[-1]:
    frames.append(last)
# The same picture twice in a row only costs tokens. The last one is the present state and stays.
kept = [image for image, following in zip(frames, frames[1:]) if image != following and not alike(image, following, 0.0002)] + frames[-1:]
for image in kept:
    print('BEGIN_IMAGE' + base64.b64encode(image).decode() + 'END_IMAGE')
"""


def png_url(raw: str) -> str:
    payload = "".join(raw.split())
    try:
        data = base64.b64decode(payload, validate=True)
    except binascii.Error as error:
        raise ValueError("Dữ liệu ảnh lỗi. Hãy chụp lại, không lặp thao tác.") from error
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(b"IEND\xaeB\x60\x82"):
        raise ValueError("Ảnh PNG thiếu dữ liệu, chụp lại mà không lặp thao tác.")
    return "data:image/png;base64," + payload


async def screen(environment: BaseEnvironment, desktop: Desktop, actions: list) -> tuple[str, list[str]]:
    """Run pixel actions. Returns every requested picture, the final state last."""
    validate_actions(actions)
    command = shlex.join(["python3", "-c", _SCREEN, desktop.url, desktop.display, desktop.token, json.dumps(actions)])
    result = await environment.exec(command, timeout_sec=100)
    if result.return_code or not result.stdout:
        raise ValueError((result.stderr or "Không chụp được màn hình.")[-500:])
    frames = [png_url(part) for part in re.findall(r"BEGIN_IMAGE(.*?)END_IMAGE", result.stdout, re.S)]
    if not frames:
        raise ValueError("Không chụp được màn hình.")
    # Harbor may merge stderr into stdout, so a failure message can stand between the pictures.
    said = (re.sub(r"BEGIN_IMAGE.*?END_IMAGE", "", result.stdout, flags=re.S) + (result.stderr or "")).strip()
    return said[-600:] or "Màn hình sau thao tác", frames
