"""Derive tools and execution strategy from the instruction, never a task ID."""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .desktop import Desktop
from .gateway import Effort
from .template import parse_template

OUTPUT = re.compile(r"/app/output/(?:[\w.-]+/)*[\w.-]+\.(?:jsonl?|csv|tsv|txt|xlsx|docx|pdf|xml|zip|png|md)\b", re.I)
FOLDER = re.compile(r"/app/output/(?:[\w.-]+/)+(?![\w.-])")
PDF = re.compile(r"/app/files/[\w./-]+\.pdf\b", re.I)
INPUT = re.compile(r"/app/(?!output\b|\.)[\w-]+(?=/)")
ORIGIN = re.compile(r"https?://[\w.-]+\.local(?::\d+)?", re.I)
ACTS = re.compile(r"\b(?:lập|tạo|duyệt|từ chối|đóng|hủy|cập nhật|điều chỉnh|xử lý|gửi|trả lời|nhập kho|ghi nhận|thực hiện|sửa|đặt|chuyển|gán|xếp)\b")
FLASH, SWIFT, PRO = "v-flash", "v-swift", "v-pro"


def paths(pattern: re.Pattern, text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(p for p in pattern.findall(text) if ".." not in PurePosixPath(p).parts))


def example(text: str, path: str) -> str:
    """The fenced JSON example that belongs to a report. The path may be mentioned earlier without one."""
    for after in text.split(path)[1:]:
        after = after.split("/app/output/", 1)[0]
        block = re.search(r"\x60{3}json\s*(\{.*?)\x60{3}", after, re.S | re.I)
        if block and path.endswith(".json"):
            return "" if re.search(r"optional|tuỳ chọn|tùy chọn|có thể bỏ", after, re.I) else block[1]
    return ""


def json_templates(text: str, files: tuple[str, ...]) -> dict[str, dict]:
    """Full shape of the fenced example that follows each JSON report."""
    shapes = {}
    for path in files:
        block = example(text, path)
        shape = parse_template(block) if block else None
        if shape:
            shapes[path] = shape
    return shapes


def json_fields(text: str, files: tuple[str, ...]) -> dict[str, dict[str, str]]:
    """Read only literal top-level keys from a fenced output example.

    Templates often contain ellipses, union types or placeholders, so json.loads
    cannot parse the example. Ignore dynamic IDs, nested fields and optionals.
    """
    schemas = {}
    for path in files:
        block = example(text, path)
        if not block:
            continue
        fields, depth = {}, 0
        for match in re.finditer(r'"(?:\\.|[^"\\])*"|[\[\]{}]', block):
            value = match[0]
            if value in ("{", "["):
                depth += 1
            elif value in ("}", "]"):
                depth -= 1
            elif depth == 1 and re.fullmatch(r'"\w+"', value):
                rest = block[match.end():].lstrip()
                if rest.startswith(":"):
                    fields[value[1:-1]] = {"[": "list", "{": "dict"}.get(rest[1:].lstrip()[:1], "any")
        if fields and depth == 0:
            schemas[path] = fields
    return schemas


STRATEGIES = (
    (r"\.xlsx|bảng tính|workbook|\bexcel\b",
     "BẢNG TÍNH: in mọi sheet kể cả ẩn, ô gộp, kiểu từng ô. Chuẩn hóa mã, ngày, tiền dạng chữ bằng hàm riêng và in các giá trị không đọc được. "
     "Sửa trên bản sao bằng openpyxl, chỉ ghi vùng đích, ghi giá trị thay vì công thức, mở lại so từng ô ngoài vùng đích với bản gốc."),
    (r"ghi chú|trạng thái[^\n]{0,40}viết|theo \**nghĩa",
     "GHI CHÚ TỰ DO: in TẤT CẢ ghi chú khác nhau, tự đọc và gán nghĩa từng câu bằng một dict trong script. Không phân loại bằng từ khóa, "
     "vì có câu phủ định ('không hủy', 'đã quyết toán') và câu không chứa từ khóa. Chú thích chưa gán thì báo lỗi."),
    (r"doanh số|hoàn tiền|kỳ báo cáo|điều chỉnh|khóa sổ|công nợ|phân bổ",
     "SỔ SÁCH: tính ngày ghi nhận của từng sự kiện TRƯỚC khi lọc kỳ, lấy cả kỳ lân cận, ghép khoản hoàn, đảo, điều chỉnh về đơn gốc. Đối chiếu tổng theo hai cách."),
    (r"duyệt|từ chối|mã lý do|xét ",
     "XÉT DUYỆT: với từng hồ sơ kiểm tra lần lượt theo ĐÚNG thứ tự trong quy chế, lấy mã của điều kiện đầu tiên không đạt. Hạn mức hoặc số dư dùng chung "
     "thì cộng dồn theo đúng thứ tự xử lý. Đếm ngày bằng script có danh sách ngày lễ. Đối chiếu nhiều chứng từ thì script in MỘT dòng cho mỗi hồ sơ với từng cặp giá trị đặt cạnh nhau (mã số thuế, số lượng, ĐƠN GIÁ, tổng tiền) và khớp hay lệch, không so bằng mắt. Con dấu, chữ ký phải nhìn ảnh của từng hồ sơ."),
    (r"kiểm kê|nhập kho|phiếu giao|tồn kho|phiếu kho",
     "KHO: tồn và số đã nhận phải lấy tại đúng thời điểm, đúng kho quy chế nêu. Tồn lúc chốt = tồn hiện tại − nhập SAU chốt + xuất SAU chốt (hàng đã xuất thì cộng trả lại, không trừ thêm). In từng phép tính, chênh lệch lớn bất thường ở một mã thì soát dấu cộng trừ trước. Phân biệt số in và số viết tay. Mỗi đơn một phiếu, kiểm tra từng dòng sau khi lập."),
    (r"hộp thư|hop_thu|thư trả lời|\bthư\b(?! mục)",
     "THƯ: đọc tất cả thư liên quan tới từng đối tượng theo thời gian, kiểm tra địa chỉ người gửi và thẩm quyền, thư sau có thể thu hồi thư trước. "
     "Trả lời đúng một thư vào đúng mã thư đề yêu cầu (gốc hoặc mới nhất), chép nguyên văn các dòng nhãn, mỗi nhãn một dòng. "
     "Phân loại từng thư theo đúng câu chữ của đề: loại nào phải xử lý, loại nào phải trả lời, loại nào không làm gì. Thư chỉ hỏi hoặc nhắc mà đề không bảo trả lời thì KHÔNG trả lời."),
    (r"tối ưu|xếp lịch|thấp nhất|chi phí",
     "SO SÁNH: loại phương án không hợp lệ trước, tính đủ mọi khoản (thuế, vận chuyển, bậc giá, số lượng từng nơi), rồi mới chọn. Xét tiêu chí khi hòa. Giao nhiều kho hay nhiều điểm thì số kiện, mức giảm giá, ngưỡng miễn phí vận chuyển tính RIÊNG từng nơi trừ khi quy chế ghi cộng gộp. Con dấu ghi 'đã ký và đóng dấu' nghĩa là có đủ cả chữ ký lẫn dấu. Nếu mọi phương án đều bị loại thì gần như chắc là hiểu quá chặt một điều kiện: đọc lại điều đó trước khi ghi 'Không'."),
    (r"sao lưu|nhật ký|cấu hình|\.gz|\.jobs",
     "HỆ THỐNG: nhật ký thì dùng nhat_ky() và khoang_trong() có sẵn, chỉ viết phần quy chế: tên phụ → tên chuẩn theo dòng ✓ và thời điểm hiệu lực, khung bảo trì, nhãn loại trừ. Khung giờ liệt kê theo giờ tròn ('03:00, 04:00, 05:00') là TRỌN từng giờ, giờ cuối phủ tới 05:59:59, sự kiện 05:25 vẫn nằm trong khung. Khung ghi 'từ 03:00 đến 05:00' thì dừng ở 05:00. Tìm khoảng thiếu nhật ký thì giờ nằm trong khung bảo trì được miễn trừ của dịch vụ đó KHÔNG tính là thiếu, trừ khi quy chế nói ngược lại. Đọc đệ quy cả tệp ẩn, xoay vòng, nén. Đổi múi giờ trước khi lọc ngày. Bỏ dòng lặp giữa các tệp. Sao lưu thì dùng sao_luu() có sẵn, chỉ tự tìm mốc, quyền và danh sách gói bị ✗ ở cột Lưu hành trong MỌI nhật ký, "
     "kiểm tra checksum. Thay đổi cấu hình phải đồng bộ ở mọi tệp quy chế nêu. So cây đích với danh sách mong đợi."),
    (r"chia_se|dữ liệu cá nhân|tài liệu|ho_so",
     "KHO TÀI LIỆU: dùng van_ban(), bang(), du_lieu_ca_nhan() có sẵn để duyệt mọi tệp trong một script. Chữ của mọi tệp, kể cả ảnh và PDF scan, đã trích sẵn trong /tmp/doc. Lập bảng một dòng cho MỖI tệp (loại, mã, ngày, trạng thái, hợp lệ hay không), băm nội dung để tìm bản trùng. "
     "Phân loại theo nội dung, không theo tên. Dấu gạch ngang và ✗ chỉ thấy trên ảnh."),
    (r"hóa đơn|chứng từ|ảnh |viết tay|bản chụp|scan",
     "ẢNH CHỨNG TỪ: tên, địa chỉ chép ĐẦY ĐỦ như in trên giấy, không rút gọn. Phóng to vùng số còn nghi ngờ, đối chiếu số lượng × đơn giá = thành tiền và cộng = tổng, so số bằng chữ với số. "
     "Trường bị che thì ghi đúng cụm đề quy định, không đoán. Chữ số viết tay mà các lần đọc không thống nhất: xét cả xấp, số phiếu trong một xấp thường liền nhau và ngày không lùi khi số tăng, "
     "cách đọc nào hợp với phiếu bên cạnh thì lấy, kể cả khi ít phiếu bầu hơn. "
     "CHỮ viết tay: ráp từ vào cả câu, câu tối nghĩa là đọc sai từ đó, thử từ khác có nét gần giống; cùng một nét chữ ở phiếu khác thì là cùng một từ."),
)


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
    inputs: tuple[str, ...] = ("/app/files",)
    templates: dict[str, dict] = field(default_factory=dict)
    text: str = ""
    acts: bool = False
    freetext: bool = False

    @classmethod
    def parse(cls, instruction: str) -> "Task":
        text = instruction.casefold()
        desktop = Desktop.detect(instruction)
        origins = () if desktop else paths(ORIGIN, instruction)
        excel = bool(re.search(r"\.xlsx|bảng tính|workbook|\bexcel\b", text))
        readonly = bool(re.search(r"việc tra cứu|chỉ (?:được )?(?:tra cứu|xem thông tin)|read.only|không tạo, sửa", text))
        # Strategies follow the kind of work and evidence, so unseen task families also match.
        hints = [hint for words, hint in STRATEGIES if re.search(words, text)]
        if not hints:
            hints = ["TRA CỨU: tìm mọi nơi có dữ liệu, đọc đủ điều kiện trong đề, đối chiếu từng mục với nguồn và giữ nguyên cách viết của nguồn."]
        complex_task = bool(desktop or len(instruction) > 1800 or len(hints) >= 3
                            or re.search(r"quy ch[eế]|quy định|chính sách|ngoại lệ|thứ tự ưu tiên|ràng buộc|tối ưu", text)
                            or (origins and (".pdf" in text or ".png" in text)))
        files = paths(OUTPUT, instruction)
        entry = re.search(r"https?://[\w.-]+\.local(?::\d+)?(?:/[\w/-]*)?", instruction, re.I)
        landing = entry[0] if origins and entry and "/app/.session" in text else ""
        return cls(desktop, origins, readonly, files, paths(FOLDER, instruction),
                   paths(PDF, instruction), excel, complex_task, "\n".join(hints),
                   json_fields(instruction, files), landing,
                   tuple(dict.fromkeys(["/app/files", *INPUT.findall(instruction)])),
                   json_templates(instruction, files), instruction,
                   bool(origins and not readonly and ACTS.search(text)),
                   any(hint.startswith("GHI CHÚ") for hint in hints))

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
        # All evidence is on the table at the first turn, so plan there.
        if last_reasoned < 0 and (turn == 0 and not self.desktop or turn >= 2):
            return "medium" if remaining >= 135 else "low"
        if last_reasoned >= 0 and (turn - last_reasoned >= 6 or (image and not self.desktop)):
            return "low" if self.desktop or remaining < 135 else "medium"
        return "off"

    def order(self, *, image=False, failures=0, review=False, urgent=False, turn=0, effort="off") -> list[str]:
        if self.desktop:
            # Only Pro places the pointer accurately. The others miss by a hundred pixels or more.
            return [PRO]
        # All three answer in about the same time, so the strongest goes first. When its minute
        # is used up, reserve() passes the turn to the next one without waiting.
        return [PRO, SWIFT, FLASH]
