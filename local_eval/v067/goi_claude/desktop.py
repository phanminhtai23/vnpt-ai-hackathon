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
    "row": {"x", "y", "n"}, "pick": {"x", "y", "n"}, "decide": {"text", "press", "reason", "label"},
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
            "press": {"type": "string", "description": "decide: chữ trên nút quyết định ở trang của hồ sơ, ví dụ Duyệt hoặc Từ chối. Trang không có nút đó mà có ô chọn và nút Lưu thì ghi cột=mục, ví dụ TT=TC"},
            "reason": {"type": "string", "description": "decide: mã lý do đúng theo quy chế, bỏ trống khi duyệt"},
            "label": {"type": "string", "description": "decide: nhãn của ô mã lý do, bỏ trống là Mã lý do"},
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


LINE = re.compile(r"[^\W\d_][^:=+\n]{2,45}: ?\S")


BODY = re.compile(r"\s*(?:nội dung|lời nhắn|tin nhắn|thân thư|body|message)\b", re.I)
HELLO = re.compile(r"\s*(?:kính (?:gửi|chào|thưa)|thân gửi|(?:xin )?chào|dear|hello)\b", re.I)
FIELD = re.compile(r"\s*(?:[=+].*|[A-ZĐ]{1,6}-[\w-]*\d[\w-]*|\S+@\S+|Re:.*)\s*", re.S)  # belongs to a field of its own


def joined(values, label=""):
    """Label lines such as 'Mã lý do: X' are the body of one letter. Models hand them over as values for separate fields.
    So are all lines from the greeting on, and everything meant for the field of the body."""
    start = 0 if BODY.match(label or "") else next((i for i, v in enumerate(values) if HELLO.match(v)), None)
    if start is not None and len(values) > start + 1 and not any(FIELD.fullmatch(v) for v in values[start:]):
        return [*values[:start], "\n".join(values[start:]).rstrip("\n")]
    out = []
    for value in values:
        if out and LINE.match(value) and LINE.match(out[-1].rsplit("\n", 1)[-1]) and not value.startswith("Re:") and not out[-1].startswith("Re:"):
            out[-1] += "\n" + value
        else:
            out.append(value)
    return out


def hasty(actions, browser) -> str:
    """Why this batch must not run: it commits something whose picture nobody has seen, or commits twice."""
    kinds = [a["type"] for a in actions]
    if not browser:
        for kind in ("row", "pick"):
            if kind in kinds and "click" in kinds[kinds.index(kind) + 1:]:
                return ("Sau row hoặc pick không được bấm nút trong CÙNG lượt, vì chưa nhìn thấy đúng dòng và đúng mã. Trong một lượt: bấm nút cho hồ sơ mà ảnh "
                        "cuối đang hiện ĐÚNG số phiếu và ĐÚNG mã trước, rồi row hồ sơ kế, pick mã của nó, look. Lượt sau nhìn ảnh rồi mới bấm.")
        return ""
    for before, after in zip(actions, actions[1:]):
        keys = [k.lower() for k in after.get("keys", [])]
        if before["type"] in ("click", "open") and "ctrl" in keys and "s" in keys:
            return "Vừa bấm nút vừa ctrl+s sẽ lưu hoặc gửi HAI lần. Chỉ dùng một cách: open đúng chữ trên nút."
    return ""


def balanced(text):
    """Close the brackets a model forgot: {"values": ["X"} becomes {"values": ["X"]}."""
    out, stack, quoted, escaped = [], [], False, False
    for char in text:
        if quoted:
            quoted = escaped or char != '"'
            escaped = char == "\\" and not escaped
        elif char == '"':
            quoted = True
        elif char in "[{":
            stack.append("]" if char == "[" else "}")
        elif char in "]}":
            if char not in stack:
                continue
            while stack[-1] != char:
                out.append(stack.pop())
            stack.pop()
        out.append(char)
    return "".join(out) + "".join(reversed(stack))


# Models sometimes write a Cyrillic letter that looks Latin. A browser refuses such a mail address.
_LOOKALIKE = str.maketrans("аеорсухіјАВЕКМНОРСТХІ", "aeopcyxijABEKMHOPCTXI")


def latin(text):
    return text if re.search(r"[б-джзи-нтф-щъ-яБГДЖЗИЛПФ-Я]", text) else text.translate(_LOOKALIKE)


def pixel_actions(raw, size) -> list:
    """Accept the many shapes models use for a point and convert the 0-1000 scale to pixels."""
    if isinstance(raw, str):
        text = raw.strip()
        try:
            raw = json.loads(text, strict=False)
        except ValueError:
            # Seen in real runs: y: 221 and y": 103 inside a quoted list.
            text = re.sub(r'\{\s*"(\w+)"\s*\}', r'{"type": "\1"}', text)  # {"look"}
            fixed = re.sub(r'([{,]\s*)"?([A-Za-z_]+)"?\s*:', r'\1"\2":', text)
            try:
                raw = json.loads(fixed, strict=False)
            except ValueError:
                raw = json.loads(balanced(text), strict=False)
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
        triple = kind.startswith("triple")
        if triple:
            kind = "click"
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
            action["text"] = latin(item.get("text") if isinstance(item.get("text"), str) else str(item.get("text") or ""))
            if kind == "open":
                action["text"] = re.sub(r"[uU](?=[uU])", "", action["text"])  # "Không duuyệt": no Vietnamese word has a double u
        if "values" in fields:
            values = item.get("values")
            action["values"] = joined(["" if v is None else latin(str(v)) for v in (values if isinstance(values, list) else [values])], str(item.get("text") or ""))
        if kind == "decide":
            action["text"] = action["text"].strip()
            for key in ("press", "reason", "label"):
                action[key] = latin(str(item.get(key) or "")).strip()
            action["press"] = re.sub(r"[uU](?=[uU])", "", action["press"])
            action["label"] = action["label"] or "Mã lý do"
        if "keys" in fields:
            keys = item.get("keys") or item.get("key") or item.get("text") or []
            action["keys"] = [k.strip() for k in re.split(r"[+\s]+", keys) if k.strip()] if isinstance(keys, str) else [str(k) for k in keys]
        if "dy" in fields:
            amount = (flat(item.get("dy")) or [5])[0]
            action["dy"] = int(max(-20, min(20, amount if abs(amount) <= 20 else amount / 100))) or 1
        if "seconds" in fields:
            action["seconds"] = min(3, max(0, (flat(item.get("seconds")) or [1])[0]))
        if kind in ("key", "type") and len(flat(item.get("at"))) == 2 and all(0 <= n <= 1000 for n in flat(item["at"])):
            # Models add the field to the key press. Without a click the keys would go to the field that has the caret.
            spot = flat(item["at"])
            actions.append({"type": "click", "x": min(width - 1, round(spot[0] * width / 1000)), "y": min(height - 1, round(spot[1] * height / 1000))})
        actions.append(action)
        if triple:
            actions.append({"type": "key", "keys": ["ctrl", "a"]})
    while actions and actions[-1]["type"] == "look":
        actions.pop()
    return actions


def validate_actions(actions: list) -> None:
    if not isinstance(actions, list) or len(actions) > 20:
        raise ValueError("actions cần là mảng tối đa 20 thao tác.")
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if not isinstance(kind, str) or kind not in ACTION_FIELDS:
            raise ValueError("type phải thuộc " + ", ".join(ACTION_FIELDS))
        fields = ACTION_FIELDS[kind]
        if set(action) - {"ask", "sure"} != fields | {"type"}:  # those two are notes of the harness itself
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
        if kind == "decide" and (not re.search(r"\d", action["text"]) or not action["press"] or any("\n" in action[k] or len(action[k]) > 80 for k in ("text", "press", "reason", "label"))):
            raise ValueError("decide cần text là mã một hồ sơ, press là chữ trên nút, reason là mã lý do khi từ chối.")
        if kind == "decide" and re.fullmatch(r"[A-ZĐ]{2,3}", action["press"]) and action["press"] != "OK":
            raise ValueError(f"press {action['press']!r} là mã của một mục trong hộp chọn, không phải chữ trên nút. Ghi press là TÊN CỘT=MỤC, đúng tên cột có hộp chọn đó, ví dụ TT={action['press']}. Gọi lại cả lượt.")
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

CHOSEN = [False]

def x11(a):
    def mouse(*args):
        subprocess.run(['xdotool', *map(str, args)], stdout=subprocess.DEVNULL, check=True, timeout=10)
    kind = a['type']
    chosen, CHOSEN[0] = CHOSEN[0], False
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
        if combined and [k.lower() for k in keys] in (['ctrl', 'a'], ['control', 'a']):
            # In these entry fields ctrl+a only moves the caret, and the new text would be added to the old one.
            mouse('key', '--clearmodifiers', 'ctrl+Home', 'ctrl+shift+End')
            CHOSEN[0] = True
        else:
            mouse('key', '--clearmodifiers', *(['+'.join(keys)] if combined else keys))
    elif kind == 'type':
        text = a['text']
        if chosen:
            # Pasting does not replace the selected text in every toolkit.
            mouse('key', '--clearmodifiers', 'BackSpace')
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

# Where the pointer stands and what put it there.
POINTER = [0, 0, '']

def step(gesture):
    if 'x' in gesture:
        POINTER[:] = [gesture['x'], gesture['y'], 'left' if gesture['type'] == 'click' and gesture.get('button', 'left') == 'left' else 'free']
    elif 'ctrl' in gesture.get('keys', []):
        POINTER[2] = 'free'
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

def rest(seconds):
    # The browser service itself waits 0.4 seconds after every gesture, that counts.
    time.sleep(max(0.03, seconds - 0.4) if url else seconds)

def late():
    # The command is killed at 100 seconds and would lose every picture taken so far.
    return time.time() - STARTED > 62

def tiny(image):
    # 96x54 grey picture, enough to tell whether two screens show the same page.
    return subprocess.run(['convert', 'png:-', '-resize', '96x54!', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout

def dimmed(before, after):
    # A question over the page darkens everything around it by one and the same factor.
    a, b = tiny(before)[96 * 8:], tiny(after)[96 * 8:]  # without tabs and address bar
    shares = sorted(y / x for x, y in zip(a, b) if x > 60)
    if len(shares) < 2000:
        return False
    # The question itself covers up to half of the page and stays light.
    low = shares[len(shares) // 5]
    return 0.3 < low < 0.88 and sum(abs(s - low) < 0.05 for s in shares) > 0.4 * len(shares)

def alike(a, b, share=0.012):
    a, b = tiny(a), tiny(b)
    return len(a) == len(b) > 0 and sum(abs(x - y) > 14 for x, y in zip(a, b)) <= share * len(a)

def uncovered(image, force=False):
    # The picture without the pointer on top of a word. Right after a click the pointer stays: moving it would close a list that just opened.
    x, y, how = POINTER
    if not url or y < 90 or not how or how == 'left' and not force:
        return image
    left = max(0, x - 32)
    beside = subprocess.run(['convert', 'png:-', '-crop', f'76x26+{left}+{max(0, y - 3)}', '+repage', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
    width = min(76, 1280 - left)
    around = [v for n, v in enumerate(beside) if not 22 <= n % width < 52]
    if around and max(around) - min(around) < 24:
        return image  # nothing is written next to it
    # Between two icons of the toolbar. The wheel must not turn over the tab strip: there it changes to the next tab.
    step({'type': 'scroll', 'x': 1196, 'y': 62, 'dy': 1})
    return settled(1.5)

def scan(x, y, most):
    # Whole page from the top: picture, wheel down, until nothing moves.
    for _ in range(6):
        top = shot()
        step({'type': 'scroll', 'x': x, 'y': y, 'dy': -10})
        rest(0.2)
        if shot() == top:
            break
    seen = settled()
    found = [uncovered(seen)]
    while len(found) < most:
        step({'type': 'scroll', 'x': x, 'y': y, 'dy': 4})
        rest(0.25)
        now = settled(1.5)
        if now == seen or alike(now, seen, 0.0015):
            break
        seen = now
        found.append(uncovered(now))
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
        box['tight'] = not (bare(box['right'] + 2) and bare(box['right'] + 3))  # another sign follows at once: AB-12 found inside AB-123
        box['inner'] = not (bare(box['left'] - 2) and bare(box['left'] - 3))
        menu = box['top'] < 170 or box['right'] < 230
        box['rank'] = 0 if right and left else 0.5 if right and menu else 1 if right else 2
    return sorted(boxes, key=lambda b: (b['top'] // 8, b['left']))

SEEN = []  # every match of the words found last
HURRY = [False]  # only look at what is in sight, another place is tried next

LABEL = []  # left, top, right, bottom of the words found last

BESIDE = []  # the field filled right before this action. Its own button stands on the same line, other fields have buttons with the same words.

def own(box):
    return bool(BESIDE) and box['top'] - 10 <= BESIDE[1] <= box['low'] + 10 and box['left'] > BESIDE[0]

# How the last open left the page it was on: '' not at all, 'tab' for another tab, 'page' in the same tab.
WENT = ''

BUTTONS = [False]  # words on a button go before the same words in a heading

def raised(grey, box):
    # Is there an edge close to the words on all four sides, as a button has? A heading stands on the open page.
    height = len(grey) // 1280
    left, right, top, low = box['left'], box['right'], box['top'], box['low']
    if left < 40 or right > 1240 or top < 24 or low > height - 24:
        return False
    middle, centre = (top + low) // 2, (left + right) // 2
    inside = grey[middle * 1280 + left - 4]
    def edge(points):
        return all(abs(grey[y * 1280 + x] - inside) >= 8 for x, y in points)
    sides = [[[(left - d, y) for y in (middle - 4, middle, middle + 4)] for d in range(5, 34)], [[(right + d, y) for y in (middle - 4, middle, middle + 4)] for d in range(5, 34)],
             [[(x, top - d) for x in (centre - 8, centre, centre + 8)] for d in range(3, 20)], [[(x, low + d) for x in (centre - 8, centre, centre + 8)] for d in range(3, 20)]]
    return all(any(edge(points) for points in side) for side in sides)

def locate(text, label=False, skip=0, frames=False):
    # Ctrl+F, read where the matches are, close the bar. The active match stays selected, so Tab goes to the next field.
    # With label=True a match that is a whole label wins over one inside a longer text, and `skip` passes over those already tried.
    step({'type': 'key', 'keys': ['ctrl', 'f']})
    step({'type': 'type', 'text': text})
    rest(0.5)
    def seen():
        image = shot()
        found = matches(image)
        if BUTTONS[0] and found:
            grey = subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
            for box in found:
                box['button'] = raised(grey, box)
        return sorted(found, key=lambda b: (not own(b), not b.get('button'), b['rank'])) if label else [b for b in found if b['active']]
    found = seen()
    if frames and not found:
        # The active match can stand outside the window while the same words beside an input are in sight: a column title above, the
        # label of a form below. What is in sight is what was asked for.
        image = shot()
        near = [b for b in matches(image) if framed(image, [b], frames == 'chosen')]
        FIELDS[:] = framed(image, near, frames == 'chosen')[:3] if near else []
        if FIELDS:
            step({'type': 'key', 'keys': ['Escape']})
            time.sleep(0.15)
            SEEN[:] = near
            LABEL[:] = [near[0][side] for side in ('left', 'top', 'right', 'low')]
            return near[0]['spot']
    end = time.time() + (0.3 if WENT or HURRY[0] else 1.8)
    while not found and time.time() < end:
        time.sleep(0.25)
        found = seen()
    # When the page before this one is the likely place, do not search this one to its end.
    for turn in () if WENT or HURRY[0] else (-20, 7, 10, 10):
        # Chromium does not always scroll to its match, and a toolbar on top of the page can cover it.
        # Long lists load more rows near their end: Enter searches the page again.
        if not found:
            step({'type': 'scroll', 'x': 640, 'y': 420, 'dy': turn})
            rest(0.4)
            found = seen()
            if not found and turn > 0:
                step({'type': 'key', 'keys': ['Return']})
                rest(0.4)
                found = seen()
    for _ in range(2 if label and found and found[0]['rank'] else 0):
        # Only parts of longer texts here. The label may stand further down.
        step({'type': 'key', 'keys': ['Return']})
        rest(0.3)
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
            rest(0.3)
            found = seen() or found
    if frames:
        # The same words often stand in a heading or a table as well. The one with an input frame next to it is the label.
        # Matches below the edge of the window come into sight with Return.
        image, still = shot(), 0
        for _ in range(4):
            FIELDS[:] = framed(image, matches(image), frames == 'chosen')[:3]
            if FIELDS:
                break
            before = image
            step({'type': 'key', 'keys': ['Return']})
            rest(0.35)
            image = shot()
            still = still + 1 if alike(image, before, 0.01) else 0
            if image == before or still >= len(matches(image)):
                break  # Return only goes round the matches that were already in sight.
    step({'type': 'key', 'keys': ['Escape']})
    if not found:
        raise ValueError(f'không thấy chữ {text!r} trên trang đang mở (chưa bấm gì)')
    if skip >= len(found):
        raise ValueError(f'đã bấm mọi chỗ có chữ {text!r} mà màn hình không đổi. Đó là tiêu đề của một form đang hiện thì điền thẳng các ô bằng set, không cần bấm. Còn là nút thì nút đang khóa, hoặc bấm theo tọa độ')
    time.sleep(0.15)
    SEEN[:] = found
    LABEL[:] = [found[skip][side] for side in ('left', 'top', 'right', 'low')]
    return found[skip]['spot']

def tabs(image):
    # One row of grey values through the middle of the tab strip, and the number of tabs. Tabs stand 236 pixels apart while they are few.
    strip = subprocess.run(['convert', 'png:-', '-crop', '1130x24+0+8', '+repage', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
    columns = [strip[x::1130] for x in range(1130)]
    last = max((x for x in range(1130) if columns[x] != columns[1129]), default=0)
    return columns, max(1, round((last - 50) / 236))

def titled():
    # The words found last stand in a title. Text in lists is 16 to 19 pixels high there, the smallest title of a page 23.
    return any(b['low'] - b['top'] >= 21 for b in SEEN)

def new_tab(text):
    # A record opened in its own tab leaves the list, its filter and its scroll position as they are.
    x, y = locate(text, True)
    if CODE.fullmatch(text) and all(b.get('tight') for b in SEEN):
        raise ValueError(f'không có mã {text!r} trên trang đang mở, chữ đó chỉ là một phần của mã dài hơn')
    before = settled()
    columns, count = tabs(before)
    if count > 3 and CODE.fullmatch(text) and titled():
        return None, before, (x, y)  # the page of the record itself: no tab has to make room, least of all the list
    if count > 3:
        # More tabs would get narrower and hide where the new one stands. Close the oldest one that is not in use.
        light = [sum(sum(c) for c in columns[45 + 236 * k:245 + 236 * k]) for k in range(count)]
        active = light.index(max(light)) + 1
        victim = 3 if active == 2 else 2
        for keys in (['ctrl', str(victim)], ['ctrl', 'w'], ['ctrl', str(active - (active > victim))]):
            step({'type': 'key', 'keys': keys})
            rest(0.25)
        before = settled()
        columns, count = tabs(before)
    step({'type': 'click', 'x': x, 'y': y, 'button': 'middle'})
    rest(0.7)
    now, more = tabs(shot())
    if more <= count:
        return None, before, (x, y)
    # The new tab stands where the strip starts to differ.
    first = next((n for n in range(1130) if now[n] != columns[n]), 1130)
    place = min(more, max(2, (first - 26) // 236 + 1))
    step({'type': 'key', 'keys': ['ctrl', str(place)]})
    rest(0.6)
    return settled(3), before, (x, y)

CODE = re.compile(r'\s*([^\W\d_]{1,6}-)\d[\w-]*\s*')

LONG = [True]  # the list of the page goes on below the window

def misread(text):
    # The same words with one sign more or less. A model reads AB-7773 as AB-773 and lienhe@ as lienhel@, the search box of the browser does not.
    name, at, rest_ = text.partition('@')
    if at:
        near = [name[:i] + name[i + 1:] for i in range(len(name) - 1, -1, -1)] + [name[:i] + c + name[i:] for i, c in enumerate(name)]
        near += [name.replace(a, b, 1) for a, b in (('1', 'l'), ('l', '1'), ('i', 'l'), ('l', 'i'), ('0', 'o'), ('o', '0'), ('rn', 'm'), ('m', 'rn'), ('_', '-'), ('-', '_'), ('vv', 'w'))]
    else:
        near = [name[:i] + c + name[i:] for i, c in enumerate(name) if c.isdigit()] + [name[:i] + name[i + 1:] for i, c in enumerate(name) if c.isdigit() and name[i + 1:i + 2] == c]
    began, seen = time.time(), {}
    room = lambda: time.time() - began < min(16 if at else 26, 80 - (time.time() - STARTED))
    def there(words, again=False):
        # Does the page show exactly these words? None: only as a part of something longer.
        if words in seen:
            return seen[words]
        HURRY[0] = True
        try:
            for last in (not again, True):
                try:
                    locate(words, True)
                    break
                except ValueError:
                    if last:
                        seen[words] = False
                        return False
                    time.sleep(0.6)  # a long page needs a moment to scroll to its match
        finally:
            HURRY[0] = False
        seen[words] = True if not all(b.get('tight') or at and b.get('inner') for b in SEEN) else None
        return seen[words]
    found = []
    for other in dict.fromkeys(n + at + rest_ for n in near if n and n != name):
        if at and found or not room():
            break  # two addresses that differ in one sign do not stand on one page
        if there(other, not at and LONG[0]):
            found.append(other)
    if at or found:
        return found
    # A digit is missing or wrong somewhere else: AB-51812 read as AB-5182. The page has the code up to that place.
    size = next((n for n in range(len(name), 0, -1) if not name[n - 1].isdigit() or room() and there(name[:n]) is not False), 0)
    digits = dict.fromkeys([c for c in name if c.isdigit()] + list('0123456789'))
    for other in dict.fromkeys([name[:size] + d + name[size:] for d in digits] + [name[:size] + d + name[size + 1:] for d in digits if size < len(name)]):
        if found or not room():
            break
        if other != name and there(other):
            found.append(other)
    return found

def also_misread(codes):
    # One code of this batch was read wrong. The others come from the same picture, so look at them now and not one turn each.
    lines = []
    for code in codes:
        if time.time() - STARTED > 60:
            break
        HURRY[0] = True
        try:
            locate(code, True)
            if not all(b.get('tight') for b in SEEN):
                continue
        except ValueError:
            pass
        finally:
            HURRY[0] = False
        like = misread(code)
        if like:
            lines.append(f"Cũng ĐỌC NHẦM: trang không có {code}, trang có mã gần giống {', '.join(like)}. ")
    return ''.join(lines)

def record(text):
    # new_tab() for the code of a record, wherever its list is open. A code read wrong comes back with its column enlarged.
    code = CODE.fullmatch(text)
    if not code:
        return new_tab(text)
    count = tabs(settled())[1]
    problem = None
    for place in [0, *range(1, count + 1)] if count > 1 else [0]:
        if place:
            step({'type': 'key', 'keys': ['ctrl', str(place)]})
            rest(0.4)
        HURRY[0] = count > 1
        try:
            found = new_tab(text)
        except ValueError as failed:
            problem = failed
            continue
        finally:
            HURRY[0] = False
        if not found[0] and titled():
            return settled(), found[1], None  # the code is the title: this is the page of the record itself
        return found
    if count > 1:
        # Nowhere in sight. A long list shows the rest of its rows only when it is scrolled.
        step({'type': 'key', 'keys': ['ctrl', '1']})
        rest(0.4)
        try:
            return new_tab(text)
        except ValueError as failed:
            problem = failed
    step({'type': 'key', 'keys': ['ctrl', 'f']})
    step({'type': 'type', 'text': code[1]})
    rest(0.5)
    image = shot()
    near = [b for b in matches(image) if b['low'] - b['top'] < 21]
    step({'type': 'key', 'keys': ['Escape']})
    LONG[0] = len(near) >= 12
    like = misread(text) if near else []
    like = f". ĐỌC NHẦM MÃ: trang không có {text}, trang có mã gần giống {', '.join(like)}. Đối chiếu tên và số tiền để chọn đúng" if like else ''
    if near and len(frames) < 10:
        left, top = max(0, min(b['left'] for b in near) - 6), max(0, min(b['top'] for b in near) - 6)
        width, height = min(260, max(b['right'] for b in near) + 80 - left), min(330, max(b['low'] for b in near) + 6 - top)
        frames.append(subprocess.run(['convert', 'png:-', '-crop', f'{width}x{height}+{left}+{top}', '+repage', '-resize', '400%', 'png:-'], input=image, capture_output=True).stdout)
        raise ValueError(f'{problem}{like}. Có thể đã đọc nhầm một chữ số: có một ảnh phóng to cột mã, chép lại từng chữ số rồi sửa cả ghi chú và báo cáo')
    raise ValueError(f'{problem}{like}')

def leave_tab(before):
    step({'type': 'key', 'keys': ['ctrl', 'w']})
    rest(0.4)
    if not alike(settled(), before, 0.05):
        step({'type': 'key', 'keys': ['ctrl', '1']})
        rest(0.3)

def reach(target):
    x, y = target
    step({'type': 'click', 'x': x, 'y': y})
    rest(0.6)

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

def rings(before, after, x, y, gap=3):
    # Boxes that changed between two pictures, darker ones first: (change, top, bottom, left, right). The focus ring darkens the
    # field it enters and lightens the one it leaves. The words of the label itself only change their highlight, so they are left out.
    width = 1280
    a, b = (subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=i, capture_output=True).stdout for i in (before, after))
    if LABEL and x > 0:
        # The words themselves only lose their highlight, which would join them to the field next to them.
        a, (left, top, right, low) = bytearray(a), LABEL
        for row in range(max(0, top - 4), low + 5):
            a[row * width + max(0, left - 4):row * width + right + 5] = b[row * width + max(0, left - 4):row * width + right + 5]
        a = bytes(a)
    bands = []
    for row in range(88, 690):
        one, two = a[row * width:(row + 1) * width], b[row * width:(row + 1) * width]
        if one != two:
            if not bands or row - bands[-1][1] > 3:
                bands.append([row, row])
            bands[-1][1] = row
    found = []
    for band in bands:
        top, low = band
        columns = [c for c in range(width) if a[top * width + c:(low + 1) * width:width] != b[top * width + c:(low + 1) * width:width]]
        runs = []
        for c in columns:
            if runs and c - runs[-1][1] <= gap:
                runs[-1][1] = c
            else:
                runs.append([c, c])
        for left, right in runs:
            # A label, its field and a button can stand four pixels apart in one band. Each gets its own height.
            rows = [n for n in range(band[0], band[1] + 1) if a[n * width + left:n * width + right + 1] != b[n * width + left:n * width + right + 1]]
            top, low = rows[0], rows[-1]
            if low - top < 13 or right - left < 13 or (left <= x <= right and top <= y <= low and low - top < 26):
                continue
            change = sum(sum(b[r * width + left:r * width + right + 1]) - sum(a[r * width + left:r * width + right + 1]) for r in range(top, low + 1))
            found.append((change, top, low, left, right))
    return sorted(found)

def belongs(box, x, y):
    # A field stands to the right of its label on the same line, or right below it. Never above.
    _, top, low, left, right = box
    beside = top - 6 <= y <= low + 6 and right > x
    below = 0 <= top - y <= 45 and left <= x + 60 and right >= x - 60
    return beside or below

def field_at(grey, box):
    # Where to click to enter the text field of a label, found by its frame: right of the words, or below them and aligned with them.
    width, height = 1280, len(grey) // 1280
    def clear(x, y, most=100):
        # Length of the empty white run that starts at (x, y).
        n = 0
        while n < most and x + n < width and grey[y * width + x + n] >= 248:
            n += 1
        return n
    def boxed(x, y, edge):
        # The row of the upper line, 0 without one. A frame closes the empty area above and below. Beside a button there is only open page.
        # The side of a table cell goes on into the next row, the side of a field does not.
        upper = 0
        for way in (-1, 1):
            for r in range(y + way, max(6, min(height - 7, y + way * 130)), way):
                # Up to eight points may differ: the mouse pointer. The line starts at the side, the mark under a misspelt word does not.
                row = sorted(grey[r * width + x:r * width + x + 50])
                if row[41] < 236 and row[41] - row[4] <= 12 and max(grey[r * width + edge + 6:r * width + edge + 8]) < 236:
                    beyond = [r + way * d for d in (4, 5, 6)]
                    if any(all(grey[b * width + c] < grey[b * width + c + 7] - 10 for b in beyond) for c in range(edge - 1, edge + 3)):
                        return 0
                    upper = upper or r
                    break
            else:
                return 0
        return upper
    middle = (box['top'] + box['low']) // 2
    if box['rank'] == 2:
        # A tall field right beside its label ends above the foot of the letters and looks like more words. Look for its frame first.
        near = field_at(grey, {**box, 'rank': 1})
        if near:
            return near
        # The words found are only the beginning of the label: go on to its end, seven empty columns.
        blank, x = 0, box['right'] + 1
        while x < min(width - 1, box['right'] + 90) and blank < 7:
            column = [grey[y * width + x] for y in range(box['top'] + 2, box['low'] - 1)]
            blank = blank + 1 if max(column) - min(column) <= 12 else 0
            x += 1
        if blank < 7:
            return None
        box = {**box, 'right': x - blank}
    if middle + 9 >= height:
        return None
    x, end = box['right'] + 2, min(width - 70, box['right'] + 160)
    while x < end:
        line = grey[middle * width + x]
        # A tall field may end just below the words of its label, so the frame is searched above, around and below their middle.
        column = min(([grey[(middle + d) * width + x] for d in range(first, first + 13)] for first in (-6, -13, -1)), key=lambda c: max(c) - min(c))
        if line < 232 and max(column) - min(column) <= 12:
            for start in (x + 1, x + 2, x + 3):
                # The strip right under the upper line is empty even when the field is full of text.
                upper = boxed(start + 4, middle, x)
                # Between that line and the letters nothing crosses the edge of a field: lines of a toolbar above and of the task bar below are no frame.
                if upper and any(clear(start + 2, upper + d) >= 60 for d in (2, 3, 4)) and all(grey[r * width + start + 2] >= 236 for r in range(upper + 2, middle - 7)):
                    return start + 14, middle
        elif line < 150 and max(column) - min(column) > 60:
            return None  # other words come before any frame
        x += 1
    left = box['left']
    for y in range(box['low'] + 3, min(height - 14, box['low'] + 34)):
        row = grey[y * width + left + 6:y * width + left + 90]
        if row and max(row) < 232 and max(row) - min(row) <= 12:
            sides = [c for c in range(max(0, left - 6), left + 7) if max(grey[(y + d) * width + c] for d in range(5, 13)) < 232]
            if sides and any(clear(left + 8, y + d, 90) >= 80 for d in (4, 5)) and boxed(left + 10, y + 5, sides[0]):
                return left + 20, y + 12
            return None
    return None

def row_field(grey, box, chosen):
    # The first list (known by its arrow) or input to the right of the words, on the same line.
    width, height = 1280, len(grey) // 1280
    middle = (box['top'] + box['low']) // 2
    if not 24 < middle < height - 24:
        return None
    def edge(x, a, b):
        column = [grey[y * width + x] for y in range(a, b)]
        return max(column) - min(column) <= 14 and max(column) < 225 and min(grey[a * width + x - 3], grey[a * width + x + 3]) > max(column) + 12
    def level(y, a):
        row = sorted(grey[y * width + a:y * width + a + 10])
        return row[-2] < 225 and row[-2] - row[1] <= 14 and grey[y * width + a + 4] + 12 < max(grey[(y - 3) * width + a + 4], grey[(y + 3) * width + a + 4])
    def arrow(x, y):
        at = lambda dx, dy: grey[(y + dy) * width + x + dx]
        return (all(at(k - 3, k) < 150 and at(4 - k, k) < 150 for k in range(4)) and min(at(0, 0), at(1, 0), at(-3, -3), at(4, -3), at(-7, 0), at(8, 0), at(0, 7), at(-3, 4), at(4, 4)) > 170
                and any(edge(c, y - 3, y + 6) for c in range(x + 6, x + 20)))
    if chosen:
        for x in range(box['right'] + 10, width - 24):
            for y in range(middle - 7, middle + 6):
                if arrow(x, y):
                    return x, y + 1
        return None
    x = box['right'] + 6
    while x < width - 24:
        if edge(x, middle - 4, middle + 5):
            top = next((y for y in range(middle - 5, middle - 20, -1) if level(y, x + 5)), None)
            low = next((y for y in range(middle + 5, middle + 20) if level(y, x + 5)), None)
            if top and low and edge(x, top + 3, low - 2) and not any(edge(c, a, b) for a, b in ((top - 6, top - 2), (low + 3, low + 7)) for c in range(x - 1, x + 2)):
                far = next((c for c in range(x + 18, min(width - 4, x + 420)) if edge(c, middle - 4, middle + 5)), None)
                # A field is white inside, a button is grey or coloured. Clicking a button would send the form.
                if far and sorted(grey[middle * width + x + 4:middle * width + far - 3])[(far - x) // 2] >= 248:
                    return x + min(12, (far - x) // 2), middle
        x += 1
    return None

def framed(image, boxes, chosen=False):
    grey = subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=image, capture_output=True).stdout
    boxes = sorted(boxes, key=lambda b: b['rank'])
    near = [] if chosen else [spot for spot in (field_at(grey, box) for box in boxes) if spot]
    return near or [spot for spot in (row_field(grey, box, chosen) for box in boxes) if spot]

FIELDS = []

def enter(text, chosen):
    # Put the caret into the field of a label. Returns only when the picture proves it.
    FIELDS.clear()
    for again in range(2):
        x, y = locate(text, frames='chosen' if chosen else 'any')
        if FIELDS:
            BESIDE[:] = FIELDS.pop(0)
            step(dict(zip(('type', 'x', 'y'), ('click', *BESIDE))))
            rest(0.15)
            if chosen:
                step({'type': 'key', 'keys': ['esc']})  # the list that the click opened
                time.sleep(0.1)
            return
        before = settled()
        step({'type': 'key', 'keys': ['tab']})
        rest(0.2)
        after = shot()
        found = rings(before, after, x, y)
        if sum(b[2] - b[1] for b in found) < 380:
            break
        # The page scrolled to the field. Now that it is in sight, measure once more.
    def away(b):
        return max(0, b[1] - y, y - b[2]), max(0, b[3] - x)
    entered, left = (sorted(away(b) for b in found if (b[0] < 0) == dark and belongs(b, x, y)) for dark in (True, False))
    if entered and (not left or entered[0] <= left[0]):
        return
    if left:
        # The caret already stood in this field (a dialog puts it there) and Tab moved it on.
        step({'type': 'key', 'keys': ['shift', 'tab']})
        return
    # Tab started from another place. Click the label, then where its field should be.
    for dx, dy in ((0, 0), (0, 30), (130, 0), (0, 45)) if not re.search(r'\d{3}', text) else ():  # a code is a link, a click would leave the page
        now = shot()
        step({'type': 'click', 'x': min(1270, x + dx), 'y': min(680, y + dy)})
        rest(0.3)
        later = shot()
        if not alike(now, later, 0.12):
            # The words were part of a row that opens a record. Back to where they stand.
            step({'type': 'key', 'keys': ['alt', 'left']})
            rest(0.6)
            settled()
            break
        if any(b[0] < 0 and belongs(b, x, y) for b in rings(now, later, x, y)):
            return
        if (dx or dy) and later == now:
            continue
    raise ValueError(f'con trỏ không vào được ô cạnh chữ {text!r}, chưa điền gì. Dùng set với at là tọa độ của ô')

def known_address(value):
    # A mail cannot be called back. The address comes from a page, so one of the open pages shows it.
    if sees(value, False) or not sees('@' + value.partition('@')[2], False):
        return
    right = misread(value)
    if len(right) == 1:
        raise ValueError(f'ĐỌC NHẦM ĐỊA CHỈ: trang không có {value}, trang ghi {right[0]}. CHƯA điền gì. Dùng {right[0]}, sửa cả ghi chú')
    raise ValueError(f'trang này không có địa chỉ {value} mà có địa chỉ khác cùng tên miền. CHƯA điền gì. Chép lại đúng từng chữ địa chỉ trên trang. Nếu địa chỉ này lấy từ tài liệu khác thì gọi lại y như cũ')

def fill_in(text, values, spot):
    BESIDE.clear()
    for value in values if url and not spot and not SURE[0] else ():
        if re.fullmatch(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', value):
            known_address(value)
    if not spot and len(values) > 1 and not any(values[:-1]) and values[-1].startswith('=') and re.search(r'\d{3}', text):
        values = values[-1:]  # the list on the row of a code is found by its arrow, not by counting fields
    if spot and url and values[0].startswith(('=', '+')):
        # Pointed beside the only list of that line: take the list.
        grey = subprocess.run(['convert', 'png:-', '-resize', '1280x', '-colorspace', 'gray', '-depth', '8', 'gray:-'], input=shot(), capture_output=True).stdout
        line, lists = {'top': spot[1] - 8, 'low': spot[1] + 8, 'right': 10}, []
        while len(lists) < 3:
            arrow = row_field(grey, line, True)
            if not arrow:
                break
            lists.append(arrow)
            line = {**line, 'right': arrow[0] + 12}
        if len(lists) == 1:
            spot = list(lists[0])
    if spot:
        BESIDE[:] = spot
        step({'type': 'click', 'x': spot[0], 'y': spot[1]})
        if values[0].startswith(('=', '+')):
            step({'type': 'key', 'keys': ['esc']})  # the list that the click opened. In a text field Esc would close its dialog.
    else:
        enter(text, values[0].startswith(('=', '+')))
    for number, value in enumerate(values):
        if number:
            step({'type': 'key', 'keys': ['tab']})
        if value.startswith('=') and len(value) > 1:
            # Letters typed one by one select an option of a closed list.
            for letter in value[1:]:
                name = {' ': 'space'}.get(letter, letter)
                if not name.isascii():
                    break
                step({'type': 'key', 'keys': [name]} if name.isalnum() else {'type': 'type', 'text': name})
        elif value.startswith('+') and value[1:].isdigit():
            for _ in range(min(30, int(value[1:]))):
                step({'type': 'key', 'keys': ['Down']})
        elif value or not any(values) and number == 0:
            calm = shot() if number == 0 else None
            step({'type': 'key', 'keys': ['ctrl', 'a']})
            if calm:
                time.sleep(0.15)
                # A selected page turns blue behind every word. A selected field may redraw the letters of the page a shade lighter, which is nothing.
                everything = lambda: sum(b[2] - b[1] for b in rings(calm, shot(), -99, -99, 12) if abs(b[0]) > 20 * (b[2] - b[1] + 1) * (b[4] - b[3] + 1)) > 330
                lost = everything()
                while lost and not spot and FIELDS:
                    # What looked like the frame of a field was not one. Try the next place with the same label.
                    BESIDE[:] = FIELDS.pop(0)
                    step(dict(zip(('type', 'x', 'y'), ('click', *BESIDE))))
                    rest(0.15)
                    calm = shot()
                    step({'type': 'key', 'keys': ['ctrl', 'a']})
                    rest(0.15)
                    lost = everything()
                if lost:
                    raise ValueError('con trỏ không nằm trong ô nhập nào (Ctrl+A chọn cả trang), chưa điền gì. Đổi cách chỉ ô: text là nhãn sát ô, hoặc at là điểm giữa ô')
            step({'type': 'type', 'text': value} if value else {'type': 'key', 'keys': ['delete']})
        rest(0.1)
    if not values[-1].startswith(('=', '+')) and (values[-1] or not any(values)):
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
                apart, listing, spot = record(target)
                if apart and not spot:
                    found.append(uncovered(apart))
                    continue  # it was open already, and stays so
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
        found.append(uncovered(now, True))
        if not url:
            found[-1] = whole(now, target[0])
        if not url or alike(now, base, 0.002):
            continue
        step({'type': 'scroll', 'x': 700, 'y': 400, 'dy': 6})
        rest(0.25)
        lower = settled(1.5)
        if len(found) < room - (len(points) - number - 1) and lower != now and not alike(lower, now, 0.012):
            found.append(uncovered(lower))
        if apart:
            leave_tab(listing)
            continue
        step({'type': 'key', 'keys': ['alt', 'left']})
        rest(0.6)
        back = settled()
        if not alike(back, base, 0.03):
            step({'type': 'key', 'keys': ['ctrl', '1']})
            rest(0.4)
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
        time.sleep(0.2 if url else 0.3)
        now = shot()
        if now == last and len(now) > 5000:
            break
        last = now
    return last

def apply_choice(before):
    # Enter on a closed list only opens it. Some lists filter by themselves, others wait for the button on the same line.
    global WENT
    rest(1.0)
    if not alike(before, settled(), 0.03) or not BESIDE:
        return
    WENT = 'here'  # short searches
    try:
        for name in ('Lọc', 'Áp dụng'):
            try:
                x, y = locate(name, True)
            except ValueError:
                continue
            if own(dict(zip(('left', 'top', 'right', 'low'), LABEL))):
                step({'type': 'click', 'x': x, 'y': y})
                rest(0.6)
                settled(3)
                return
    finally:
        WENT = ''

def go(text):
    global WENT
    # Links open in a tab of their own, so the page they stand on is never lost. Buttons get the normal click below.
    try:
        now, _, spot = record(text)
    except ValueError:
        if not WENT or CODE.fullmatch(text):
            raise
        # The record before this one stands in front of the list both were asked from.
        back, WENT = ['ctrl', '1'] if WENT == 'tab' else ['alt', 'left'], ''
        step({'type': 'key', 'keys': back})
        rest(0.5)
        settled()
        now, _, spot = new_tab(text)
    WENT = 'tab' if now else ''
    now = now or hit(text, spot)
    if WENT and re.search(r'(?i)(?:^|\.)(?:pdf|png|jpe?g|docx?|xlsx?|csv|txt)\s*$', text):
        # The name of a file in a list opens the record that carries it. The file itself is a link on that page.
        HURRY[0] = True
        try:
            now = new_tab(text)[0] or now
        except ValueError:
            pass
        finally:
            HURRY[0] = False
    return now

def hit(text, spot=None):
    # An ordinary click on these words, for buttons.
    global WENT
    now = None
    for tried in range(4):
        # The same words may stand in a heading first. Plain text does nothing when clicked, so try the next match,
        # but only when the picture is the same as right before the click: a button that worked must not be followed by another.
        x, y = spot or locate(text, True, tried)
        spot = None
        before = settled()
        step({'type': 'click', 'x': x, 'y': y})
        rest(0.7)
        now = settled(3)
        if not reacted(before, now, x, y):
            time.sleep(1)
            now = settled(3)
        if reacted(before, now, x, y):
            if not alike(before, now, 0.12):
                # Another page, not a list or a message on the same one.
                WENT = '' if re.match(r'(?i)\s*(không duyệt|duyệt|từ chối|xác nhận|lưu|gửi|đồng ý|hủy|huỷ|xóa|xoá|tạo|cập nhật|lọc|tìm)', text) and len(text.split()) < 4 else 'page'
                now = uncovered(now, True)
            break
    return now

def push(text):
    # Press a button. Without a match that looks like one, the slower way that tries every match.
    BUTTONS[0] = True
    try:
        spot = locate(text, True)
    finally:
        BUTTONS[0] = False
    return hit(text, spot) if SEEN[0].get('button') and SEEN[0]['rank'] < 2 else go(text)

def sees(text, whole=True):
    # Is this label in sight right now? No scrolling, no long wait.
    HURRY[0] = True
    try:
        locate(text, True)
        return not whole or SEEN[0]['rank'] < 1
    except ValueError:
        return False
    finally:
        HURRY[0] = False

ASKS = ('Hủy', 'Hủy bỏ')

def write(label, reason):
    # The reason goes into a text field or into a closed list. False when no field of that name is in sight.
    if not sees(label, False):
        return False
    for value in (reason, '=' + reason):
        try:
            fill_in(label, [value], [])
            return True
        except ValueError as failed:
            problem = str(failed)
            if 'Ctrl+A' not in problem:
                break
    return False

SAME_BUTTON = (('từ chối', 'không duyệt', 'không chấp thuận', 'không phê duyệt', 'bác bỏ', 'không đồng ý'), ('duyệt', 'phê duyệt', 'chấp thuận', 'đồng ý', 'chấp nhận'))

def worded(name):
    # The rules say "từ chối", the button may say "Không duyệt". Another word counts only when this one is not in sight and that one is a button.
    others = next((g for g in SAME_BUTTON if name.strip().lower() in g), ())
    if not others or sees(name):
        return name
    BUTTONS[0] = True
    try:
        for other in others:
            other = other[0].upper() + other[1:]
            if other.lower() != name.strip().lower() and sees(other) and SEEN[0].get('button'):
                print(f'Nút trên trang ghi {other!r}, máy bấm nút đó thay cho {name!r}.', file=sys.stderr)
                return other
    finally:
        BUTTONS[0] = False
    return name

def decide(code, name, reason, label):
    # One record from its list to the saved state: open it, reason, button, and the question whether it is meant.
    room = lambda image: frames.append(image) if len(frames) < 11 else None
    try:
        go(code)
    except ValueError as failed:
        if 'phóng to' in str(failed):
            raise
        raise ValueError(f'{code}: không tab nào đang hiện mã này ({failed}). Danh sách hồ sơ đã bị thay bằng trang khác hoặc chưa lọc. Trong CÙNG MỘT lượt: open tên mục menu của danh sách đó, set ô trạng thái (hoặc ô tìm) để hiện các hồ sơ đang chờ, key Enter, rồi decide lại các hồ sơ chưa làm')
    field, chosen, value = name.partition('=')
    if chosen:
        # No buttons for the decision: a closed list on the page of the record, and one button that saves.
        fill_in(field.strip(), ['=' + value.strip()], [])
        rest(0.2)
        if reason and not write(label, reason):
            room(uncovered(shot()))
            raise ValueError(f'{code}: đã chọn {name} nhưng không thấy ô {label!r} để điền {reason}, CHƯA lưu. label phải là đúng tên cột hay nhãn của ô mã lý do trên ảnh')
        BESIDE.clear()
        room(settled())  # what is being saved
        before = shot()
        after = push('Lưu') or shot()
        room(uncovered(settled(3), True))
        if alike(before, after, 0.0005):
            raise ValueError(f'{code}: bấm Lưu mà trang không đổi, có thể CHƯA lưu. Nhìn ảnh cuối')
        print(f'{code}: đã chọn {name}{" " + reason if reason else ""} và bấm Lưu.', file=sys.stderr)
        return
    filled = bool(reason) and write(label, reason)
    if filled:
        BESIDE.clear()
    count = tabs(shot())[1]
    name = worded(name)
    try:
        page = push(name) or shot()
    except ValueError:
        if worded(name) == name:
            raise
        name = worded(name)  # the search has moved the page
        page = push(name) or shot()
    asked = tabs(page)[1] > count or sees('Xác nhận')
    if reason and not filled:
        if not write(label, reason):
            room(uncovered(shot()))
            raise ValueError(f'{code}: đã bấm {name!r} nhưng không thấy ô {label!r} để điền {reason}. Nhìn ảnh, điền rồi bấm xác nhận nếu trang còn hỏi')
        asked = True
    BESIDE.clear()
    if not asked:
        asked = any(sees(word) for word in ASKS) and sees(name)
    if asked:
        room(shot())  # what is being confirmed
        push('Xác nhận' if sees('Xác nhận') else name)
    room(uncovered(settled(3), True))
    BUTTONS[0] = True
    try:
        # The mark "Đã duyệt" has an edge too, but other letters stand right before the word.
        again = sees(name, False) and any(b.get('button') and b['rank'] < 1 for b in SEEN)
    finally:
        BUTTONS[0] = False
    if again:
        # Settled records lose their buttons. This one is still waiting, or its question is.
        raise ValueError(f'{code}: đã bấm {name!r} mà nút này vẫn còn trên trang, có thể CHƯA lưu. Nhìn trạng thái trên ảnh cuối, chưa đổi thì bấm lại theo ảnh rồi mới làm hồ sơ sau')
    print(f'{code}: đã {name}{" " + reason if reason else ""}, trang đã nhận.', file=sys.stderr)

def leaves(action):
    # Goes on to another record or tab.
    if action['type'] in ('visit', 'decide') or action['type'] == 'open' and re.search(r'\d', action['text']):
        return True
    keys = [k.lower() for k in action['keys']] if action['type'] == 'key' else []
    return 'ctrl' in keys and any(k.isdigit() or k in ('tab', 'r', 'pagedown', 'pageup') for k in keys) or 'alt' in keys and 'left' in keys or 'f5' in keys

SURE = [False]  # the address was questioned before and given again
unset = None
light = None  # the page right before the last click
frames = []
for index, action in enumerate(actions):
    if late() or index and action['type'] == 'decide' and time.time() - STARTED > 45:  # one record may take 35 seconds
        print(f'Hết thời gian của lượt này sau {index} thao tác, các thao tác từ số {index+1} CHƯA chạy.', file=sys.stderr)
        break
    try:
        earlier = actions[index - 1]['type'] if index else ''
        if url and action['type'] in ('wait', 'look') and earlier in ('open', 'set', 'visit', 'scan'):
            continue  # those already waited for a quiet screen and took its picture
        if url and action['type'] == 'wait' and index + 1 < len(actions) and actions[index + 1]['type'] in ('look', 'scan'):
            time.sleep(max(0.1, action['seconds'] - 0.6))  # without the round trip to the service
            continue
        if light and leaves(action):
            if dimmed(light, settled()):
                frames.append(shot())
                print(f'Dừng trước thao tác {index+1}: trang đang hiện HỘP HỎI LẠI sau nút vừa bấm, bỏ đi là CHƯA lưu gì. Nhìn ảnh cuối, điền ô nếu cần rồi bấm nút trong hộp. Thao tác {index+1} trở đi chưa làm.', file=sys.stderr)
                break
            light = None
        if url and action['type'] in ('click', 'double_click') and any(leaves(a) for a in actions[index + 1:]):
            light = shot()
        if action['type'] == 'look':
            if len(frames) < 11:
                time.sleep(0.25)
                frames.append(uncovered(settled()))
            continue
        if action['type'] == 'scan':
            frames += scan(action['x'], action['y'], max(1, min(6, 11 - len(frames))))
            continue
        if action['type'] == 'key' and earlier == 'set' and url and [k.lower() for k in action['keys']] in (['enter'], ['return']) and actions[index - 1]['values'][-1].startswith(('=', '+')):
            apply_choice(unset)
            continue
        if action['type'] != 'open' or earlier != 'set' or len(actions[index - 1]['values']) > 1:
            BESIDE.clear()
        if action['type'] == 'decide':
            decide(action['text'], action['press'], action['reason'], action['label'])
            continue
        if action['type'] == 'open':
            stood = shot() if url else None
            now = go(action['text'])
            if len(frames) < 11:
                frames.append(uncovered(now))
            coming = str(actions[index + 1].get('text', '')) if index + 1 < len(actions) else ''
            if url and not action.get('ask') and re.match(r'(?i)\W*(gửi|lưu|nộp|ghi sổ|lập)\b', action['text']) and 'xác nhận' not in coming.lower() and not alike(stood, now, 0.12) and sees('Xác nhận') and SEEN and sees('Quay lại'):
                # The page only repeats what was just sent and asks once more.
                push('Xác nhận')
                print(f"Trang hỏi lại sau {action['text']!r}, máy đã bấm luôn Xác nhận. ĐỪNG gửi lại, nhìn ảnh cuối để biết đã lưu.", file=sys.stderr)
                if len(frames) < 11:
                    frames.append(uncovered(settled(3)))
            continue
        if action['type'] not in ('scroll', 'wait'):
            WENT = ''
        if action['type'] == 'set':
            unset = shot()
            SURE[0] = bool(action.get('sure'))
            fill_in(action['text'], action['values'], action['spot'])
            following = actions[index + 1] if index + 1 < len(actions) else {}
            if following.get('type') == 'set' and following['text'] != action['text']:
                continue  # one form filled field by field: its last picture shows them all
            if url and following.get('type') == 'key' and index + 2 < len(actions):
                continue  # Enter starts the search, its result is the picture that counts
            rest(1.4)  # lists filter themselves a moment after typing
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
            rest(0.12)
    except Exception as exc:
        if action['type'] == 'decide' and 'ĐỌC NHẦM' in str(exc):
            exc = f"{exc}. {also_misread([a['text'] for a in actions[index + 1:] if a['type'] == 'decide' and CODE.fullmatch(a['text'])])}Sửa hết các mã này rồi decide lại cả loạt trong một lượt"
        print(f'Action {index+1} failed: {exc}. Check the new screen before retrying.', file=sys.stderr)
        break
time.sleep(0.35)
last = uncovered(settled(5 if not actions else 2.2))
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
    return said[-1100:] or "Màn hình sau thao tác", frames
