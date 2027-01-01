"""Turn the JSON example of an instruction into a shape the checker can compare with the real output.

Examples are not JSON: they hold `<mô tả>`, `...` and `"A" | "B"`. Anything that is not understood
becomes "any", so an unusual example can only make the check weaker, never wrong.
Shapes: {"any": 1} | {"obj": {key: shape}, "map": [prefix, shape] | null} | {"arr": shape | null}
        | {"kinds": ["str", "num", "bool", "null"], "enum": [...] | null, "like": regex | null}
"""
import re

ANY = {"any": 1}
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|<[^<>]*>|\.\.\.|[\[\]{}:,|]|-?\d+(?:\.\d+)?|true|false|null')
PLACEHOLDER = re.compile(r"<|\.\.|^MA_LY_DO$")
FORMATS = (("YYYY", r"\\d{4}"), ("HH", r"\\d{2}"), ("MM", r"\\d{2}"), ("SS", r"\\d{2}"), ("DD", r"\\d{2}"))


def parse_template(text):
    """Shape of the example, or None when it cannot be read."""
    tokens = TOKEN.findall(text)
    if re.sub(r"\s+", "", TOKEN.sub("", text)):
        return None
    try:
        shape, end = value(tokens, 0)
    except (IndexError, ValueError):
        return None
    return shape if end == len(tokens) and "any" not in shape else None


def value(tokens, at):
    if tokens[at] == "{":
        return mapping(tokens, at + 1)
    if tokens[at] == "[":
        return sequence(tokens, at + 1)
    options = []
    while True:
        options.append(scalar(tokens[at]))
        at += 1
        if at >= len(tokens) or tokens[at] != "|":
            return merge(options), at
        at += 1


def mapping(tokens, at):
    fields, dynamic = {}, None
    while tokens[at] != "}":
        if tokens[at] in (",", "..."):
            at += 1
            continue
        if tokens[at][0] != '"' or tokens[at + 1] != ":":
            raise ValueError("khóa")
        key = tokens[at][1:-1]
        shape, at = value(tokens, at + 2)
        if re.fullmatch(r"\w+", key):
            fields[key] = shape
        else:
            dynamic = [re.split(r"<|\.\.", key)[0], shape]
    return {"obj": fields, "map": dynamic}, at + 1


def sequence(tokens, at):
    item = None
    while tokens[at] != "]":
        if tokens[at] in (",", "..."):
            at += 1
            continue
        shape, at = value(tokens, at)
        item = shape if item in (None, shape) else ANY
    return {"arr": item}, at + 1


def scalar(token):
    if token[0] == '"':
        text, like = token[1:-1], None
        if re.search(r"YYYY|HH", text):
            like = re.escape(text)
            for mark, digits in FORMATS:
                like = like.replace(mark, digits.replace("\\\\", "\\"))
        shape = {"kinds": ["str"], "enum": None if like or PLACEHOLDER.search(text) else [text], "like": like}
        # "<mã>" and "<mã hàng>" want a code, a file name there is always a mistake.
        return shape | {"code": True} if re.fullmatch(r"<mã\b[^<>]*>", text, re.I) and not re.search(r"tệp|file", text, re.I) else shape
    if token[0] == "<":
        text = token[1:-1].strip().casefold()
        number = re.match(r"(?:tổng|số)\b(?! (?:phiếu giao|hiệu|serial|hóa đơn|đơn hàng))", text)
        kinds = ["num"] if number else ["str"]
        return {"kinds": kinds + (["null"] if "null" in text else []), "enum": None, "like": None}
    if token in ("true", "false"):
        return {"kinds": ["bool"], "enum": None, "like": None}
    if token == "null":
        return {"kinds": ["null"], "enum": None, "like": None}
    if re.fullmatch(r"-?\d+(?:\.\d+)?", token):
        return {"kinds": ["num"], "enum": None, "like": None}
    raise ValueError(token)


def merge(options):
    texts = [option for option in options if option["kinds"][0] == "str"]
    # A single literal may be an example value. Two or more, or one next to null, are the allowed set.
    fixed = len(options) > 1 and texts and all(option["enum"] for option in texts)
    return {"kinds": sorted({kind for option in options for kind in option["kinds"]}),
            "enum": [option["enum"][0] for option in texts] if fixed else None,
            "like": texts[0]["like"] if len(texts) == 1 else None} | ({"code": True} if texts and all(option.get("code") for option in texts) else {})
