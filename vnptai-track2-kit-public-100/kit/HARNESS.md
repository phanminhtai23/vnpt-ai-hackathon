# Harness Track 2

Chạy từ thư mục `kit` trong Ubuntu WSL. Đặt `.env.team` ngay tại đây. Giữ nguyên `tasks/`, `track2/` và các job đã chạy.

```bash
cd /mnt/d/Project/VNPT-AI-Hackathon/vnptai-track2-kit-public-100/kit
source /opt/vnpt-track2-venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1 LITELLM_LOCAL_MODEL_COST_MAP=True
python -m unittest discover -s tests -v
track2 doctor
track2 run -p tasks/examples/d5.xep-lich-phong-van.s0001 --agent-import-path goi_cua_doi.agent:LopAgent -n 1 --job-name "mail-$(date +%Y%m%d-%H%M%S)"
```

Đọc điểm sample tại `jobs/<job>/result.json`. Mở `jobs/<job>/<trial>/agent/trajectory.json` để xem model, ID phản hồi, công cụ và lượng token từng bước. Tên model ở tiêu đề Harbor là model mặc định do kit truyền vào. `steps[].model` ghi model thực sự trả lời. Trạng thái `finished` chỉ xác nhận vòng lặp đã hoàn tất kiểm tra cục bộ. Public không có bộ chấm tại máy.

## Từ đề đến kết quả

1. `task.py` phân tích văn bản đề, URL, dấu hiệu GUI, đầu ra, thư mục, tệp quy chế, mẫu JSON và các bước nghiệp vụ. Harness không đọc ID, thư mục đề trên máy hay đáp án mẫu.
2. `workspace.py` đọc tài liệu đã nêu, chuẩn bị thư viện Excel và trang đầu nếu đề cung cấp phiên web. Hai wheel trong `goi_cua_doi/wheels/` được chuyển bằng `environment.upload_file`, sau đó dùng trực tiếp qua PYTHONPATH trong task. Giữ cả hai khi đóng gói mã và image.
3. `agent.py` chọn model từng lượt, giữ nguyên đề, lịch sử gửi biểu mẫu và các cặp lời gọi–kết quả. Mỗi lượt xử lý một công cụ. Lời gọi bị cắt hoặc thiếu tham số bắt buộc không được thực thi. Giới hạn nội bộ là 72 lượt hoặc 560 giây cho task có hạn 600 giây.
4. `desktop.py` dùng ảnh, phím và chuột trên X11 hoặc API màn hình của kit. GUI chỉ có `screen`, `recall` cho bộ nhớ của chính agent, `finish` và `write_report` nếu đề yêu cầu tệp. Tài liệu PDF nằm ngoài ứng dụng chỉ được trích khi đề chỉ rõ đường dẫn trong `/app/files/`. Thao tác `fill` bấm vào ô một dòng và dùng Home, Shift+End, BackSpace rồi gõ giá trị. Harness kiểm tra tọa độ theo kích thước PNG, báo khi ảnh chưa đổi và từ chối lặp nguyên lệnh ghi quá hai lần liên tiếp.
5. Trước khi kết thúc, harness kiểm tra tệp bắt buộc, thư mục, dạng JSON, các khóa cố định suy ra được, độ đều cột CSV, cấu trúc XLSX. Với bài phức tạp còn đủ giờ, model rà lại chứng cứ một lần. Việc đánh giá tính đúng của nghiệp vụ, chất lượng đọc ảnh và trạng thái sau khi lưu còn phụ thuộc model.

## Đối chiếu 100 đề public

Có 37 dạng. Mỗi đề được so với môi trường trong `tests/test_harness.py`. 38 bài xử lý tệp, 39 bài web, 11 bài desktop qua HTTP và 12 bài X11. Có 71 đầu ra JSON, 11 XLSX, 8 CSV và 2 TXT. Trong 92 đề ghi tệp, 16 đề còn cần cây thư mục. 8 đề còn lại lưu trực tiếp trên phần mềm. 63 đề JSON có mẫu cho phép kiểm tra khóa cố định. Với khóa là mã đối tượng thay đổi, model phải đối chiếu danh sách thực tế.

| Nhóm | Số đề | Dạng đề và điểm cần kiểm tra |
|---|---:|---|
| D1 | 17 | Cập nhật giá, điều chỉnh tồn, nhập kho, duyệt phiếu chi GUI. Ghép đúng mã của cửa hàng, so ngày hiệu lực, số lượng thực giao và phạm vi phòng ban. |
| D2 | 17 | Lương, thanh toán nhà cung cấp, cộng theo tháng, điền giá trị, max theo nhóm, tách dòng, duyệt chi và nghỉ phép. Đọc mọi sheet, giữ mẫu, xử lý lịch, thứ tự lý do và ngoại lệ. |
| D3 | 17 | Dọn thư mục, phục hồi bản sao, phân tích nhật ký, dữ liệu cá nhân, cấu hình. Duyệt tệp ẩn và nén, xét bản xóa, quyền, ngoại lệ, múi giờ và bản đính chính. |
| D4 | 16 | Đối chiếu nhập kho, phiếu viết tay, tìm hóa đơn, tổng theo cửa hàng, tra danh sách, trích công văn, xem báo cáo, hợp đồng và hóa đơn trên màn hình. Đọc đủ trang, phóng vùng khó, đối chiếu tổng và tiêu đề CSV. |
| D5 | 16 | Cập nhật khách, chọn nhà cung cấp, đối chiếu ba bên, đơn B2B, dự thầu, bảo hành. Theo chuỗi thư, phụ lục, bảng giá, hồ sơ hết hạn, chữ ký, dấu và phiên bản. |
| D6 | 17 | Mã giảm giá, công tác phí, nghỉ phép, hạn mức nợ, hoàn tiền. Kiểm tra phạm vi yêu cầu, trạng thái cũ, giới hạn, phần được chấp nhận và mã lý do. |

## Tra lại dữ liệu trong một task

`memory.py` tách dữ kiện khỏi cửa sổ hội thoại. Lịch sử gần có ngân sách 32.000 ký tự với bài phức tạp, 22.000 với bài thường. Ghi chú đầu và cuối được giữ trong prompt. Các ghi chú giữa, nội dung PDF khởi tạo và kết quả shell có thể tìm lại bằng `recall`. Không đưa ảnh cũ vào bộ nhớ văn bản. Model cần ghi chú các chi tiết quan trọng nhìn thấy trong ảnh.

- `recall(source="index")` liệt kê nguồn, `recall(source="notes")` đọc ghi chú.
- `recall(source="all", query="điều chỉnh")` tìm đoạn khớp đầu tiên của mỗi nguồn. Dùng `recall(source="S3", offset=6000)` để đọc tiếp theo vị trí.
- `read_pages` lưu văn bản trích xuất thành tệp riêng trong `/tmp/pages-.../` của task. Mỗi URL có phần xem trước riêng. Mỗi trang và kết quả shell được lập chỉ mục tối đa 100.000 ký tự. Với trang dài hơn, dùng Python đọc tệp được chỉ ra. Tệp tải quá 5 MB hoặc dạng nhị phân cần tải riêng bằng curl có cookie.
- Nguồn đã lưu phản ánh thời điểm thu thập. Sau thao tác ghi, đọc mới trạng thái web để xác nhận.

## Chọn model và hạn mức

`gateway.py` đọc tên theo hậu tố trong `VNPTAI_MODELS`, độc lập với thứ tự do BTC cấp. V Flash ưu tiên viết mã, tính toán và Excel. V Swift đọc web, thao tác thông thường và xử lý khi gần hết giờ. V Pro đọc ảnh và xử lý quy tắc phức tạp.

Với bài phức tạp, Pro dùng `medium` lúc có quy chế PDF khởi tạo hoặc từ lượt thứ ba khi cần tổng hợp. Các lượt tổng hợp tiếp theo xét ảnh mới, số lượt đã qua, lỗi liên tiếp và thời gian còn lại. GUI ưu tiên `low` cho các lần xem lại giữa chừng. Khi chuyển qua Swift hoặc Flash ở lượt cần suy luận, harness gửi `chat_template_kwargs.enable_thinking=true`. Các lượt bật suy luận có `max_tokens=8192`. Gần hết hạn, ưu tiên kết thúc với chế độ thường. `steps[].thinking` ghi cấu hình đã yêu cầu, không đo chất lượng suy luận.

- **Vòng public** dùng `goi_cua_doi.agent:LopAgent`. Theo PDF API v1.2 mục 3.8, cả đội dùng chung 20 request/phút và 200.000 token/phút, chia Flash 80.000, Swift 66.700, Pro 53.300. Bộ đếm chia sẻ trong một tiến trình Harbor và đối soát theo usage thành công. Các tiến trình độc lập và người khác dùng chung key vẫn có thể làm phát sinh 429. Khi gặp 429, harness chờ sang phút mới. Hạn mức ngày do gateway quản lý.
- **Vòng private** dùng `goi_cua_doi.agent:PrivateAgent` theo tài liệu vòng 2 mục 6.1–6.3. Mỗi task có riêng 30 request và 300.000 token mỗi phút, tối đa 5 request đồng thời. Harness gọi tuần tự từng task. `submission.json` ở gốc kit đã khai báo lớp này. Khi đóng gói vòng 2, đặt file đó ở gốc code.zip cạnh `goi_cua_doi/`. Không nén nguyên kit. Chưa có phép đo trên bộ private.

## Kết quả kiểm tra ngày 25/12/2026

| Job trong `jobs/` | Phiên bản trong trajectory | Bài | Điểm | Lượt model | Token theo usage |
|---|---|---|---:|---:|---:|
| `vnpt-v020-excel01` | 0.2.0 | D2 tra nhiều mã | 1,0 | 4 | 11.665 |
| `vnpt-v020-mail01` | 0.2.0 | D5 xếp lịch phỏng vấn | 1,0 | 53 | 508.330 |
| `vnpt-v020-mail02` | 0.2.1 | D5 xếp lịch phỏng vấn | 1,0 | 35 | 387.432 |
| `vnpt-v020-x1103` | 0.2.2 | D4 xem hợp đồng public | Không chấm tại máy | 10 | 42.254 |

Các điểm trên thuộc từng lần chạy có bộ chấm. Kết quả của hai lượt D5 còn chịu ảnh hưởng của độ trễ gateway và biến thiên đầu ra model. Bản 0.2.2 bổ sung điều khiển GUI và nhắc dừng rà soát khi đã đủ chứng cứ. Với D4, `artifacts/out/db_diff.jsonl` xác nhận ứng dụng đã lưu ba trường. Chưa có điểm tổng cho bản này.

Để tránh làm trùng thao tác, `submit_form` giữ lịch sử ngay trước khi gửi và khóa theo mã nghiệp vụ, nội dung hoặc thư được trả lời. Nếu gặp timeout, kiểm tra trạng thái bằng GET. Trong bài phức tạp còn đủ giờ, nếu hai lượt gần nhất chưa bật suy luận, harness giữ đề xuất ghi web đầu tiên để model rà lại trước khi gửi. Cơ chế này chỉ áp dụng trực tiếp cho `submit_form`. `web_guard.py` nhận diện cờ của curl/wget và phân tích cú pháp lời gọi Python thông dụng, cho phép đọc biểu mẫu chứa `method="post"`. Bộ lọc này không phải lớp cách ly bảo mật.

## Kiểm tra bài gui.local khi chưa có đáp án

Trong Chromium, `find` dùng Ctrl+F để tìm mã trên trang đang xem. Gợi ý vị trí chữ xanh được ước lượng từ pixel ảnh chụp nếu nhận diện được. Agent vẫn cần kiểm tra bằng mắt trước khi thao tác.

```bash
python tests/inspect_gui.py jobs/vnpt-v031-gui-http02
```

Chạy sau khi kit thu thập xong artifact. Công cụ kiểm tra trạng thái agent, dòng kết thúc của hai log, số thao tác, thay đổi ứng dụng và báo cáo. Với báo cáo có `da_duyet` và `tu_choi`, công cụ tìm mã và lý do tương ứng trong bản ghi đã đổi. Thiếu một mã có thể do ứng dụng dùng ID nội bộ. Cần kiểm tra lại phạm vi, tính đúng của quyết định và những mã bị bỏ sót. Số thao tác không bao gồm dòng tổng kết. Công cụ này chỉ dùng ở máy đội, không đưa vào harness.

## Chạy batch public khi sẵn sàng

Chọn một mã chưa dùng. Ví dụ dưới đây dùng `b0005`. Kiểm tra quota đội trước khi chạy. Nên bắt đầu với một task đồng thời và chỉ chạy một tiến trình batch.

```bash
track2 batch run --batch-id b0005 --agent-import-path goi_cua_doi.agent:LopAgent -n 1
track2 submit pack b0005
```

Chỉ đóng gói sau khi batch đã chạy đủ. ZIP do kit tạo ở `kit/batch_b0005.zip`. Lệnh chạy thử `track2 run` độc lập không thay thế batch. Không sửa job để nộp. Không đưa `.env.team`, key, log hay dữ liệu đề vào gói mã nguồn vòng 2.
