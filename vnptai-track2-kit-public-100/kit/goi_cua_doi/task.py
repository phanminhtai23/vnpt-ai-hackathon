"""Derive tools and execution strategy from the instruction, never a task ID."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from .desktop import Desktop
from .gateway import Effort

OUTPUT = re.compile(r"/app/output/(?:[\w.-]+/)*[\w.-]+\.(?:jsonl?|csv|tsv|txt|xlsx|docx|pdf|xml|zip|png|md)\b", re.I)
FOLDER = re.compile(r"/app/output/(?:[\w.-]+/)+(?![\w.-])")
PDF = re.compile(r"/app/files/[\w./-]+\.pdf\b", re.I)
ORIGIN = re.compile(r"https?://[\w.-]+\.local(?::\d+)?", re.I)
FLASH, SWIFT, PRO = "v-flash", "v-swift", "v-pro"


def paths(pattern: re.Pattern, text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(p for p in pattern.findall(text) if ".." not in PurePosixPath(p).parts))


def json_fields(text: str, files: tuple[str, ...]) -> dict[str, dict[str, str]]:
    """Read only literal top-level keys from a fenced output example.

    Templates often contain ellipses, union types or placeholders, so json.loads
    cannot parse the example. Ignore dynamic IDs, nested fields and optionals.
    """
    schemas = {}
    for path in files:
        if not path.endswith(".json"):
            continue
        after = text.partition(path)[2].split("/app/output/", 1)[0]
        block = re.search(r"\x60{3}json\s*(\{.*?)\x60{3}", after, re.S | re.I)
        if not block or re.search(r"optional|tuỳ chọn|tùy chọn|có thể bỏ", after, re.I):
            continue
        fields, depth = {}, 0
        for match in re.finditer(r'"(?:\\.|[^"\\])*"|[\[\]{}]', block[1]):
            value = match[0]
            if value in ("{", "["):
                depth += 1
            elif value in ("}", "]"):
                depth -= 1
            elif depth == 1 and re.fullmatch(r'"\w+"', value):
                rest = block[1][match.end():].lstrip()
                if rest.startswith(":"):
                    fields[value[1:-1]] = {"[": "list", "{": "dict"}.get(rest[1:].lstrip()[:1], "any")
        if fields and depth == 0:
            schemas[path] = fields
    return schemas


@dataclass(frozen=True)
class Task:
    desktop: Desktop | None
    origins: tuple[str, ...]
    readonly: bool
    files: tuple[str, ...]
    folders: tuple[str, ...]
    pdfs: tuple[str, ...]
    excel: bool
    complex: bool
    hints: str
    schemas: dict[str, dict[str, str]]
    landing: str

    @classmethod
    def parse(cls, instruction: str) -> "Task":
        text = instruction.casefold()
        desktop = Desktop.detect(instruction)
        origins = () if desktop else paths(ORIGIN, instruction)
        excel = bool(re.search(r"\.xlsx|bảng tính|workbook|\bexcel\b", text))
        readonly = bool(re.search(r"việc tra cứu|chỉ (?:được )?(?:tra cứu|xem thông tin)|read.only|không tạo, sửa", text))
        hints = []
        if excel:
            hints.append("Đọc tất cả sheet liên quan, cả hàng ẩn, công thức và kiểu dữ liệu. Giữ nguyên mẫu, chỉ sửa vùng đích, mở lại so với bản gốc.")
        if any(s in text for s in ("doanh số", "hoàn tiền", "kỳ báo cáo", "điều chỉnh", "khóa sổ")):
            hints.append("Lấy đủ trang và kỳ lân cận, tách sổ bán và khoản hoàn/điều chỉnh. Tính ngày ghi nhận mỗi sự kiện TRƯỚC khi lọc kỳ, ghép về đơn/dòng gốc. Đối chiếu tổng thuần theo hai cách.")
        if any(s in text for s in ("thư ", "đính kèm", "phụ lục")):
            hints.append("Xác minh người gửi, chuỗi thư, bản đính chính có hiệu lực và mọi tệp đính kèm. Chốt toàn bộ phương án trước khi gửi, đúng thư gốc/mới nhất theo đề và từng dòng nhãn.")
        if any(s in text for s in ("tối ưu", "xếp lịch", "thấp nhất")):
            hints.append("Liệt kê phương án khả thi và tối ưu toàn cục có ràng buộc, xét thứ tự tiêu chí khi hòa.")
        if any(s in text for s in ("sao lưu", "nhật ký", "thư mục", "cấu hình", "dữ liệu cá nhân")):
            hints.append("Lập danh sách đệ quy gồm tệp ẩn/nén. Phân biệt bản trùng nội dung, phiên bản, xóa, mốc giờ, ngoại lệ. Kiểm tra cây đích và tệp thừa.")
        if any(s in text for s in ("hóa đơn", "chứng từ", "ảnh ", "viết tay")):
            hints.append("Đọc từng trang, phóng vùng khó đọc, đối chiếu số tiền bằng phép tính. Phân biệt bản trùng, dấu hủy, bản thay thế và dữ liệu thiếu.")
        complex_task = bool(desktop or len(instruction) > 1800 or len(hints) >= 2
                            or re.search(r"quy ch[eế]|quy định|chính sách|ngoại lệ|thứ tự ưu tiên|ràng buộc|tối ưu", text)
                            or (origins and (".pdf" in text or ".png" in text)))
        files = paths(OUTPUT, instruction)
        entry = re.search(r"https?://[\w.-]+\.local(?::\d+)?(?:/[\w/-]*)?", instruction, re.I)
        landing = entry[0] if origins and entry and "/app/.session" in text else ""
        return cls(desktop, origins, readonly, files, paths(FOLDER, instruction),
                   paths(PDF, instruction), excel, complex_task, "\n".join(hints),
                   json_fields(instruction, files), landing)

    def effort(self, *, turn: int, remaining: int, failures: int, review: bool,
               image: bool, last_reasoned: int, new_sources: bool = False) -> Effort:
        # Spend the reasoning budget on policy interpretation, synthesis and
        # recovery. A GUI screenshot alone does not imply a new decision.
        if remaining < 85:
            return "off"
        if review or failures >= 2:
            return "medium" if remaining >= 135 else "low"
        if not self.complex:
            return "off"
        if new_sources and turn - last_reasoned >= 2:
            return "medium" if remaining >= 135 else "low"
        if turn - last_reasoned < 3:
            return "off"
        if (turn == 0 and self.pdfs) or (turn >= 2 and last_reasoned < 0):
            return "medium" if remaining >= 135 else "low"
        if last_reasoned >= 0 and (turn - last_reasoned >= 6 or (image and not self.desktop)):
            return "low" if self.desktop or remaining < 135 else "medium"
        return "off"

    def order(self, *, image=False, failures=0, review=False, urgent=False, turn=0, effort="off") -> list[str]:
        if urgent:
            return [SWIFT, FLASH, PRO]
        if review or failures >= 2 or image or effort != "off":
            return [PRO, SWIFT, FLASH]
        if self.excel and not self.desktop and not failures and turn % 3 == 0:
            return [FLASH, SWIFT, PRO]
        if failures or self.origins or self.desktop:
            return [SWIFT, PRO, FLASH]
        return [FLASH, SWIFT, PRO]
