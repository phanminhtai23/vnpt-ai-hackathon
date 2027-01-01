"""Codes copied by a model can be misspelled. Compare them with the sources, not with its own text."""

import re
from difflib import get_close_matches

CODE = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![\w-])")


class Vocabulary:
    def __init__(self, instruction=""):
        self.known = set(CODE.findall(instruction))
        self.authored = set()

    def write(self, text):
        """Codes in a model's own call. Seeing them printed back later proves nothing."""
        self.authored |= set(CODE.findall(text)) - self.known

    def read(self, text, trusted=False):
        found = set(CODE.findall(text or ""))
        self.known |= found if trusted else found - self.authored

    def misspelled(self, text):
        """Unknown codes that nearly equal a known one. Anything else may come from an image."""
        pairs = {}
        for code in sorted(set(CODE.findall(text or "")) - self.known):
            close = get_close_matches(code, self.known, 1, 0.8)
            if close:
                pairs[code] = close[0]
        return pairs
