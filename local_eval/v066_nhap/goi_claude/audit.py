"""A second opinion before anything is final. The auditor starts from the sources with an empty context, recomputes,
and must answer in a fixed structure. An answer that breaks the structure is sent back to it with the reason."""

import asyncio
import json
import re

from .gateway import complete

ASK = """Bạn là người SOÁT XÉT độc lập, không phải người làm bài. Đừng tin kết quả của người làm. Từ đề và dữ liệu gốc:
1. Tự rút lại quy tắc: điều kiện, mốc có tính hai đầu không, thứ tự ưu tiên, ngoại lệ, văn bản ghi đè, làm tròn.
2. Tự xác định đủ đối tượng trong phạm vi, tự tính lại từng con số và từng kết luận bằng công cụ tính, rồi mới so với kết quả đang có.
3. Kiểm từng yêu cầu của đề: tệp nào, trường nào, thao tác nào, thư nào; có làm thừa việc đề không cho không.
Trả lời bằng công cụ ket_luan. Mỗi đối tượng hay yêu cầu một dòng trong kiem. Chỉ ghi dung=false khi nêu được bằng chứng cụ thể trong nguồn và giá trị đúng. Nghi ngờ mà không có bằng chứng thì dung=true và nêu trong nghi_ngo. gia_tri_dung là giá trị cụ thể, không phải lời dặn.
Bạn KHÔNG thấy ảnh, chỉ thấy bản chép. Chữ hay số mà các lần đọc ảnh khác nhau thì bạn không phân xử được: dung=true, nêu trong nghi_ngo.
Một câu nêu nhiều hạn rồi kết thúc bằng cách tính ("... trong 14 ngày; riêng nhóm X 3 ngày, tính theo ngày làm việc kể từ...") thì cách tính đó áp dụng cho MỌI hạn trong câu, trừ khi câu nói rõ chỉ cho một nhóm.
Có tối đa {turns} lượt, mỗi lượt vài giây. Viết MỘT script gọn tính lại tất cả, không dò lan man."""
STAGES = {
    "gui": "SẮP GỬI các thao tác KHÔNG HOÀN TÁC sau đây lên ứng dụng. Xét: đúng đối tượng, đúng giá trị, có thao tác nào thừa hoặc đề không yêu cầu không.",
    "bang": "SẮP BẤM các nút không hoàn tác trên phần mềm. Người làm đã đọc màn hình và ghi chú như dưới. Áp lại quy tắc cho TỪNG hồ sơ theo đúng thứ tự, tính lại mọi tổng, số dư, hạn mức.",
    "ket_qua": "KẾT QUẢ người làm định nộp:",
}
VERDICT = {"type": "function", "function": {
    "name": "ket_luan", "description": "Kết luận soát xét theo đúng cấu trúc.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["kiem", "nghi_ngo"], "properties": {
        "kiem": {"type": "array", "minItems": 1, "maxItems": 60, "items": {
            "type": "object", "additionalProperties": False, "required": ["muc", "bang_chung", "dang_ghi", "dung"], "properties": {
                "muc": {"type": "string", "description": "đối tượng hoặc yêu cầu, vd 'PC-101 mã lý do'"},
                "bang_chung": {"type": "string", "description": "nguồn và phép tính, ngắn"},
                "dang_ghi": {"type": "string", "description": "giá trị trong kết quả đang có"},
                "dung": {"type": "boolean"},
                "gia_tri_dung": {"type": "string", "description": "bắt buộc khi dung=false"}}}},
        "nghi_ngo": {"type": "string", "description": "điều chưa chắc, hoặc để trống"}}}}}


def verdict(raw):
    """Parsed answer, or ValueError with what is wrong with its structure."""
    data = json.loads(raw, strict=False)
    rows = data.get("kiem") if isinstance(data, dict) else None
    if isinstance(rows, str):
        rows = json.loads(rows, strict=False)
    if not isinstance(rows, list) or not rows:
        raise ValueError("thiếu mảng kiem")
    doubts = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not str(row.get("muc", "")).strip():
            raise ValueError(f"dòng {number} của kiem thiếu muc")
        if isinstance(row.get("dung"), str) and row["dung"].lower() in ("true", "false"):
            row["dung"] = row["dung"].lower() == "true"
        if type(row.get("dung")) is not bool:
            raise ValueError(f"dòng {number}: dung phải là true hoặc false")
        if not row["dung"]:
            right, now = str(row.get("gia_tri_dung") or "").strip(), str(row.get("dang_ghi") or "").strip()
            if not right or not str(row.get("bang_chung") or "").strip():
                raise ValueError(f"dòng {number}: dung=false thì phải có bang_chung và gia_tri_dung")
            if re.match(r"(cần|phải|hãy|nên|kiểm tra|tính lại|xem lại|chưa rõ|không rõ|không xác định)\b", right, re.I):
                # Advice proves nothing. It becomes a doubt, the other lines keep their weight.
                row["dung"] = True
                doubts.append(f"{row['muc']}: {right}")
                continue
            short, long = sorted((right.casefold(), now.casefold()), key=len)
            if short and re.fullmatch(re.escape(short) + r"\s*[(\[].*", long, re.S):
                row["dung"] = True  # the same value, one of them with an explanation
                continue
            if right.casefold() == now.casefold():
                row["dung"] = True
    return rows, "; ".join([*([str(data["nghi_ngo"])] if data.get("nghi_ngo") else []), *doubts])


UNDO = re.compile(r"không (?:được )?(?:lập|gửi|tạo|post)\b|(?:phải |cần )?(?:xóa|gỡ|rút lại|hủy)\b|bỏ phiếu", re.I)
AMBIGUOUS = re.compile(r"cách (?:đọc|hiểu)|hai nghĩa|nghiêng (?:về|mạnh)|mơ hồ|diễn giải|nếu hiểu", re.I)
OPEN = re.compile(r"\W*(?:chờ|chưa|trống|không (?:ghi|nêu|có)|n/a|none|null)\b|\W*$", re.I)


def settled(faults, doubt, sent):
    """An objection to what was already sent and cannot be taken back counts only when the auditor is sure how the rule reads."""
    if sent and AMBIGUOUS.search(doubt or "") and any(UNDO.search(str(f.get("gia_tri_dung"))) for f in faults):
        return []
    return faults


async def audit(client, budget, models, instruction, info, stage, payload, tools, execute, clock, until, trace):
    """List of proven faults, [] when everything holds, None when no usable verdict came in time.
    `execute(name, raw arguments)` runs one of `tools` for the auditor and returns text."""
    turns = 4 if tools else 2
    messages = [{"role": "system", "content": ASK.format(turns=turns)},
                {"role": "user", "content": instruction + "\n\nDỮ LIỆU GỐC:\n" + info + "\n\n" + STAGES[stage] + "\n" + payload}]
    record = {"stage": stage, "began": round(clock()), "calls": []}
    trace.setdefault("audits", []).append(record)
    for turn in range(turns):
        left = until - clock()
        if left < 12:
            break
        last = turn == turns - 1 or left < 40
        # The strongest model judges. A short wait for its quota costs less than a wrong objection.
        wait = budget.wait(messages, [VERDICT] if last else [*tools, VERDICT], "v-pro")
        if 0 < wait <= min(20, left - 40):
            await asyncio.sleep(wait)
            left = until - clock()
        response, model = await complete(client, budget, models, ["v-pro", "v-swift", "v-flash"], messages,
                                         [VERDICT] if last else [*tools, VERDICT], True, "off", 5000, limit=min(60, left))
        reply = response.choices[0].message
        call = next((c for c in reply.tool_calls or [] if c.type == "function"), None)
        entry = {"model": model, "response_id": response.id, "name": call and call.function.name, "arguments": call and call.function.arguments[:6000],
                 "usage": response.usage.model_dump(exclude_none=True) if response.usage else {}}
        record["calls"].append(entry)
        if call is None:
            messages.append({"role": "user", "content": "Phải gọi công cụ. Đủ căn cứ thì gọi ket_luan."})
            continue
        try:
            if call.function.name == "ket_luan":
                rows, doubt = verdict(call.function.arguments)
                record["faults"] = [r for r in rows if not r["dung"]]
                record["doubt"] = doubt
                record["ended"] = round(clock())
                return record["faults"]
            text = await execute(call.function.name, call.function.arguments)
        except (ValueError, TypeError, KeyError, AttributeError, TimeoutError, OSError) as exc:
            text = f"Sai cấu trúc hoặc lỗi: {str(exc)[:400]}. Sửa rồi gọi lại."
        entry["result"] = text[:1500]
        messages.append({"role": "assistant", "content": reply.content or "", "tool_calls": [{
            "id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}}]})
        messages.append({"role": "tool", "tool_call_id": call.id, "content": text[:9000]})
    record["ended"] = round(clock())
    return None


def told(faults):
    """The faults as text for the agent that does the work."""
    return "\n".join(f"- {r['muc']}: đang ghi {str(r.get('dang_ghi'))[:300]!r}, người soát cho là {str(r.get('gia_tri_dung'))[:400]!r}. Bằng chứng: {str(r.get('bang_chung'))[:500]}" for r in faults[:12]) + (
        "\nĐổi quyết định của hồ sơ nào thì làm luôn việc đi kèm mà đề yêu cầu cho quyết định mới: thư trả lời, mã lý do, danh sách trong tệp kết quả." if faults else "")
