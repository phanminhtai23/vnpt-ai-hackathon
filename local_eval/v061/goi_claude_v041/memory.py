"""Per-trial evidence index. Never fetch a URL when looking up an old observation."""

import re
from dataclasses import dataclass


def sanitized(text):
    return re.sub(r"(?i)(session=|bearer\s+)[^;\s'\"]+", r"\1[ẩn]", text)


@dataclass
class Entry:
    label: str
    content: str


class Memory:
    def __init__(self):
        self.entries = {"notes": Entry("Ghi chú theo lượt", "")}

    def note(self, turn, text):
        self.entries["notes"].content += f"{turn}. {sanitized(text)[:3000]}\n"

    def keep(self, label, text):
        key = f"S{len(self.entries)}"
        self.entries[key] = Entry(sanitized(label)[:240], sanitized(text))
        return key

    def index(self):
        return "\n".join(f"{key} ({len(v.content)}) {v.label}" for key, v in self.entries.items())

    def recall(self, source, offset=0, query=""):
        if type(offset) is not int or offset < 0 or not isinstance(query, str):
            raise ValueError("offset là số nguyên không âm, query là chuỗi.")
        if source == "index":
            value = self.index()
        elif source == "all":
            if not query.strip():
                raise ValueError("Cần từ khóa query khi tìm tất cả nguồn.")
            snippets = []
            for key, entry in self.entries.items():
                found = re.search(re.escape(query), entry.content, re.I)
                if found:
                    start = max(0, found.start() - 100)
                    snippets.append(f"{key} offset={start} {entry.label}\n{entry.content[start:start+420]}")
            value = "\n".join(snippets)
        elif source in self.entries:
            value = self.entries[source].content
        else:
            raise ValueError("Nguồn không tồn tại. Dùng source=index để liệt kê.")
        if query and source != "all":
            match = re.compile(re.escape(query), re.I).search(value, offset)
            if not match:
                return "Không tìm thấy từ khóa trong vùng đã lưu."
            offset = max(offset, match.start() - 180)
        end = min(offset + 6000, len(value))
        more = f" Tiếp tục với offset={end}." if end < len(value) else ""
        return f"{source} [{offset}:{end}] / {len(value)}.{more}\n{value[offset:end]}"

    def summary(self):
        # Keep early policy notes alongside the latest decisions. Other notes
        # and all source references are retrievable even after context pruning.
        notes = self.entries["notes"].content
        if len(notes) > 7500:
            notes = notes[:2500] + "\n[…recall notes…]\n" + notes[-4900:]
        refs = [f"{key} {v.label[:90]}" for key, v in self.entries.items() if key != "notes"]
        if len(refs) > 10:
            refs = refs[:2] + ["[…recall index…]"] + refs[-8:]
        return notes + "\n".join(refs)
