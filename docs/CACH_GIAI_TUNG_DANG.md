# Cách giải từng dạng bài (37 dạng, 100 bài public)

Cập nhật: 30/12/2026, harness v0.6.6. Đọc [THIET_KE_HARNESS.md](THIET_KE_HARNESS.md) trước để hiểu luồng chung.

**Cách đọc:**

- Harness **không nhận dạng theo tên dạng hay mã bài**. Mục "Giải" là các bước mô hình được dẫn tới nhờ dữ liệu đọc sẵn, câu lệnh, gợi ý nghiệp vụ và một số hàm tính sẵn. Mô hình vẫn có thể làm lệch.
- Con số (hạn mức, số ngày, tỉ lệ) lấy từ một bài mẫu của mỗi dạng. **Bài khác cùng dạng có thể đổi số, thêm điều khoản hoặc đổi thứ tự ưu tiên**, nên harness luôn đọc quy chế của chính bài đó.
- Bảng tổng hợp do đội tự chấm, ba batch đều chạy đủ 100 bài: `b0005` là v0.5.0 (BTC chấm 82), `b0007` là v0.6.0 (BTC chấm 91,2), `b0008` là v0.6.5 (BTC chấm 91,8). Cột "chạy lại" lấy lần chạy gần nhất của bài đó bằng v0.6.6 (job `v8a` tới `v9c`, trừ `v8f` hỏng lúc khởi động). Đúng khi chạy lại **không bảo đảm** đúng ở batch sau, vì mô hình không trả lời giống nhau mỗi lần.

## Bảng tổng hợp

<!--BANG-->
| Dạng | Môi trường | `b0005` đúng | `b0007` đúng | `b0008` đúng | Sai ở `b0008`, chạy lại đã đúng | Còn sai |
|---|---|---:|---:|---:|---|---|
| d1.cap-nhat-gia-hang-loat | Web | 4/4 | 3/4 | 4/4 |  |  |
| d1.dieu-chinh-ton-kho | Web | 3/5 | 5/5 | 4/5 | s0106 |  |
| d1.duyet-phieu-chi-gui | Chromium | 2/3 | 3/3 | 2/3 | s0116 |  |
| d1.nhap-kho-theo-giao-hang | Web | 5/5 | 3/5 | 5/5 |  |  |
| d2.bang-cong-luong | Tệp | 1/2 | 2/2 | 1/2 | s0101 |  |
| d2.cong-theo-thang | Tệp | 2/2 | 2/2 | 2/2 |  |  |
| d2.dien-gia-tri | Tệp | 2/2 | 2/2 | 2/2 |  |  |
| d2.duyet-chi-quy | Cửa sổ | 1/2 | 2/2 | 2/2 |  |  |
| d2.duyet-don-nghi-phep | Cửa sổ | 2/2 | 1/2 | 1/2 | s0100 |  |
| d2.duyet-thanh-toan-ncc | Tệp | 3/3 | 3/3 | 3/3 |  |  |
| d2.max-theo-nhom | Tệp | 2/2 | 2/2 | 2/2 |  |  |
| d2.tach-thanh-dong | Tệp | 2/2 | 1/2 | 2/2 |  |  |
| d3.don-thu-muc-chung | Tệp | 3/4 | 4/4 | 3/4 | s0100 |  |
| d3.khoi-phuc-sao-luu | Tệp | 2/3 | 3/3 | 3/3 |  |  |
| d3.phan-tich-nhat-ky | Tệp | 3/4 | 4/4 | 3/4 | s0100 |  |
| d3.ra-soat-du-lieu-ca-nhan | Tệp | 1/3 | 3/3 | 3/3 |  |  |
| d3.sua-cau-hinh | Tệp | 3/3 | 2/3 | 3/3 |  |  |
| d4.doi-chieu-nhap-kho | Cửa sổ | 2/2 | 2/2 | 2/2 |  |  |
| d4.hoa-don-viet-tay | Tệp | 1/3 | 1/3 | 1/3 | s0100, s0104 |  |
| d4.tim-hoa-don | Tệp | 0/1 | 1/1 | 1/1 |  |  |
| d4.tong-theo-cua-hang | Tệp | 1/1 | 1/1 | 1/1 |  |  |
| d4.tra-danh-sach | Tệp | 1/1 | 1/1 | 1/1 |  |  |
| d4.trich-cong-van | Tệp | 2/2 | 2/2 | 2/2 |  |  |
| d4.xem-bao-cao | Cửa sổ | 2/2 | 2/2 | 2/2 |  |  |
| d4.xem-hop-dong | Cửa sổ | 2/2 | 2/2 | 2/2 |  |  |
| d4.xem-tim-hoa-don | Cửa sổ | 1/2 | 2/2 | 2/2 |  |  |
| d5.cap-nhat-thong-tin-khach | Chromium | 0/2 | 1/2 | 1/2 | s0102 |  |
| d5.chon-nha-cung-cap | Chromium | 0/2 | 1/2 | 1/2 | s0101 |  |
| d5.doi-chieu-ba-ben | Web | 2/3 | 3/3 | 3/3 |  |  |
| d5.don-hang-b2b | Web | 0/3 | 3/3 | 3/3 |  |  |
| d5.ho-so-du-thau | Web | 1/3 | 3/3 | 3/3 |  |  |
| d5.tra-cuu-bao-hanh | Web | 3/3 | 2/3 | 2/3 | s0101 |  |
| d6.ap-dung-ma-giam-gia | Web | 4/4 | 3/4 | 4/4 |  |  |
| d6.cong-tac-phi | Web | 4/4 | 4/4 | 4/4 |  |  |
| d6.duyet-nghi-phep | Chromium | 2/2 | 2/2 | 2/2 |  |  |
| d6.han-muc-cong-no | Chromium | 0/2 | 2/2 | 2/2 |  |  |
| d6.hoan-tien | Web | 5/5 | 5/5 | 5/5 |  |  |
| **Tổng** | | **74/100** | **88/100** | **89/100** | **11/11 bài** | **0 bài** |

<!--HET BANG-->

## Bốn khuôn giải chung

Mỗi dạng bên dưới dùng một trong bốn khuôn, phần riêng chỉ ghi điểm khác.

**Khuôn TỆP:** đọc sẵn mọi tệp và ảnh → lập phân tích → một script tính và ghi → kiểm định dạng → rà soát.

**Khuôn WEB:** đọc sẵn cả ứng dụng, đính kèm, form → lập phân tích → script tính, ghi `answer.json` và `/tmp/gui.json` → `submit_form` gửi hết → đọc lại một vài hồ sơ → xong.

**Khuôn CHROMIUM:** chụp sẵn danh sách và quy chế → lọc rồi `visit` mọi hồ sơ cần xét → xem trang liên quan → chốt quyết định, `write_report` → `decide` cả bảng quyết định trong một lượt (danh sách điền thẳng trên dòng thì dùng `set` rồi Lưu) → nhìn trạng thái đã lưu.

**Khuôn CỬA SỔ:** đọc quy chế từ tệp → `visit rows` mọi hồ sơ → chốt quyết định kèm số dòng → mỗi lượt bấm nút cho hồ sơ đang hiện đúng, rồi chọn hồ sơ kế → `write_report`.

---

## Nhóm d1. Vận hành kho, giá, phiếu chi

### d1.cap-nhat-gia-hang-loat: cập nhật giá hàng loạt

- **Đề:** cập nhật giá nhập và giá bán theo bảng giá mới, trừ mặt hàng thuộc ngoại lệ của quy chế.
- **Giải (WEB):** lấy bảng giá trong đề hoặc trong ảnh → tìm đúng mã `SP…` → áp ngoại lệ nếu quy chế có, ví dụ hàng đang khuyến mãi vào ngày hiệu lực thì giữ giá bán kèm mã lý do → gửi từng mặt hàng.
- **Bẫy:** mã của nhà cung cấp khác mã cửa hàng; khuyến mãi áp cho cả nhóm nhưng có nhóm loại trừ; form phải gửi đủ các trường không đổi.
- **Từng sai:** mặt hàng ngừng kinh doanh được bỏ qua đúng nhưng quên ghi vào báo cáo. Nay harness so lời kết với tệp kết quả.

### d1.dieu-chinh-ton-kho: điều chỉnh tồn kho sau kiểm kê

- **Đề:** từ biên bản kiểm kê, lập phiếu điều chỉnh cho mã bị lệch và phân loại.
- **Giải (WEB):**
  - Tồn lúc chốt = tồn hiện tại − nhập sau ngày kiểm + xuất sau ngày kiểm.
  - Chênh lệch = số đếm − tồn lúc chốt. Khác 0 thì lập phiếu có số biên bản.
  - Thiếu trong mức hao hụt cho phép là `TRONG_DINH_MUC`, còn lại là `CHO_XU_LY`.
- **Bẫy:** lấy nhầm tồn hiện tại; phiếu đúng ngày kiểm **không** tính; chỉ tính đúng kho; biên bản dạng ảnh; hàng giữ hộ (tùy bài).

### d1.duyet-phieu-chi-gui: duyệt phiếu chi trên trình duyệt

- **Đề:** duyệt hoặc từ chối mọi phiếu chờ duyệt của một phòng.
- **Giải (CHROMIUM):** `visit` từng phiếu của đúng phòng → đọc số tiền và nhìn chữ ký, con dấu trên ảnh → từ chối theo thứ tự ưu tiên, ví dụ thiếu chữ ký trước, vượt hạn mức sau → cộng tổng tiền đã duyệt.
- **Bẫy:** phiếu phòng khác không được đụng; đúng bằng hạn mức vẫn hợp lệ; có bài thêm ngưỡng cần Giám đốc ký.

### d1.nhap-kho-theo-giao-hang: nhập kho theo phiếu giao

- **Đề:** từ ảnh phiếu giao, lập phiếu nhập, đóng đơn mua, báo chênh lệch.
- **Giải (WEB):**
  - Từ chối cả phiếu nếu đơn mua không hợp lệ hoặc sai nhà cung cấp (so cả tên và mã số thuế).
  - Số đạt = thực nhận − hỏng. Còn phải giao = đặt − đã nhận. Số nhập = số nhỏ hơn.
  - Ghi `HONG`, `GIAO_THUA`, `GIAO_THIEU`; một dòng có thể có nhiều loại.
  - Chỉ đóng đơn khi phiếu ghi là giao lần cuối và vẫn còn thiếu.
- **Bẫy:** dùng số **viết tay**, không dùng số in; phiếu gộp nhiều đơn phải tách phiếu nhập; kho lấy theo đơn mua.
- **Từng sai:** nhập 120 trong khi đơn chỉ còn phải giao 90; đóng đơn dù phiếu không ghi "giao lần cuối" và chính model còn nghi ngờ. Nay cả hai đều bị giữ lại trước khi gửi.

---

## Nhóm d2. Bảng tính và xét duyệt nội bộ

### d2.bang-cong-luong: lập bảng lương

- **Giải (TỆP):** ngày công chuẩn → lương theo công → làm thêm theo hệ số từng loại ngày → phụ cấp → đi muộn, bảo hiểm, thuế → thực lĩnh. Viết thành hàm theo đúng từng điều.
- **Bẫy:** thử việc tính khác; phụ cấp trách nhiệm có điều kiện đủ công; làm tròn từng khoản đúng một lần, trước khi cộng; chép thiếu một số 0 ở mức giảm trừ người phụ thuộc.

### d2.cong-theo-thang: cộng chi phí theo kỳ

- **Giải (TỆP):** chuẩn hóa ngày, tiền, số chứng từ → gán kỳ từ ngày 26 tháng trước tới ngày 25 → bỏ chứng từ nhập trùng → tìm chứng từ bị hủy qua nghĩa của ghi chú → cộng.
- **Bẫy:** phiếu hủy nằm ở kỳ khác vẫn hủy chứng từ gốc; `5/3/2026` là ngày 5 tháng 3; ghi chú hủy viết nhiều kiểu, có câu phủ định.

### d2.dien-gia-tri: sửa bảng điểm theo phiếu việc

- **Giải (TỆP):** làm lần lượt từng việc trên dữ liệu **đã cập nhật** của việc trước. Phiếu phúc khảo thì đọc nghĩa trạng thái, lấy phiếu được duyệt có ngày muộn nhất.
- **Bẫy:** làm sai thứ tự; ô gộp tên lớp; ô trống khác điểm 0; trần 10 điểm; học viên trùng tên.

### d2.duyet-chi-quy: duyệt chi trên phần mềm Sổ quỹ

- **Giải (CỬA SỔ):** `visit rows` các phiếu đúng tuần → với mỗi phiếu xét dấu hủy, chứng từ, hạn mức, số dư → xử lý theo **thứ tự nộp**, trừ dần số dư → `pick` đúng mã khi từ chối.
- **Bẫy:** thứ tự nộp in trên ảnh, không phải thứ tự dòng; dấu "PHIẾU ĐÃ HỦY" nằm ở phần bị che; mã mặc định trong hộp thường không phải mã cần chọn; hết số dư cho một phiếu thì vẫn xét tiếp phiếu sau.
- **Từng sai:** model chọn dòng và bấm nút trong cùng một lượt nên duyệt nhầm phiếu. Nay chỉ được bấm cho hồ sơ đang hiện trên màn hình. Lần khác model định mở hộp mã mà bấm trúng nút duyệt của phiếu cần từ chối. Nay harness chặn một lần khi hồ sơ vừa chọn mã lại bấm vào nút đã dùng để duyệt.

### d2.duyet-don-nghi-phep: duyệt nghỉ phép trên phần mềm Chấm công

- **Giải (CỬA SỔ):** đọc bảng trực ở tab "Bảng công" → sang tab đơn → xét đơn của đúng phòng theo **ngày nộp**: thử việc, hết phép, nối kỳ lễ, trùng ca trực.
- **Bẫy:** số phép tính theo ngày làm việc, còn nối kỳ lễ tính theo ngày dương lịch; hai đơn cùng người chồng ngày thì đơn sau bị từ chối nếu đơn trước đã duyệt.
- **Từng sai:** bấm trúng dòng bên cạnh rồi duyệt luôn. Nay bấm vào danh sách thì phải nhìn ảnh trước khi thao tác tiếp.

### d2.duyet-thanh-toan-ncc: xét thanh toán nhà cung cấp

- **Giải (TỆP):** đọc mọi thư theo thời gian → xác định còn tạm giữ không, hóa đơn thay thế, nghiệm thu bổ sung, miễn phạt → xét Điều 1, 2, 3 theo thứ tự → tính phạt trễ và trừ tạm ứng.
- **Bẫy:** thư sau thu hồi thư trước; người gửi không đủ thẩm quyền; miễn phạt vượt hạn ủy quyền hoặc quá giá trị cho phép; trễ quá 3 ngày thì phạt tính từ ngày đầu.

### d2.max-theo-nhom: tìm doanh thu lớn nhất theo nhóm

- **Giải (TỆP):** chuẩn hóa mã chi nhánh và tháng → bỏ dòng tạm tính → cộng điều chỉnh vào dòng gốc → gộp chi nhánh sáp nhập từ tháng hiệu lực → so sánh → ghi đúng cột đích.
- **Bẫy:** "đã chốt, không còn tạm tính" là dòng thường; dòng điều chỉnh luôn để trống kết quả.
- **Từng sai:** script so tháng theo (tháng, năm) nên coi 12/2026 là sau 02/2027 và gộp sáp nhập quá sớm. Nay harness nhắc đổi sang (năm, tháng).

### d2.tach-thanh-dong: tách một ô thành nhiều dòng

- **Giải (TỆP):** tách theo xuống dòng, phẩy, chấm phẩy → bỏ tiền tố, lấy số → đọc nghĩa ghi chú → bỏ đơn lặp trong cùng nhân viên → ghi số thật.
- **Bẫy:** đơn không thành nhưng không có chữ "hủy"; "(không hủy)" vẫn giữ; nhân viên không có đơn vẫn có một dòng.
- **Từng sai:** chỉ ghi mã nhân viên ở dòng đầu, các dòng lặp để trống. Nay harness báo cột khóa trống.

---

## Nhóm d3. Tài liệu và hệ thống

### d3.don-thu-muc-chung: dọn thư mục dùng chung

- **Giải (TỆP):** lập bảng mỗi tệp một dòng (dự án, loại, ngày phê duyệt, tình trạng) → băm tìm bản trùng → bỏ dự thảo, bản bị giữ lại → với mỗi cặp dự án và loại, chép bản mới nhất sang tên chuẩn.
- **Bẫy:** tên tệp như "final" không đáng tin; chỉ dùng ngày phê duyệt cuối; dấu niêm phong bị gạch là hết hiệu lực; dự án có mốc chốt riêng.

### d3.khoi-phuc-sao-luu: khôi phục từ gói sao lưu

- **Giải (TỆP):** đọc quyền của người yêu cầu tại mốc thời gian → kiểm SHA-256 từng gói → tìm gói toàn phần hợp lệ mới nhất → áp các gói gia tăng nối tiếp → áp tệp `.wh.*` để xóa → bỏ `.tmp`, `.bak` → chỉ chép thư mục được phép.
- **Bẫy:** gói bị đình chỉ trong nhật ký lưu trữ (dấu ✗) thì bỏ qua nhưng **không** ghi vào `ban_hong`; gói sau mốc; gói mồ côi; quyền tạm khóa hoặc hết hạn.
- **Khó:** khoảng 14 tệp scan, mỗi tệp 4 trang.
- **Harness làm sẵn:** đọc mốc thời gian và các gói có dấu ✗, chạy `sao_luu()` rồi đưa kết quả vào đầu bài. Model chỉ còn xét quyền và chọn thư mục được phép.

### d3.phan-tich-nhat-ky: tổng hợp nhật ký dịch vụ

- **Giải (TỆP):** đọc mọi `.log`, tệp xoay vòng, `.gz` → bốn kiểu dòng → đổi sang giờ Việt Nam rồi mới lọc ngày → đổi tên phụ của dịch vụ → chỉ đếm mức `ERROR`, bỏ `[PROBE]` và lỗi trong giờ bảo trì → tìm khoảng thiếu từ 2 giờ liền.
- **Bẫy:** `WARN` có chữ ERROR trong nội dung; dòng stack trace không phải sự cố; dòng có dấu ✗ hoặc gạch ngang trong bảng ảnh; bảo trì chỉ áp cho đúng dịch vụ; mục `den_gio_vn` là giờ cuối bị thiếu.
- **Khó:** hàng chục phiếu scan nhưng phần lớn chỉ để gây nhiễu.
- **v0.6.6:** harness trích sẵn bảng mọi dòng mức lỗi và các giờ có nhật ký. Từng sai vì khung "03:00, 04:00, 05:00" bị hiểu là hết lúc 05:00 (đúng là hết 05:59), và vì tính giờ bảo trì được miễn trừ là khoảng thiếu.

### d3.ra-soat-du-lieu-ca-nhan: tìm tệp chứa dữ liệu cá nhân

- **Giải (TỆP):** đọc nội dung từng tệp kể cả ảnh → tìm CCCD, số điện thoại, hộ chiếu → trừ mã loại trừ và dòng ✗ → tệp CSV dùng mã thay thế thì tra từ điển theo hệ, trường, ngày hiệu lực → chép tệp có dữ liệu, giữ nguyên đường dẫn.
- **Bẫy:** số giống CCCD nhưng là mã hợp đồng; dữ liệu bị gạch; nhiều dòng từ điển cùng khớp thì lấy `tu_ngay` muộn nhất; báo cáo không được ghi số thật.
- **Khó:** đọc sai một tệp là sai danh sách, có bài 46 tệp.
- **Harness làm sẵn:** `du_lieu_ca_nhan()` quét mọi tệp trước lượt đầu và đưa bảng kết quả kèm lý do loại trừ.

### d3.sua-cau-hinh: áp phiếu thay đổi cấu hình

- **Giải (TỆP):** với mỗi phiếu kiểm người duyệt còn thẩm quyền vào ngày duyệt, đủ dấu ✓ cho mọi tệp liên quan, không bị phiếu bổ sung hủy, không mở `0.0.0.0` → áp thay đổi và đồng bộ mọi tệp liên quan → xuất đủ mọi tệp.
- **Bẫy:** đổi cổng phải sửa ở `.env`, `.service`, `.conf`, `.json`; tệp không đổi vẫn phải xuất; không sửa khóa ngoài phiếu.
- **Từng sai:** ngược hai ô phút và giờ của cron; từ chối phiếu vì người duyệt thiếu quyền trên `app.json`, trong khi máy không có tệp này và quy chế chỉ áp "nếu có"; đưa mã `DV-...` vào danh sách chỉ nhận `YC-...`. Nay cả ba đều có chốt kiểm bằng code.
- **Từng sai (s0101, v0.6.4):** máy nhắc bỏ mã `DV-...` khỏi báo cáo thì model hoàn tác luôn các tệp `svc_*.env`; đổi nhầm dòng `listen 8443` khi phiếu chỉ đổi cổng 8080. v0.6.5 nói rõ là giữ nguyên tệp và kiểm cả hai lỗi này.

---

## Nhóm d4. Đọc chứng từ

### d4.doi-chieu-nhap-kho: đối chiếu hóa đơn với biên bản

- **Giải (CỬA SỔ):** lật các trang → tìm mặt hàng nhận thiếu → tiền hàng theo số nhận đạt × đơn giá, cộng thuế, làm tròn xuống → điền form, bấm "Lưu đáp án".
- **Bẫy:** phải lưu trong phần mềm, không có tệp kết quả.

### d4.hoa-don-viet-tay: nhập phiếu thu viết tay

- **Giải (TỆP):** đọc ảnh hai lần → mỗi số phiếu một dòng → so số tiền bằng số với bằng chữ → ghi CSV.
- **Bẫy:** số và chữ lệch thì lấy **chữ**; nhiều ảnh cùng một phiếu; giữ số 0 ở đầu; dấu tiếng Việt trong tên.
- **Harness làm sẵn:** ảnh được cắt dải phóng to cho hai model chép; chữ số viết tay được ba model đọc riêng rồi bỏ phiếu.
- **Khó:** tên và lý do viết tay dễ sai một chữ, ví dụ "tiền" đọc thành "điện". Số phiếu mờ thì so với phiếu liền kề (0480 rồi tới 0481). Dạng này vẫn hên xui. Đáp án tham khảo của đội cũng cần xem lại bằng mắt.
- **v0.6.1:** các lần đọc khác nhau thì ba model bỏ phiếu xem cách đọc nào có nghĩa.
- **v0.6.6:** đề nói "viết tay" thì luôn đọc kỹ; so từng từ giữa các lần đọc; số phiếu đọc ra 0565 hay 0568 thì lấy số liền với phiếu bên cạnh (0569 → 0568).

### d4.tim-hoa-don: tìm một hóa đơn trong thư mục ảnh

- **Giải (TỆP):** đọc mọi ảnh → lọc đúng tên cửa hàng → đúng ngày → ghi năm cột, có tổng cả ba hóa đơn.
- **Bẫy:** cửa hàng tên gần giống; trường bị mờ ghi `không đọc được`; tổng bị mờ thì cột tổng ba hóa đơn cũng vậy; địa chỉ chép đủ.

### d4.tong-theo-cua-hang: tổng tiền theo cửa hàng

- **Giải (TỆP):** đọc 7 hóa đơn → gộp theo đúng tên → một sheet `Tong hop`.
- **Bẫy:** hai cửa hàng tên gần giống; một hóa đơn mờ tổng tiền thì cả cửa hàng ghi `không đọc được`.

### d4.tra-danh-sach: lọc danh sách trong PDF

- **Giải (TỆP):** trích bảng giữ cột → lọc theo tháng và số lượng → CSV không tiêu đề.
- **Bẫy:** tên hàng xuống dòng; lấy cột Thành tiền chứ không phải đơn giá.

### d4.trich-cong-van: trích thông tin công văn

- **Giải (TỆP):** đọc văn bản → ghi `tên=giá trị` nguyên văn.
- **Bẫy:** số của công văn bị thay thế; nơi nhận chính khác danh sách cuối trang; không lấy dấu câu cuối.

### d4.xem-bao-cao: lấy số từ báo cáo trên màn hình

- **Giải (CỬA SỔ):** lật hết trang → đọc số hiệu, bảng chi nhánh → tính tỷ suất hai chữ số thập phân → điền và lưu.
- **Bẫy:** nhầm cột năm; lấy nhầm lợi nhuận trước thuế.

### d4.xem-hop-dong: lấy số từ hợp đồng trên màn hình

- **Giải (CỬA SỔ):** lật hết trang → tìm lương chính thức và phụ cấp ở hai điều khác nhau → cộng → điền và lưu.
- **Bẫy:** lương thử việc; phụ cấp khác loại.

### d4.xem-tim-hoa-don: tìm hóa đơn trên màn hình

- **Giải (CỬA SỔ):** lật từng chứng từ → tìm đúng cửa hàng → điền bốn trường → lưu.
- **Bẫy:** tên gần giống; định dạng thời gian; trường bị mờ.

---

## Nhóm d5. Việc nhiều nguồn, có hộp thư

### d5.cap-nhat-thong-tin-khach: cập nhật hồ sơ khách

- **Giải (CHROMIUM):** mở các yêu cầu cập nhật để lấy mã số thuế hiện có → mở thư **mới nhất** của từng khách, nhìn giấy chứng nhận → thiếu dấu đỏ là `THIEU_DAU`, lệch mã số thuế là `SAI_MST`, còn lại `CHAP_NHAN` → đóng yêu cầu được chấp nhận → mỗi khách một thư đủ 4 dòng nhãn.
- **Bẫy:** không đóng yêu cầu bị từ chối; yêu cầu không liên quan; dấu tiếng Việt trong thư; địa chỉ chép đủ.
- **Khó:** phải viết nhiều thư qua giao diện, tốn giờ nhất trong nhóm Chromium. v0.6.0 điền cả thư trong một thao tác và bỏ bớt thời gian chờ.
- **Từng sai:** không nhận ra ô "Nội dung" nhiều dòng nên bấm nhầm "Gửi", thư đi với thân trống.
- **v0.6.6:** có lần model gõ `ketoon@` thay vì `ketoan@`, thư đi sai địa chỉ. Nay địa chỉ khác bản đã đọc một hai chữ thì harness dừng lại hỏi.
- **Hết giờ vì:** ô "Nội dung" chỉ hiện các dòng cuối nên model tưởng gõ thiếu và kiểm đi kiểm lại; lô thao tác có nút "Gửi" bị từ chối cả lô. v0.6.2 báo rõ là đã gõ đủ, và chạy phần trước nút thay vì từ chối.

### d5.chon-nha-cung-cap: chọn nhà cung cấp

- **Giải (CHROMIUM):** `visit` thư yêu cầu, quy chế và mọi báo giá → loại báo giá hết hạn, thiếu dấu hoặc chữ ký, giao quá hạn → với **từng kho**: làm tròn lên số kiện, chiết khấu theo ngưỡng, phí giao hoặc miễn phí → chọn tổng thấp nhất → gửi một thư đủ 3 dòng nhãn, bấm xác nhận.
- **Bẫy:** tính gộp các kho là sai; bằng ngưỡng thì được hưởng; báo giá thua giá không ghi vào `bi_loai`; trang "Xác nhận thao tác" chưa bấm là chưa gửi; con dấu ghi "đã ký và đóng dấu" là đủ cả chữ ký lẫn dấu.
- **Harness làm sẵn:** `chi_phi_noi_nhan()` tính riêng từng kho. Model tự viết công thức thì bị chặn một lần. Kết quả loại hết báo giá cũng bị hỏi lại một lần.
- **Từng sai:** lấy giá một kiện nhân thêm số chiếc; dòng "Báo giá bị loại" ghi kèm mã lý do trong khi đề chỉ xin mã NCC. Cả hai nay đều có chốt chặn.
- **v0.6.6:** model truyền giảm giá `0.04` thay vì `4` làm tổng tiền sai. Nay hàm bắt ghi rõ đơn vị. Bấm tên tệp quy chế trong danh sách thư chỉ mở ra thư, nay harness tự bấm tiếp tới tệp. Bài s0103 từng gửi thư chỉ có dòng chào vì model tách từng dòng thành từng ô; nay harness gộp lại thành một nội dung.
- **Hết giờ vì:** chờ hạn mức model gần nửa thời gian và mở nhầm tab. Nay harness tự tìm hồ sơ ở mọi tab.

### d5.doi-chieu-ba-ben: đối chiếu đơn mua, kho, hóa đơn

- **Giải (WEB):** với mỗi phiếu chi của phòng Mua sắm:
  - Đơn mua: chỉ lấy dòng ✓.
  - Nhập ròng = nhập kho − xuất trả.
  - Đã trả ròng = CHI − DAO, chỉ dòng `DA_GHI_SO` tới ngày chốt. Còn lại = hóa đơn − đã trả ròng.
  - Xét theo thứ tự `SAI_MST`, `TRUNG_HOA_DON`, `NHAP_THIEU`, `LECH_DON_GIA`.
  - Phiếu bị từ chối: gửi một thư 3 dòng nhãn.
- **Bẫy:** `but_toan` phải liệt kê mọi dòng sổ đã tính, kể cả phiếu bị từ chối; giữ số 0 đầu số hóa đơn; còn lại khác 0 thì chưa phải trùng.

### d5.don-hang-b2b: xử lý đơn đặt hàng qua thư

- **Giải (WEB):** đọc thư trong ngày theo thời gian → áp thông báo mới về nhóm giá và hàng ngừng bán → lấy đơn hiệu lực cuối của từng khách → nếu có phụ lục thì tính phần còn giao theo từng kho → tạo một đơn mỗi khách → trả lời vào thư mới nhất, có dòng `Tổng cộng`.
- **Bẫy:** khách sửa đơn ở thư sau; giá khách ghi khác bảng giá thì báo `gia_lech` nhưng dùng giá đúng; thư chỉ hỏi giá không tạo đơn; phụ lục dự thảo; giao thừa ở kho này không bù kho khác.
- **Harness làm sẵn:** phần còn giao được tính sẵn bằng `con_giao()` ngay lúc đầu và đưa vào đề bài (tài liệu trước đây đã ghi vậy nhưng thực tế nó chưa chạy lần nào, tới cuối v0.6.6 mới chạy). Trước khi gửi, harness nêu tên thư của khách chưa được trả lời. Sau đó harness kiểm tổng các dòng đơn có bằng `Tổng cộng` trong thư, mỗi khách chỉ một thư, và không trả lời thư đề không yêu cầu. Thư chỉ hỏi giá do ba model bỏ phiếu giữ lại, model đòi gửi thì bỏ phiếu lần hai.
- **Từng sai:** tính ra 25 nhưng gõ vào đơn là 22; trả lời cả thư cũ lẫn thư mới của một khách; bỏ sót đơn viết ngay trong thân thư vì không có tệp đính kèm.
- **Khó:** nhiều nguồn ghi đè nhau.

### d5.ho-so-du-thau: chuẩn bị hồ sơ dự thầu

- **Giải (WEB):** đọc thư mời thầu, đính chính, công văn làm rõ → ra danh mục và hạn hiệu lực tối thiểu → lập bảng mỗi tài liệu (loại, ngày hết hạn, điều kiện kỹ thuật) → băm tìm bản trùng → chép bản đạt sang tên bắt buộc → trả lời thư mời thầu **gốc**.
- **Bẫy:** đính chính đổi thời hạn; hạn tính bằng ngày cấp cộng số ngày; tài liệu hết hạn khác với tài liệu không đạt kỹ thuật; dòng ✗.
- **Khó:** nhiều scan nhiều trang.

### d5.tra-cuu-bao-hanh: xử lý yêu cầu bảo hành

- **Giải (WEB):** với mỗi yêu cầu, lấy serial từ thư hoặc tem (dòng ✓) → tra ngày giao và SKU → mốc là ngày giao, hoặc ngày trả của lần đổi mới gần nhất → cộng số tháng → cộng số ngày sửa sau khi **hợp nhất khoảng trùng** → so với hôm nay → gửi thư, đóng yêu cầu khi đơn đã giao.
- **Bẫy:** đơn chưa giao thì không đóng; sửa do lỗi người dùng không gia hạn; ba kiểu ghi ngày khác nhau giữa web và Excel.
- **Từng sai:** script nhầm định dạng ngày, rồi rà soát cuối ghi đè đáp án đúng. Đã thêm hàm `ngay()`; bước soát cuối phải nêu bằng chứng mới được đòi sửa.
- **Từng sai:** gõ tên trường `NOI_DUNG` thay vì `MOI[NOI_DUNG]`, 25 thư đi với nội dung trống mà web vẫn báo đã lưu. Nay trường lạ bị chặn trước khi gửi.

---

## Nhóm d6. Chăm sóc khách, tài chính

### d6.ap-dung-ma-giam-gia: áp mã giảm giá

- **Giải (WEB):** với mỗi yêu cầu kiểm lần lượt: mã tồn tại → đã tới ngày hiệu lực → hết hạn → hết lượt → nhóm loại trừ → giá trị tối thiểu → cộng dồn → tính tiền giảm, làm tròn xuống, không quá trần → áp lên đơn.
- **Bẫy:** xét theo **ngày đặt đơn**, không phải hôm nay; giá trị tối thiểu không gồm hàng loại trừ và phí ship; lượt dùng không tính đơn hủy.
- **Từng sai:** báo cáo ghi DONE và đóng yêu cầu, nhưng chưa áp mã lên đơn. Nay harness đối chiếu với các thao tác đã gửi.

### d6.cong-tac-phi: duyệt công tác phí

- **Giải (WEB):** kiểm hạn nộp → chức danh lấy từ **hồ sơ nhân sự** tại thời điểm đi → phụ cấp theo vùng × số ngày, tính cả ngày đi và về → tiền phòng theo trần từng đêm → đi lại chỉ tính khoản có hóa đơn → duyệt với số đã điều chỉnh hoặc từ chối.
- **Bẫy:** chức danh tự khai; khoản thiếu hóa đơn chỉ bị cắt, không làm từ chối cả đề nghị; có bài tính hạn theo ngày làm việc.
- **Từng sai:** nộp vào thứ bảy ngay sau ngày cuối của hạn, đếm ngày làm việc vẫn ra 10 nên duyệt nhầm. Nay so ngày nộp với ngày cuối của hạn.

### d6.duyet-nghi-phep: duyệt nghỉ phép trên trình duyệt

- **Giải (CHROMIUM):** `visit` đơn của phòng → xem hồ sơ và quỹ phép → số ngày được hưởng, cộng thâm niên nếu quy chế có → xét theo thứ tự ưu tiên → `set` trạng thái và mã ngay trên bảng → Lưu một lần.
- **Bẫy:** ngày thâm niên không hiện trên phần mềm; báo trước đủ đúng số ngày vẫn đạt; ngày lễ; giấy tờ đính kèm là ảnh.

### d6.han-muc-cong-no: xét hạn mức công nợ

- **Giải (CHROMIUM):** lọc đơn "Chờ duyệt công nợ" → với từng khách lọc hóa đơn và khoản thu theo mã khách → dư nợ = hóa đơn − khoản đã thu → kiểm nợ quá hạn, rồi hạn mức **cộng dồn đơn vừa duyệt** theo giờ đặt → `open` đơn, bấm Duyệt hoặc Từ chối kèm mã.
- **Bẫy:** khách tên gần giống; đơn "Mới" không xét; quá hạn đúng số ngày cho phép vẫn đạt; bằng hạn mức vẫn duyệt.
- **Từng sai:** hết giờ trước khi bấm; bấm nhầm nút "Lọc" của ô khác nên đọc nhầm hóa đơn của khách khác; con trỏ chuột che giờ đặt nên xếp sai thứ tự đơn. Nay `open` bấm nút cùng hàng với ô vừa điền, con trỏ được dời đi trước khi chụp, và mở liên tiếp nhiều đơn không cần tự quay về danh sách.
- **Hết giờ vì:** lô thao tác có nút lưu bị từ chối cả lô; mục menu "Duyệt công nợ" bị hiểu nhầm là nút Duyệt (sửa ở v0.6.2); bấm từng nút và tìm tab xác nhận mất hơn 300 giây (v0.6.5 dùng `decide`).
- **Từng sai (v0.6.6):** bấm Duyệt rồi mở đơn khác khi hộp "Duyệt đơn bán chịu" còn đang hỏi, đơn đầu không được lưu. Nay harness dừng lại ở hộp đó. Bài khác nút ghi "Không duyệt" mà model gọi "Từ chối" nên lỡ cả loạt; nay máy tự thử nút đồng nghĩa.

### d6.hoan-tien: hoàn tiền cho khách

- **Giải (WEB):** từ yêu cầu tìm đơn → xét **từng sản phẩm**: đã giao chưa, đã hoàn chưa, có lỗi hoặc giao sai không, còn hạn không → tính tiền và phí ship theo quy chế → mỗi sản phẩm được hoàn một phiếu, ghi chú là mã yêu cầu.
- **Bẫy:** đếm ngày làm việc, bỏ Chủ nhật và lễ; đồ cầm tay có hạn ngắn hơn; phiếu 0 đồng không tính là đã hoàn; phí ship chỉ hoàn trong hai trường hợp; hoàn một phần là `PARTIAL`.
- **Từng sai:** đã hoàn đúng, nhưng người soát hiểu câu "14 ngày; riêng nhóm cầm tay 3 ngày, tính theo ngày làm việc" là chỉ nhóm cầm tay mới tính ngày làm việc, model nghe theo và sửa báo cáo thành từ chối. Cách tính đứng cuối câu áp dụng cho mọi hạn trong câu.

---

## Năm loại bẫy lặp lại ở nhiều dạng

| Bẫy | Harness đối phó |
|---|---|
| Văn bản đến sau ghi đè văn bản trước | Đọc hết thư, phụ lục theo thời gian rồi mới lập quy tắc |
| Dòng ✗, gạch ngang, "đã hủy" trong ảnh | Khi đọc ảnh phải chép cả dấu; đọc hai lần và báo chỗ lệch |
| Đúng bằng ngưỡng, đúng ngày hết hạn | Phân tích ban đầu phải ghi rõ mốc có tính hai đầu không |
| Nhiều lỗi cùng lúc | Xét theo đúng thứ tự ưu tiên của quy chế, lấy mã đầu tiên |
| Đối tượng gần giống hoặc ngoài phạm vi | Liệt kê riêng các đối tượng phải bỏ qua trước khi ghi |
