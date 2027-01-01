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
    "scroll": {"x", "y", "dy"}, "wait": {"seconds"},
}
ACTION_SCHEMA = {
    "type": "array", "maxItems": 8,
    "items": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": list(ACTION_FIELDS)},
            "x": {"type": "integer"}, "y": {"type": "integer"},
            "to_x": {"type": "integer"}, "to_y": {"type": "integer"},
            "dy": {"type": "integer"}, "seconds": {"type": "number"},
            "keys": {"type": "array", "items": {"type": "string"}}, "text": {"type": "string"},
        },
        "required": ["type"], "additionalProperties": False,
    },
}


def validate_actions(actions: list) -> None:
    if not isinstance(actions, list) or len(actions) > 8:
        raise ValueError("actions cần là mảng tối đa 8 thao tác.")
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if not isinstance(kind, str) or kind not in ACTION_FIELDS:
            raise ValueError("type phải thuộc " + ", ".join(ACTION_FIELDS))
        fields = ACTION_FIELDS[kind]
        # Some model responses put both coordinates in x. Only normalize a
        # complete, unambiguous pair. Bounds are still checked against the PNG.
        pair = action.get("x")
        if "y" in fields and "y" not in action and isinstance(pair, list) and len(pair) == 2:
            if all(type(value) is int for value in pair):
                action["x"], action["y"] = pair
        if set(action) != fields | {"type"}:
            raise ValueError(f"{kind} cần đúng các trường {sorted(fields)} ngoài type.")
        for key in fields & {"x", "y", "to_x", "to_y"}:
            if isinstance(action[key], list) and len(action[key]) == 1:
                action[key] = action[key][0]
            if type(action[key]) is not int or not 0 <= action[key] < 8192:
                raise ValueError("Tọa độ phải là số nguyên tính bằng pixel.")
        if kind == "key":
            keys = action["keys"]
            if not isinstance(keys, list) or not 1 <= len(keys) <= 5 or not all(
                isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_]+", key) for key in keys
            ):
                raise ValueError("keys là mảng tên phím, ví dụ ['ctrl','a'] hoặc ['Tab'].")
        if kind in ("type", "fill", "find") and (not isinstance(action["text"], str) or not 0 < len(action["text"]) <= 4000):
            raise ValueError("text cần từ 1 đến 4000 ký tự.")
        if kind in ("fill", "find") and ("\n" in action["text"] or "\r" in action["text"]):
            raise ValueError("fill và find dành cho văn bản một dòng.")
        if kind == "scroll" and (type(action["dy"]) is not int or not 1 <= abs(action["dy"]) <= 20):
            raise ValueError("dy là số nấc cuộn có dấu từ 1 đến 20.")
        if kind == "wait" and (type(action["seconds"]) not in (int, float) or not 0 <= action["seconds"] <= 3):
            raise ValueError("seconds cần từ 0 đến 3.")


# This script runs in the task container. Only screenshot data leaves the desktop.
_SCREEN = r"""
import base64, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

url, display, token_path, raw = sys.argv[1:]
os.environ['DISPLAY'] = display
actions = json.loads(raw)

def http(path, data=None):
    token = Path(token_path).read_text().strip()
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    request = urllib.request.Request(url + '/v1/' + path, data, headers)
    with urllib.request.urlopen(request, timeout=8) as response:
        return response.read()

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
        mouse('key', '--clearmodifiers', '+'.join(names.get(k.lower(), k) for k in a['keys']))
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

def link_positions(image):
    # Estimate centers of blue text runs from visible pixels only. No DOM or
    # other application interfaces. Ignore backgrounds and solid areas.
    import struct
    width, height = struct.unpack('>II', image[16:24])
    if width * height > 2500000:
        return []
    rgb = subprocess.check_output(['convert','png:-','-depth','8','rgb:-'],
                                  input=image, stderr=subprocess.DEVNULL, timeout=4)
    lines = []
    for y in range(height):
        row = rgb[3*y*width:3*(y+1)*width]
        cols = [x for x,(r,g,b) in enumerate(zip(row[::3],row[1::3],row[2::3]))
                if b-r >= 70 and b-g >= 50]
        if len(cols) < 3 or len(cols) > width // 2:
            continue
        if not lines or y - lines[-1][1] > 2:
            lines.append([y,y,set()])
        lines[-1][1] = y
        lines[-1][2].update(cols)
    centers = []
    for top, bottom, cols in lines:
        if not 5 <= bottom - top <= 24:
            continue
        ordered = sorted(cols)
        left = last = ordered[0]
        for x in ordered[1:] + [width+10]:
            if x - last > 6:
                if 12 <= last - left <= width // 2:
                    centers.append(((left+last)//2,(top+bottom)//2))
                left = x
            last = x
    return centers[:22]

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

for index, action in enumerate(actions):
    try:
        for gesture in gestures(action):
            if url:
                result = json.loads(http('action', json.dumps(gesture).encode()))
                if not result.get('ok'):
                    raise ValueError(str(result)[:250])
            else:
                x11(gesture)
            time.sleep(0.12)
    except Exception as exc:
        print(f'Action {index+1} failed: {exc}. Check the new screen before retrying.', file=sys.stderr)
        break
time.sleep(0.35)
for attempt in range(5):
    image = http('screenshot') if url else subprocess.check_output(['import','-window','root','png:-'])
    if actions or len(image) > 5000:
        break
    time.sleep(0.65)
if url:
    try:
        centers = link_positions(image)
        if centers:
            print('Tâm vùng chữ xanh ước lượng (x,y), kiểm tra bằng ảnh trước khi bấm:', centers, file=sys.stderr)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
print('BEGIN_IMAGE')
print(base64.b64encode(image).decode())
print('END_IMAGE')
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


async def screen(environment: BaseEnvironment, desktop: Desktop, actions: list) -> tuple[str, str]:
    validate_actions(actions)
    command = shlex.join(["python3", "-c", _SCREEN, desktop.url, desktop.display, desktop.token, json.dumps(actions)])
    result = await environment.exec(command, timeout_sec=30)
    if result.return_code or not result.stdout:
        raise ValueError((result.stderr or "Không chụp được màn hình.")[-500:])
    payload = result.stdout.partition("BEGIN_IMAGE")[2].partition("END_IMAGE")[0]
    return result.stderr or "Màn hình sau thao tác", png_url(payload)
