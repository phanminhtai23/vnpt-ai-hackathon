"""Catch common accidental HTTP writes, not a sandbox for untrusted programs."""

import ast
import re
import shlex

METHODS = {"POST", "PUT", "PATCH", "DELETE"}
HEREDOC = re.compile(r"""<<-?\s*['"]?(\w+)['"]?\s*$""")


def with_cookie(command):
    """`curl -b /app/.session` sends nothing: curl reads such a file as a cookie jar, and this one holds the bare header value."""
    return re.sub(r"""(\bcurl\b[^|;&]*?\s)(?:-b|--cookie)(?:\s+|=)(['"]?)@?/app/\.session\2(?=\s|$)""", r'\1-H "Cookie: $(cat /app/.session)"', command)


def python_writes(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = getattr(call.func, "attr", getattr(call.func, "id", ""))
        if name.upper() in METHODS and isinstance(call.func, ast.Attribute):
            return True
        if name not in ("Request", "request", "urlopen"):
            continue
        args = {k.arg: k.value for k in call.keywords}
        method = args.get("method")
        if method is None and name == "request" and call.args:
            method = call.args[0]
        verb = str(getattr(method, "value", "")).upper()
        if verb in METHODS:
            return True
        if name in ("Request", "urlopen") and verb not in ("GET", "HEAD"):
            data = args.get("data", call.args[1] if len(call.args) > 1 else None)
            if data is not None and not (isinstance(data, ast.Constant) and data.value is None):
                return True
    return False


def writes(tokens):
    if not tokens:
        return False
    command = tokens[0].rsplit("/", 1)[-1]
    args = tokens[1:]
    if command in ("python", "python3") and "-c" in args:
        pos = args.index("-c") + 1
        return pos < len(args) and python_writes(args[pos])
    if command not in ("curl", "wget"):
        return False
    payload = False
    for i, arg in enumerate(args):
        verb = ""
        if arg in ("-X", "--request", "--method") and i+1 < len(args):
            verb = args[i+1]
        elif arg.startswith(("--request=", "--method=")):
            verb = arg.partition("=")[2]
        elif re.match(r"^-[a-zA-Z]*X", arg):
            verb = arg.partition("X")[2] or (args[i+1] if i+1 < len(args) else "")
        if verb.upper() in METHODS:
            return True
        if arg.startswith(("--post-data", "--post-file", "--body-data", "--body-file", "--upload-file")):
            return True
        if command == "curl" and arg.startswith(("-d", "-F", "-T", "--data", "--form", "--json")):
            payload = True
    return payload and not ("-G" in args or "--get" in args)


def shell_writes(command):
    """Inspect commands and Python syntax, ignoring HTML, comments and quoted data."""
    lines = iter(command.replace("\\\n", " ").splitlines())
    for line in lines:
        here = HEREDOC.search(line)
        if here:
            body = []
            for block in lines:
                if block.strip() == here[1]:
                    break
                body.append(block)
            line = line[:here.start()]
            if re.search(r"\bpython3?\b", line) and python_writes("\n".join(body)):
                return True
        if not re.search(r"\b(?:curl|wget|python3?)\b", line):
            continue
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        try:
            words = list(lexer)
        except ValueError:
            continue
        segment = []
        for word in [*words, ";"]:
            if re.fullmatch(r"[;&|()]+", word):
                if writes(segment):
                    return True
                segment = []
            elif segment or word.rsplit("/", 1)[-1] in ("curl", "wget", "python", "python3"):
                segment.append(word)
    return False
