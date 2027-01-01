"""Codes copied by a model can be misspelled. Compare them with the sources, not with its own text."""

import re
from difflib import get_close_matches

ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII)
CODE = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![\w-])")


_FIGURE = re.compile(r"(?<![\w.,])\d{1,3}(?:[.,]\d{3})+(?![\w]|[.,]\d)|(?<![\w.,])\d{5,}(?![\w]|[.,]\d)")
_WORDED = re.compile(r"(\d+(?:[.,]\d+)?)(?:\s*(?:đến|-|–|và|tới)\s*(\d+(?:[.,]\d+)?))?\s*(nghìn|ngàn|triệu|tỷ|tỉ|tr\b|k\b)", re.I)
_SCALE = {"nghìn": 10**3, "ngàn": 10**3, "k": 10**3, "triệu": 10**6, "tr": 10**6, "tỷ": 10**9, "tỉ": 10**9}


def figures(text):
    """Amounts that a document states, written in digits or as "5 triệu"."""
    found = {int(re.sub(r"\D", "", n)) for n in _FIGURE.findall(text or "")}
    for low, high, unit in _WORDED.findall(text or ""):
        found |= {round(float(n.replace(",", ".")) * _SCALE[unit.lower()]) for n in (low, high) if n}
    return found


def slipped(script, known):
    """{number typed in a script: amount of the documents that it equals except for zeros}. 350000 for 3.500.000."""
    typed = {int(n.replace("_", "")) for n in re.findall(r"(?<![\w.'\"-])\d[\d_]{4,}(?![\w.'\"-])", script or "")}
    out = {}
    for number in sorted(typed - known):
        near = [n for n in (number * 10, number * 100, number * 1000, *(number // d for d in (10, 100, 1000) if number % d == 0)) if n in known and n >= 10000 and n not in typed]
        # One significant digit (500000) is too common to say anything.
        if near and len(str(number).rstrip("0")) > 1:
            out[number] = near[0]
    return out


class Vocabulary:
    def __init__(self, instruction=""):
        self.known = set(CODE.findall(instruction))
        self.authored = set()
        self.amounts = figures(instruction)
        self.addresses, self.solid = set(), ""
        self.meet(instruction)

    def meet(self, text):
        """Mail addresses of a source. A picture may be read with a gap inside one ("hos o@"), so the text is also kept without spaces."""
        if "@" in (text or ""):
            self.addresses |= {a.casefold() for a in ADDRESS.findall(text)}
            self.solid += "|" + "|".join(re.sub(r"\s", "", line) for line in text.casefold().splitlines() if "@" in line)

    def misaddressed(self, text):
        """{address nobody has shown: the shown address that it nearly equals}."""
        pairs = {}
        for address in dict.fromkeys(a.casefold() for a in ADDRESS.findall(text or "")):
            if address not in self.addresses and address not in self.solid:
                close = get_close_matches(address, self.addresses, 1, 0.88)
                if close:
                    pairs[address] = close[0]
        return pairs

    def write(self, text):
        """Codes in a model's own call. Seeing them printed back later proves nothing."""
        self.authored |= set(CODE.findall(text)) - self.known

    def read(self, text, trusted=False):
        found = set(CODE.findall(text or ""))
        if trusted:
            self.amounts |= figures(text)
            self.meet(text)
        self.known |= found if trusted else found - self.authored

    def misspelled(self, text):
        """Unknown codes that nearly equal a known one. Anything else may come from an image."""
        pairs = {}
        for code in sorted(set(CODE.findall(text or "")) - self.known):
            close = get_close_matches(code, self.known, 1, 0.8)
            if close:
                pairs[code] = close[0]
        return pairs
