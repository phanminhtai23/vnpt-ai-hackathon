# Thiết kế harness Track 2 (The Builder)

Cập nhật: 30/12/2026, mô tả gói `kit/goi_claude/` v0.6.7. Cách giải từng dạng bài nằm ở [CACH_GIAI_TUNG_DANG.md](CACH_GIAI_TUNG_DANG.md).

**Tình trạng:** đã chạy đủ 100 bài ba lần. `b0005` (v0.5.0) được BTC chấm **82 điểm**. `b0007` (v0.6.0) được BTC chấm **91,2 điểm**. `b0008` (v0.6.5) được BTC chấm **91,8 điểm**, 89 bài đúng hoàn toàn. v0.6.6 sửa 11 bài sai của `b0008` (mục 9), **chưa** chạy đủ 100 bài. Vòng 2 cho đặt tên gói tùy ý, nên bản nộp đóng gói thẳng `goi_claude` từ thư mục `nop_vong_2/`, không cần chép vào `kit/goi_cua_doi/`.

## 1. Harness là gì

Mô hình (LLM) chỉ nhận chữ, ảnh và trả lời. **Harness** là chương trình bọc quanh mô hình: chuẩn bị dữ liệu, đưa công cụ, chạy công cụ, chặn thao tác nguy hiểm, kiểm kết quả và canh giờ. Mô hình đọc hiểu và quyết định, harness lo phần còn lại.

Ràng buộc của bài thi:

- Mỗi bài 600 giây. Harness tự dừng ở giây 560.
- Đáp án gồm tệp trong `/app/output/` và/hoặc dữ liệu đã lưu trên ứng dụng.
- Làm đúng một phần vẫn có điểm. Thao tác thừa trên ứng dụng có thể làm cả bài 0 điểm. (Suy ra từ 11 tệp `reward.json`, BTC chưa công bố công thức.)
- Chỉ dùng ba mô hình của BTC. Không viết sẵn đáp án trong harness.

Từ đó có năm nguyên tắc:

1. Không nhận dạng theo mã bài. Mọi lựa chọn dựa vào nội dung đề, để dạng lạ vẫn chạy được.
2. Mô hình đọc và quyết định. Script tính toán, đếm, so sánh.
3. Đọc sẵn mọi thứ trước lượt đầu tiên, vì số lượt mới là thứ tốn giờ nhất.
4. Thao tác ghi chỉ làm một lần, sau khi đã chốt bảng quyết định.
5. Ghi kết quả sớm rồi mới hoàn thiện.

## 2. Toàn bộ luồng chạy

```
                          ĐỀ BÀI (instruction.md)
                                   │
 1. PHÂN TÍCH ĐỀ (không gọi mô hình)
    môi trường? tệp phải nộp? mẫu JSON? gợi ý nghiệp vụ? bài khó?
                                   │
        ┌──────────────┬───────────┴───────────┬──────────────────┐
      TỆP             WEB                   CHROMIUM          PHẦN MỀM CỬA SỔ
 2. ĐỌC SẴN      ĐỌC SẴN               CHỤP SẴN            CHỤP SẴN
    chữ, bảng    cả trang web,         trang đang mở,      màn hình đầu,
    tính, ảnh    đính kèm, form ghi    quy chế PDF         quy chế trong tệp
        └──────┬───────┘                       └─────────┬────────┘
 3. LẬP PHÂN TÍCH (bài khó)                              │
    quy tắc → đối tượng → quyết định → thao tác          │
               └───────────────────┬─────────────────────┘
 4. VÒNG LẶP (tối đa 72 lượt hoặc 560 giây)
    mô hình chọn công cụ → harness kiểm → chạy → trả kết quả
         ↑                                        │
         └──── báo lỗi, nhắc giờ, nhắc việc sót ──┘
                                   │
 5. XIN KẾT THÚC → kiểm định dạng → kiểm việc còn sót
    → người soát độc lập tính lại (mục 6) → XONG
```

### Bước 1. Phân tích đề

[task.py] đọc đề bằng biểu thức chính quy, không tốn lượt gọi mô hình nào:

| Cần biết | Cách nhận ra |
|---|---|
| Chromium | Đề có địa chỉ cổng điều khiển màn hình (`gui.local`) |
| Phần mềm cửa sổ | Đề nhắc màn hình ảo, `DISPLAY` |
| Web | Có địa chỉ `http://….local` và không phải hai loại trên |
| Tệp | Còn lại |
| Phải nộp gì | Mọi đường dẫn `/app/output/…` trong đề |
| Định dạng | Khối JSON mẫu trong đề: khóa, kiểu, giá trị cho phép, tiền tố mã |
| Bài khó | Có quy chế, ngoại lệ, đề dài, hoặc phải thao tác màn hình |
| Gợi ý nghiệp vụ | 10 nhóm theo từ khóa, một đề nhận được nhiều gợi ý (mục 5) |

### Bước 2. Đọc sẵn dữ liệu

Mỗi lượt gọi mô hình mất từ vài giây tới hơn chục giây. Để mô hình tự mở từng tệp thì hết giờ, nên harness đọc trước:

- **Tệp:** đọc chữ của PDF, Word, Excel, văn bản, nhật ký; tính mã băm để tìm tệp trùng từng byte. Excel được in cả cấu trúc và mọi câu ghi chú khác nhau.
- **Ảnh và PDF scan:** đổi PDF thành ảnh, gom nhiều ảnh vào một lần hỏi và hỏi song song. Bộ từ 24 ảnh trở xuống được đọc hai lần. Hai lần lệch nhau thì ghi rõ chỗ lệch để phóng to xem lại.
- **Web:** đi hết các trang trong 26 giây: danh sách, mọi trang phân trang, chi tiết, đính kèm. Danh sách hơn 120 dòng thì chỉ mở hồ sơ liên quan tới đề. Harness cũng ghi lại địa chỉ và tên trường của mọi form ghi. Trang chỉ có JavaScript thì dò địa chỉ API trong mã nguồn giao diện.
- **Màn hình:** với Chromium, chụp trọn trang đang mở và tệp PDF có liên kết trên trang.

Phần giống nhau giữa các hồ sơ web được lược đi để mô hình thấy ngay chỗ khác biệt. Toàn văn vẫn nằm trong `/tmp/doc/chu/` và `/tmp/web/`.

### Bước 3. Lập phân tích

Chỉ cho bài khó trên tệp và web. Trước khi được dùng công cụ, V Pro viết ra: quy tắc, đối tượng trong phạm vi, bảng quyết định hoặc thuật toán, thao tác cần ghi, chỗ chưa rõ. Bản này đi theo suốt bài.

### Bước 4. Vòng lặp

Mỗi lượt mô hình được gọi tối đa 6 công cụ:

| Công cụ | Việc | Dùng ở |
|---|---|---|
| `run_shell` | Chạy lệnh, Python. Bị chặn nếu tự gửi POST lên web | Tệp, web |
| `view_images` | Xem lại tối đa 8 ảnh, phóng to một vùng | Tệp, web |
| `read_images` | Chép chữ của tối đa 60 ảnh hoặc PDF scan thành văn bản | Tệp, web |
| `read_pages` | Đọc trang web mới nhất, tối đa 10 trang | Web |
| `submit_form` | Ghi lên web: tối đa 12 thao tác trực tiếp, hoặc 150 qua tệp. Dừng ở lỗi đầu tiên | Web |
| `recall` | Tra lại ghi chú và nguồn đã đọc | Tệp, web |
| `screen` | Chuột, phím, chụp màn hình, tối đa 14 thao tác | Màn hình |
| `write_report` | Ghi tệp kết quả | Màn hình |
| `finish` | Xin kết thúc | Mọi bài |

Lịch sử cũ và ảnh cũ bị rút gọn dần. Vì vậy mô hình phải ghi dữ kiện vào `note`, và ghi chú luôn được gửi lại.

Script có sẵn hàm dùng chung: `rows()`, `cards()`, `doc()` lấy dữ liệu web và tài liệu; `ngay()`, `so()`, `cong_thang()` đọc nhiều kiểu ngày, số tiền và cộng tháng. Ngoài ra có hàm riêng cho các phép tính model hay làm sai:

| Hàm | Tính gì |
|---|---|
| `du_lieu_ca_nhan()` | Quét CCCD, số điện thoại, hộ chiếu trong mọi tệp |
| `sao_luu()` | Chuỗi gói sao lưu nào được áp dụng và nội dung tệp cuối cùng |
| `nhat_ky()`, `khoang_trong()` | Gom dòng nhật ký, tìm khoảng giờ bị thiếu |
| `con_giao()` | Phần còn giao của đơn hàng theo phụ lục và sổ giao hàng |
| `chi_phi_noi_nhan()` | Chi phí từng báo giá, tính riêng cho từng kho |

Model hay bỏ qua hàm có sẵn. Vì vậy quét dữ liệu cá nhân và sao lưu được **chạy sẵn trước lượt đầu**. Với hai hàm cuối, model tự viết công thức thì harness chặn một lần và đưa cách gọi hàm.

Harness tự nhắc khi: đã qua vài lượt mà chưa có tệp kết quả, chưa ghi gì lên ứng dụng, hoặc còn dưới 85 giây.

### Bước 5. Kết thúc

Khi mô hình gọi `finish`, harness lần lượt kiểm:

1. Tệp có đủ, đúng định dạng, đúng khóa và kiểu; mã có bị chép sai chính tả không.
2. Đề yêu cầu thao tác trên ứng dụng mà chưa làm gì thì nhắc lại.
3. Còn ảnh chưa xem thì nhắc.
4. Người soát độc lập tính lại từ nguồn rồi so với kết quả (mục 6). Bản đã kiểm được sao lưu trước, soát dang dở thì trả lại bản đó.

## 3. Bốn môi trường

### Tệp

Tính bằng một script trọn bài. Không sửa tệp gốc. Excel thì sửa trên bản sao rồi so mọi ô ngoài vùng đích với bản gốc.

### Web

Luồng ghi: tính xong toàn bộ → script xuất mảng thao tác ra `/tmp/gui.json` → `submit_form` gửi một lượt → đọc lại để xác nhận.

Các lớp an toàn khi ghi:

- Chỉ gửi tới ứng dụng nêu trong đề.
- Mã gần giống một mã có thật nhưng sai chính tả: chặn lại, hỏi một lần.
- Gửi trùng, hoặc trả lời một thư hai lần: chặn.
- Trang "Xác nhận thao tác": tự bấm xác nhận.
- Máy chủ từ chối (4xx, 501): cho sửa và gửi lại, vì chưa lưu gì.
- Không rõ kết quả (quá giờ): cấm gửi lại, phải đọc trạng thái trước.

### Chromium

Mô hình chỉ nhìn ảnh nên chỉ tọa độ không chính xác. Harness cho nó làm theo **chữ trên trang**:

| Thao tác | Cách chạy bên trong |
|---|---|
| `open "Duyệt"` | Ctrl+F tìm chữ, nhận ra chỗ khớp nhờ màu tô, ưu tiên chỗ là nhãn trọn vẹn (nút, liên kết) rồi bấm |
| `set "Mã lý do" [...]` | Tìm nhãn, sang ô kế bên rồi điền hoặc chọn giá trị |
| `visit [mã, mã…]` | Mở từng hồ sơ ở tab riêng, chụp, quay lại danh sách |
| `scan` | Chụp trọn một trang dài |
| `decide {mã, nút, mã lý do}` | Làm trọn một hồ sơ: mở, điền mã lý do, bấm nút, bấm xác nhận nếu trang hỏi lại, rồi kiểm nút đã biến mất |

**Vì sao có `decide`:** ở bài duyệt đơn, model chốt đúng mọi quyết định sau khoảng 200 giây nhưng vẫn hết giờ, vì mỗi lượt chỉ bấm được một nút rồi phải nhìn ảnh. Có nơi hỏi lại bằng hộp thoại, có nơi mở trang "Xác nhận thao tác" ở tab khác, nên model hay lạc tab. Giờ model đưa cả bảng quyết định trong một lượt, phần bấm do code làm:

- Tiêu đề và nút trùng chữ ("Duyệt") thì phân biệt bằng viền: nút có viền sát chữ ở cả bốn phía.
- Bấm xong mà nút vẫn còn thì báo có thể chưa lưu và dừng, không đi tiếp sang hồ sơ sau.
- Một lệnh chỉ chạy được 100 giây. Chưa làm hết danh sách thì harness tự chạy tiếp phần còn lại, không tốn thêm lượt của model.

Mỗi hồ sơ mất khoảng 25-30 giây. Đã thử không dùng model trên 5 giao diện khác nhau, 12/12 thao tác lưu đúng.

Danh sách chỉ tải thêm khi cuộn thì harness tự cuộn và tìm lại. Trang có nhiều nút cùng tên (mỗi ô lọc một nút "Lọc") thì bấm nút nằm cùng hàng với ô vừa điền.

Ba chỗ dễ sai đã xử lý riêng:

- **Con trỏ che chữ:** trước khi chụp, nếu con trỏ đang nằm cạnh chữ thì harness dời nó lên thanh công cụ (không dùng thanh tab, vì cuộn ở đó làm nhảy sang tab khác). Trước đây con trỏ che số "07" làm model đọc 07:36 thành 06:36 và duyệt nhầm đơn. Vừa bấm chuột thì không dời, vì sẽ làm đóng ô chọn đang mở.
- **Mở nhiều hồ sơ liền nhau:** đang ở hồ sơ này mà `open` mã của hồ sơ khác thì harness tự tìm mã đó ở mọi tab đang mở rồi mở. Không tab nào có thì gửi model ảnh phóng to cột mã, vì thường là đọc nhầm một chữ số.
- **Ô nhập nhiều dòng:** nhận ra ô cao như "Nội dung" và không coi nút "Gửi" là ô nhập.

Chọn bộ lọc rồi nhấn Enter mà trang cần bấm nút "Lọc" thì harness tự bấm nút cùng hàng.

Danh sách chụp lúc đầu được lược bớt các dòng ở trạng thái đề không hỏi, để mỗi lượt gửi ít token hơn và đỡ chờ quota.

### Phần mềm cửa sổ

Không có Ctrl+F nên dùng **số thứ tự**:

| Thao tác | Cách chạy bên trong |
|---|---|
| `row n=3` | Bấm vào danh sách, dùng phím Lên/Xuống tới dòng 3 |
| `pick n=2` | Lăn chuột trên hộp xổ tới mục thứ 2 |
| `visit rows=[1,2,3]` | Mở từng dòng, tự cuộn khung hồ sơ và ghép các phần bị che thành một ảnh |

Lý do bỏ tọa độ: đo thử thì mô hình lệch tới 21 đơn vị trên thang 1000, trong khi hai dòng chỉ cách nhau 25. Vẽ thêm thước lên ảnh còn làm lệch hơn.

Câu lệnh yêu cầu mô hình không chọn dòng rồi duyệt luôn trong cùng một lượt: phải nhìn ảnh thấy đúng số phiếu, đúng mã rồi mới bấm nút. Harness chặn hai trường hợp: `row` hoặc `pick` rồi bấm nút trong cùng lượt, và bấm bằng tọa độ vào vùng danh sách rồi thao tác tiếp ngay (dễ trúng dòng bên cạnh).

## 4. Ba mô hình

| Việc | Mô hình |
|---|---|
| Lập phân tích và các lượt đầu của bài khó | V Pro, chờ hạn mức tối đa 25 giây |
| Các lượt sau | V Pro trước, hết hạn mức thì V Swift, rồi V Flash |
| Đọc ảnh sẵn | V Flash và V Swift chia nhau |
| Thao tác màn hình | V Pro. Khi V Pro phải chờ hạn mức quá 8 giây, V Swift làm thay lượt **chỉ đọc**. Lô thao tác của V Swift có nút lưu thì harness chạy phần trước nút đó rồi dừng, nút lưu để V Pro bấm. Đã soát xong bảng quyết định thì không cho V Swift làm thay nữa. Chỉ dùng ở vòng public |

- **Hạn mức public** (chung cả đội): 200.000 token/phút, 20 yêu cầu/phút. Vì vậy chỉ chạy một job mỗi lúc.
- **V Pro còn có hạn mức theo ngày:** 29/12 bị chặn (lỗi 429) sau khoảng 39 triệu token V Pro trong ngày, V Swift và V Flash vẫn chạy.
- **Máy chấm vòng private:** 2 vCPU, 4 GB RAM. Thử hai bài màn hình cùng lúc với container bị ép vào 2 CPU: chậm hơn khoảng 10%, hai bài dùng khoảng 1,1 GB RAM.
- **Hạn mức vòng private:** mỗi bài riêng 300.000 token/phút, 30 yêu cầu/phút, tối đa 5 yêu cầu cùng lúc.
- **Gateway treo:** đa số câu trả lời ngắn về trong 2–4 giây, thỉnh thoảng treo 20–55 giây. Khi tắt suy luận, quá 8 giây (màn hình) hoặc 12 giây (bài khác) thì gửi thêm một yêu cầu y hệt, cái nào về trước thì dùng.
- **Suy luận:** chỉ bật khi cần, như đọc quy chế, có dữ liệu mới, trước lần ghi đầu tiên và khi gỡ lỗi.

## 5. Mười nhóm gợi ý nghiệp vụ

Gợi ý được thêm vào câu lệnh khi đề có từ khóa tương ứng.

| Nhóm | Nội dung chính |
|---|---|
| Bảng tính | Chuẩn hóa mã, ngày, tiền; chỉ ghi vùng đích; so lại với bản gốc |
| Ghi chú tự do | In mọi câu khác nhau, đọc nghĩa từng câu. Không lọc bằng từ khóa vì có câu phủ định như "không hủy" |
| Sổ sách | Xác định ngày ghi nhận trước khi lọc kỳ, ghép khoản đảo về khoản gốc |
| Xét duyệt | Kiểm lần lượt đúng thứ tự quy chế, lấy mã đầu tiên không đạt; cộng dồn hạn mức đúng thứ tự |
| Kho | Lấy tồn đúng thời điểm, đúng kho; phân biệt số in và số viết tay |
| Thư | Đọc theo thời gian, kiểm người gửi và thẩm quyền, thư sau có thể thu hồi thư trước |
| So sánh, tối ưu | Loại phương án không hợp lệ trước, tính đủ mọi khoản rồi mới chọn |
| Hệ thống | Đọc cả tệp nén, tệp xoay vòng; đổi múi giờ trước khi lọc; kiểm checksum |
| Kho tài liệu | Mỗi tệp một dòng, phân loại theo nội dung, băm để tìm bản trùng |
| Ảnh chứng từ | Phóng to chỗ nghi ngờ, đối chiếu số lượng × đơn giá, trường bị che thì không đoán |

Hạn chế đã biết: từ khóa "thư" khớp cả "thư mục", nên vài bài tệp nhận thêm gợi ý không cần thiết. Chưa sửa.

## 6. Sửa lỗi và độ ổn định

| Loại lỗi | Đã xử lý thế nào |
|---|---|
| Sai định dạng tệp | Báo ngay sau khi ghi, chỉ đúng chỗ sai, bắt sửa |
| Trả lời sai cấu trúc | Người soát, phân loại thư và công cụ đều có khuôn cố định; sai khuôn thì gửi trả kèm lý do để model sửa |
| Script lỗi | Trả thông báo lỗi để sửa đúng đoạn, không viết lại cả script |
| Gọi công cụ sai kiểu | Tự sửa các dạng hay gặp, còn lại báo rõ trường nào sai |
| Lặp cùng một lệnh | Chặn, yêu cầu đổi cách |
| Mã sai chính tả | So với các mã đã đọc trong tài liệu, báo mã gần giống |
| Gateway từ chối hoặc treo | Rút gọn yêu cầu, gửi lại, đổi mô hình |
| Một lượt màn hình kéo dài | Dừng ở giây 62, trả về ảnh đã chụp và báo thao tác nào chưa chạy |

### Kiểm chéo để kết quả ổn định hơn

Các chốt về thư và đơn chạy cho **cả lô trước khi gửi thao tác đầu tiên**, vì đơn đã tạo thì khó rút lại.

Đáp án sai mà không báo lỗi là loại khó nhất. v0.6.0 thêm các chốt sau. Mỗi chốt chỉ giữ lại **một lần** kèm lý do; model xem lại rồi gửi lần nữa thì harness cho qua, vì chốt cũng có thể báo nhầm.

| Chốt | Bắt lỗi gì |
|---|---|
| Người soát độc lập | Một lượt model khác bắt đầu lại từ nguồn và tự tính (bài màn hình thì phải dựa vào ghi chú đã đọc). Phải nêu bằng chứng và giá trị đúng; chỉ nghi ngờ thì không tính là sai |
| Phân loại thư | Ba model bỏ phiếu xem thư nào đề không cho trả lời. Đủ hai phiếu thì giữ thư trả lời lại. Model gửi lại thì bỏ phiếu lần hai riêng cho thư đó, vẫn bị bác thì **không gửi**. Trong các lượt đã lưu, cả 14 lần giữ đều đúng. Đo bằng model thật trên 23 thư: bác đúng 2 thư hỏi giá, không chặn nhầm 21 thư cần trả lời |
| Một khách một thư | Đề bảo trả lời thư mới nhất mà model trả lời cả thư cũ |
| Thư bị bỏ sót | Đề bảo xử lý các thư trong ngày mà có khách chưa được trả lời. Harness nêu tên và nội dung từng thư để model xem lại |
| Tổng đơn bằng tổng thư | Số lượng × đơn giá các dòng khác số "Tổng cộng" ghi trong thư |
| Dòng nhãn trong thư | Thiếu nhãn đề bắt buộc hoặc sai dấu tiếng Việt |
| Giá trị sau nhãn | Không đúng mẫu `<...>` của đề, ví dụ đề chỉ xin mã NCC mà ghi thêm mã lý do |
| Giá một kiện | Giá đưa vào `chi_phi_noi_nhan()` không có trên báo giá nào, chỉ có giá đã bị nhân số chiếc |
| Số chứng từ viết tay | Các lần đọc khác nhau thì so với số của phiếu liền kề |
| Gõ tay số liệu | Script chép lại dữ liệu của tệp thay vì đọc tệp |
| Loại hết phương án | Bài chọn một phương án mà kết quả là "Không" |
| Dấu ✓/✗ trong ảnh | Hai lần đọc khác nhau thì model thứ ba đọc, lấy theo hai phiếu |

Batch `b0007` sai 12 bài, nên từ v0.6.1 tới v0.6.5 thêm các chốt dưới đây (phần lớn nằm ở `checks.py`):

| Chốt | Bắt lỗi gì |
|---|---|
| Tên ô lạ | Gửi trường mà form không có. Web vẫn báo "đã lưu" nhưng nội dung trống |
| Model còn nghi ngờ | Ghi chú của chính lần gửi có chỗ "cần kiểm tra", "?" thì giữ lại, vì đã lưu là không rút được |
| Nhập quá phần còn giao | Số nhập kho lớn hơn số còn phải giao trên đơn mua |
| Ghi xong mà chưa làm | Tệp kết quả ghi DONE nhưng chưa có thao tác nào gửi cho hồ sơ đó |
| Bỏ sót ngoại lệ | Lời kết có câu "trừ SP…" mà mã đó không có trong tệp kết quả |
| Cột khóa trống | Bảng Excel tách dòng mà cột mã bị trống ở các dòng lặp |
| Lịch chạy | Dịch biểu thức cron ra lời, để model so với giờ ghi trên phiếu |
| Sai loại mã | Mẫu trong đề ghi `YC-...` mà danh sách lại có mã loại khác |
| Tệp không tồn tại | Quy chế ghi "nếu có app.json" mà máy không có tệp đó: báo trước là vế này không áp dụng |
| Chữ viết tay đọc khác nhau | Cả ba model chọn cách đọc có nghĩa (ví dụ "Thu tiền", không phải "Thu Biên") |
| Đụng hồ sơ cũ | Đổi trạng thái hồ sơ đã duyệt hoặc từ chối từ trước khi bắt đầu |
| Chưa nhìn chứng từ | Đề bảo xem ảnh chứng từ, con dấu mà quyết định khi chưa mở hồ sơ |
| Sửa nhầm dòng | Phiếu đổi 8080 thành 8090, model đổi luôn dòng `listen 8443`: cùng giá trị mới mà giá trị cũ khác nhau |
| Hoàn tác nhầm | Tệp đã sửa ở lần kết thúc trước, giờ lại giống hệt bản gốc |
| Lệnh quá giờ | Một lệnh trong máy của bài bị treo thì trả về lỗi thường, không làm chết cả lượt chạy |

Từ 11 bài sai của batch `b0008`, v0.6.6 thêm:

| Chốt | Bắt lỗi gì |
|---|---|
| Số lệch chữ số 0 | Script gõ `620000` trong khi quy chế ghi `6.200.000`. Chỉ xét số có từ hai chữ số khác 0 trở lên |
| Script không đọc được | Script vẫn ghi kết quả dù in ra `ngay=None` ở nhiều dòng. Harness nêu tên các mục đó để model mở văn bản gốc |
| Gửi nhầm địa chỉ form | Model gửi vào trang chứa form thay vì địa chỉ form gửi tới (lỗi 404). Harness tự đổi địa chỉ và thêm trường ẩn |
| Chọn dòng rồi bấm ngay (cửa sổ) | Chốt cũ chỉ nhớ vị trí danh sách sau lần chọn dòng thành công. Nay nhớ ngay từ lần đầu model nêu vị trí |
| Ô nhập trùng tên cột | Nhãn "Tiêu đề" vừa ở bảng thư, vừa ở form soạn thư: harness lấy ô đang hiện trên màn hình, không cuộn lên bảng |
| Hộp chọn trên dòng danh sách | Model chỉ lệch tọa độ mà dòng đó chỉ có một hộp chọn thì harness tự bấm đúng hộp |
| Trang hỏi lại sau khi gửi | Harness bấm luôn "Xác nhận", đỡ một lượt. Nếu người soát vừa phản đối thì để model tự đọc lại rồi bấm |
| Chữ viết tay | Đề nói "viết tay" thì luôn đọc kỹ, không chờ model tự đánh dấu. So từng từ giữa các lần đọc, từ bị một lần đọc bỏ sót vẫn được giữ |
| Số phiếu liền nhau | Các lần đọc ra 0565 và 0568, phiếu bên cạnh là 0569: lấy 0568 |
| Nhật ký | Bảng mọi dòng mức lỗi (giờ Việt Nam) và các giờ có nhật ký được trích sẵn. Khung "03:00, 04:00, 05:00" tính trọn từng giờ, giờ bảo trì được miễn trừ không tính là thiếu |
| Phần trăm giảm giá | Model truyền số dưới 1 (`0.04`) thì hàm bắt ghi rõ là 4% hay 0,04%, không tự đoán |
| Gõ sai địa chỉ thư | Model gõ `ketoon@...` trong khi hộp thư ghi `ketoan@...`. Harness dừng và hỏi lại một lần. Thử trên 767 lượt đã lưu: nhắc 2 lần, 1 đúng, 1 thừa |
| Khung ô nhập giả | Form nằm sát mép dưới màn hình: đường kẻ của thanh công cụ và thanh tác vụ không còn bị nhận nhầm là khung ô nhập |
| Tab danh sách đã đóng | Harness nhớ mỗi loại mã được mở từ mục menu nào, tự mở lại mục đó rồi làm tiếp |
| Bấm tên tệp mà ra hồ sơ | Danh sách chỉ ghi tên tệp, liên kết thật nằm trong hồ sơ: harness bấm tiếp tới khi mở được tệp |
| Văn bản quy định bị cắt giữa | Phần đọc sẵn có hạn mức chữ, tệp dài bị cắt khúc giữa. Thư mời thầu mất đúng dòng "GPKD" nên báo cáo thiếu loại này ở hai lượt chạy. Nay quy chế, chính sách, thư mời, công văn, phụ lục, đính chính được đưa **nguyên văn** trước (mỗi tệp tới 6.000 ký tự, tổng 9.000), tệp khác mới chia phần còn lại |
| Bảng tra bị cắt giữa | Bảng thẩm quyền chỉ 672 ký tự nhưng nằm chung với 26 phiếu cùng loại nên bị cắt mất tên một người duyệt. Nay tệp đơn lẻ được giữ nguyên văn, chỉ cắt loạt tệp đánh số giống nhau. Chỗ bị cắt ghi rõ tên các dòng đã ẩn |
| Người soát nói "không có" | Người soát đọc bản bị cắt rồi khẳng định một người không có trong bảng. Harness tìm tên đó trong toàn văn đúng tệp được nêu, thấy thì gửi kèm dòng tìm được để model không sửa đúng thành sai |
| Nhiều bảng cùng cột trên một trang | Trang tồn kho chia theo từng kho, `rows()` bỏ mất tên kho nên model mất khoảng 10 lượt dò. Nay mỗi dòng có thêm khóa `muc` là tiêu đề ngay trên bảng |
| Thư bị tách thành nhiều ô | Model đưa từng dòng của lá thư thành từng ô riêng, thư gửi đi chỉ còn dòng chào. Harness gộp các dòng từ lời chào trở xuống thành một nội dung. Đã gửi thử trên màn hình thật và chạy lại với model ở job `v9c`: đúng |
| Ghép hai mã không có dòng | Kho Hòa Khánh không có mặt hàng CF-TT20 nhưng model tự coi là tồn 0 rồi lập phiếu. Harness đối chiếu với bảng trên ứng dụng: bảng gần đủ mọi cặp kho và hàng mà thiếu đúng cặp này thì chặn một lần. Chạy lại trên 272 lô thao tác thật của 37 bài: bắt đúng hai ca đã biết, không nhắc nhầm |
| Ảnh chưa đọc mà tưởng đã đọc | Model đọc ảnh chép lại đúng nhãn "tl_05.pdf trang 3/4" thay cho nội dung, 12 trang trong một bài. Harness nhận ra và cho model khác đọc lại. Hiếm: 1 lần trong khoảng 5.000 trang đã lưu |
| Một mã tách hai dòng | Cùng mặt hàng gửi hai lần vào một đơn (13 và 12, cộng hai kho). Ứng dụng nhận dòng đầu, từ chối dòng sau, không sửa được. Harness chặn trước khi gửi và bảo cộng lại |
| Người soát chê "chưa có đơn" | Lô chưa gửi thì đương nhiên chưa có đơn trên ứng dụng. Ý kiến kiểu này bị bỏ |
| Chặn lô lúc sắp hết giờ | Ba lần harness chặn lô khi còn dưới 30 giây đều mất điểm. Nay còn dưới 75 giây thì nhắc "có thể bỏ sót" không chặn nữa, chỉ ghi kèm sau khi gửi. Lỗi chắc chắn (sai tên trường, sai số) vẫn chặn |
| Thứ tự kiểm trước khi gửi | Máy kiểm trước vì không tốn giờ, người soát xét sau trên lô đã sạch. Người soát chỉ chạy khi còn hơn 200 giây, thời gian co theo giờ còn lại. Người soát không ra kết luận mà còn dưới 330 giây thì gửi luôn, không giữ lô khi không nêu được lỗi |
| Yêu cầu nằm trong thân thư | Đề nói đơn có thể nằm trong thân thư, mà lô chỉ trả lời thư chứ không lập bản ghi: nhắc một lần đọc lại các thư không có tệp đính kèm |
| Các bộ kiểm phải nói cùng một giọng | Bộ phân loại thư chặn một thư chỉ hỏi giá, rồi bộ kiểm "còn thư chưa trả lời" lại nêu đúng thư đó, làm model gửi thừa. Nay thư đã bị loại thì không bộ kiểm nào nhắc tới nữa, và kết luận được giữ lại tới khi model đã thật sự đọc nó |
| Thư có xuống dòng thật trong JSON | Trước đây bị từ chối cả lô, nay nhận bình thường |
| Mở nhầm địa chỉ chỉ nhận POST | Trước đây báo lỗi 404 khó hiểu, model mất 5 tới 10 lượt đi tìm form. Nay trả luôn toàn bộ form của địa chỉ đó |
| Báo cáo bị để tới phút cuối | Đã gửi thao tác, còn dưới 110 giây mà chưa có báo cáo `.json` thì lượt đó chỉ được ghi báo cáo, còn giờ thì sửa sau. Phát lại 274 lượt cũ: chỉ kích hoạt ở 2 lượt, cả hai đều là lượt mất điểm |
| Phần tính sẵn nằm im | Phần còn giao được tính sẵn từ v0.6.x nhưng **chưa từng chạy lần nào** (0/26 lượt): đề chỉ nêu thư mục `/app/files`, còn mã tìm tên tệp `.xlsx` trong đề. Nay tìm trong các tệp có thật trên máy, và nhận cả dấu ☑ ☒ |
| Trả lời nhầm thư cũ | Đề bảo trả lời thư mới nhất mà model trả lời thư cũ của cùng người: nêu mã thư mới và chặn một lần. Phát lại 25 lượt: 5 lần nhắc, đều là thư cũ thật |
| Danh sách thư dạng bảng | Ứng dụng kiểu API trả thư thành bảng `id, from, to, …`. Trước đây harness không nhận ra nên mọi bộ kiểm về thư đều đứng ngoài |
| Đăng nhập bằng curl | `curl -b /app/.session` không gửi cookie nào (curl hiểu tệp đó theo định dạng khác), hỏng 23/27 lần trong các lượt đã lưu. Harness tự đổi thành `-H "Cookie: ..."` |
| `rows('kho')` lấy lẫn trang khác | Trước đây gộp cả trang phiếu kho vào trang tồn kho. Nay ưu tiên đúng trang được gọi tên |
| Trang có form | `get()` in luôn địa chỉ gửi, tên ô và các lựa chọn. Trước đây model đọc lại cùng một trang 5 lần để tìm tên ô |
| Báo cáo thiếu mục bắt buộc | Quy định có bảng liệt kê mã loại. Báo cáo nhắc tới phần lớn các mã mà bỏ sót một, hai mã thì harness nêu tên mã thiếu |
| Bảng gõ tay trong script | Model tự gõ lại bảng "đơn hàng → mã hàng" vào script. Harness so với hồ sơ đã tải, lệch thì chặn một lần và nêu giá trị đúng |
| Người soát kiểm thiếu | Người soát phải có kết luận cho từng hồ sơ trong các thao tác sắp gửi. Thiếu hồ sơ nào thì bị trả lại một lần |
| Tồn kho lúc chốt | Hướng dẫn ghi rõ công thức: tồn lúc chốt = tồn hiện tại − nhập sau chốt + xuất sau chốt |
| Tháng viết ngược | Script giữ tháng ở dạng (tháng, năm) nên so ra 12/2026 sau 1/2027, sai mọi mốc "từ tháng". Harness nhận ra trong mã và trong kết quả in, nhắc một lần. Hàm `thang()` trả (năm, tháng). Phát lại 905 lượt cũ: nhắc 3 lượt, cùng một bài `d2.max-theo-nhom.s0100`; hai lượt cũ vẫn đúng, một lượt sai |
| Quá hạn tính bằng cách đếm ngày | Hạn 10 ngày làm việc hết vào thứ sáu, nộp thứ bảy thì đếm vẫn ra 10 nên tưởng còn hạn. Cả model lẫn người soát đều mắc. Nay `dem_ngay_lam_viec()` tự báo khi ngày cuối là ngày nghỉ, và cả hai được dặn so với **ngày cuối của hạn** |
| Người soát phải mở tệp kết quả | Người soát tự tính đúng mà vẫn kết luận bài sai là đúng, vì không so với tệp. Nay được dặn mở chính tệp đó, in ra các ô lệch |
| Bỏ quên hộp hỏi lại | Bấm Duyệt, trang hỏi lại, model chuyển sang hồ sơ khác nên chưa lưu gì. Harness nhận ra nền trang bị tối đi thì dừng lô ngay tại đó. Thử trên 522 cặp ảnh cũ: báo 10 lần, xem mẫu 4 ảnh đều là hộp hỏi lại thật |
| Bấm nút duyệt cho hồ sơ vừa chọn mã từ chối | Trên phần mềm cửa sổ, vị trí đã dùng cho hồ sơ không có mã lý do mà nay bấm cho hồ sơ vừa chọn mã: chặn một lần, trừ khi ghi chú nói rõ bấm nút nào |
| Nút ghi chữ khác quy chế | Quy chế nói "từ chối", nút ghi "Không duyệt" thì `decide` từng dừng cả loạt. Nay không thấy đúng chữ thì tự thử nút đồng nghĩa đang hiện trên trang và báo cho model biết |
| Hồ sơ đang mở sẵn | Model gọi `decide` cho hồ sơ đang mở. Máy chỉ nhận tiêu đề cao từ 26 điểm ảnh, giao diện này cao 25, nên bấm vào tiêu đề, đóng nhầm tab danh sách rồi báo không thấy hồ sơ. Nay nhận từ 21 (chữ trong danh sách cao 16 tới 19) và không đóng tab nào |
| Đọc nhầm mã trên ảnh | Model đọc `PC-4441` thành `PC-441`, thao tác đúng hồ sơ nhưng báo cáo sai mã. Nay máy dùng ô tìm của trình duyệt làm chuẩn: mã không có trên trang hoặc chỉ nằm trong mã dài hơn thì từ chối, nêu các mã gần giống có thật (thiếu, thừa hoặc sai một chữ số ở bất kỳ chỗ nào). Một mã trong loạt sai thì kiểm luôn các mã còn lại, ba mã mất 55 giây trên máy ảo thật. Báo cáo còn ghi mã đọc nhầm thì chặn một lần |
| Đọc nhầm địa chỉ thư trên ảnh | `hoso@` thành `hosol@`, thư gửi đi không thu lại được. Trước khi điền địa chỉ, máy tìm nó trên trang; không có thì chưa điền và nêu địa chỉ đúng. Đã thử bằng máy ảo thật. Chỉ dùng được với Chromium |
| Lệnh "hỏi lại" tự hỏng | Khi người soát vừa phản đối, lượt bấm nút kế tiếp bị harness từ chối vì thừa trường `ask`. Có ở 3 lượt đã lưu, đã sửa |
| Cổng API từ chối khóa | Ngày 30/12/2026 cổng báo "Virtual key expired" khoảng một tới vài phút rồi chạy lại. Trước đây harness bỏ cuộc sau 5 lần. Nay chờ 10 giây rồi thử lại, tối đa 400 giây, trong giới hạn của bài |
| `decide` với ô chọn | Trang không có nút Duyệt mà có ô chọn và nút Lưu: `press` ghi `TT=TC`. Thử trên giao diện thật: 2 phiếu trong 54 giây |

Chạy lại các chốt này trên 150 lượt đã lưu: bắt trúng các bài sai ở trên, vài bài khác bị nhắc dư, mỗi lần tốn thêm một lượt gọi model.

**Môi trường chạy script (`container/nen.py`).** Trong `b0008` có 68 lần script của model bị lỗi, phần nhiều là vấp vặt không liên quan tới dạng bài. Mọi `python3` do `run_shell` gọi nay tự nạp tệp này:

- Quên `import` thư viện chuẩn hoặc hàm có sẵn: vẫn chạy.
- `bs4` được gửi kèm; `requests` có bản thay thế chỉ cho GET.
- Gõ sai tên hàm có sẵn (`con_gai`): dùng hàm gần nhất (`con_giao`) và in ra cho biết.
- Hàm đã viết ở script trước dùng lại được. **Dữ liệu** của script trước thì không tự lấy, chỉ nhắc `from truoc import ...`, để khỏi dùng nhầm số cũ.
- Script lỗi thì in giá trị các biến ở đúng dòng lỗi, đỡ một lượt dò.
- Gọi `submit_form` trong script: ghi các thao tác ra tệp và báo rõ là chưa gửi.

Người soát cũng có thể sai, nên có hai giới hạn:

- Thao tác đã gửi rồi mà người soát vừa đòi rút lại, vừa tự nhận câu quy chế có thể hiểu theo cách khác, thì bỏ qua ý kiến đó. Trước đây ý kiến như vậy làm model sửa một báo cáo đúng thành sai.
- Người soát chỉ điền thêm kết luận cho hồ sơ mà ghi chú chưa chốt thì không chặn thao tác, chỉ báo kèm.

## 7. Gặp dạng chưa từng thấy

| Tình huống | Harness làm gì |
|---|---|
| Đề không khớp gợi ý nào | Dùng gợi ý tra cứu mặc định và quy trình 6 bước bên dưới |
| Ứng dụng web lạ | Dò trang, form, API từ chính ứng dụng |
| Giao diện lạ | Vẫn còn bấm theo tọa độ khi cách theo chữ hoặc số thứ tự không chạy |
| Mẫu JSON khó hiểu | Bỏ kiểm phần đó, vẫn kiểm JSON hợp lệ |
| Bộ kiểm hiểu sai mẫu | Sau 3 vòng sửa thì tin mô hình, trừ lỗi nặng như thiếu tệp |

Quy trình 6 bước: đọc hết đề và quy chế → ghi bảng quy tắc → liệt kê đủ đối tượng → lập bảng quyết định → ghi → đọc lại.

Các cơ chế này giảm rủi ro, không bảo đảm đúng.

## 8. Các tệp mã nguồn

| Tệp | Nhiệm vụ |
|---|---|
| `agent.py` | Câu lệnh, vòng lặp, canh giờ, nhắc việc |
| `audit.py` | Người soát độc lập |
| `checks.py` | Các chốt đối chiếu bằng code, không gọi mô hình |
| `task.py` | Phân tích đề, gợi ý, chọn mô hình và mức suy luận |
| `workspace.py` | Đọc sẵn, công cụ, chặn ghi trùng, kiểm đầu ra |
| `desktop.py` | Thao tác Chromium và phần mềm cửa sổ |
| `vision.py` | Đọc ảnh hàng loạt, đọc hai lần |
| `gateway.py` | Gọi mô hình, hạn mức, gửi lại |
| `template.py` | Suy cấu trúc từ mẫu JSON trong đề |
| `memory.py`, `evidence.py` | Ghi chú, tra nguồn, phát hiện mã sai chính tả |
| `web_guard.py` | Chặn script tự gửi POST |
| `container/` | Script chạy trong máy của bài: đọc tài liệu, đọc web, các hàm tính sẵn |

## 9. Kết quả tới nay

| Lượt chạy | BTC chấm | Đội tự chấm |
|---|---|---|
| v0.4.0, 50 bài | không nộp | 22 bài đúng hoàn toàn |
| v0.5.0, `b0005`, 100 bài | **82** | 79,5; 74 bài đúng hoàn toàn |
| v0.6.0, `b0007`, 100 bài | **91,2** | **91,0**; 88 bài đúng hoàn toàn |
| v0.6.1 đến v0.6.5, chạy lại 12 bài sai của `b0007` | không nộp | cả 12 bài đã đúng ở lần chạy gần nhất |
| v0.6.5, chạy 10 bài (job `v7e`) | không nộp | 10/10 bài đúng hoàn toàn |
| v0.6.5, `b0008`, 100 bài | **91,8** | **91,8**; 89 bài đúng hoàn toàn |
| v0.6.6, chạy lại 11 bài sai của `b0008` (job `v8a`, `v8b`, `v8c`) | không nộp | cả 11 bài đã đúng ở lần chạy gần nhất |
| v0.6.6, mọi lượt chạy nhỏ (job `v8a` tới `v9c`, trừ `v8f` và một bài hỏng do cổng API) | không nộp | 129 lượt, 90 đúng. Gồm 53 bài khác nhau, đủ 37 dạng. Cả 53 bài đúng ở lần chạy gần nhất, nhưng nhiều bài đã được sửa rồi chạy lại |
| Riêng các lượt cuối (job `v8v` tới `v9c`) | không nộp | 60 lượt, 49 đúng (82%), phần lớn là bài khó hoặc bài vừa sai |

Đội tự chấm bằng đáp án tự suy ra nên lệch vài điểm so với BTC. 12 bài trên được sửa qua nhiều lượt chạy, có bài phải chạy lại năm lần, nên không thể cộng thẳng thành 100 điểm. Kết quả từng dạng: [CACH_GIAI_TUNG_DANG.md](CACH_GIAI_TUNG_DANG.md).

Điểm yếu hiện tại:

1. Cùng một bài có lần đúng lần sai. Bài sửa đúng khi chạy lại vẫn có thể sai ở lần sau, và ngược lại.
2. Bài trên màn hình dễ hết giờ vì mỗi thao tác mất vài giây.
3. Ảnh scan và chữ viết tay phụ thuộc vào việc đọc đúng từng số, từng dấu.

**Quy định khi nộp:** mỗi gói chỉ gồm một batch. Không được ghép kết quả chạy lại vào batch cũ, không sửa thư mục job sau khi chạy. Muốn nộp bản tốt hơn thì chạy batch mới đủ 100 bài, bảng xếp hạng giữ điểm cao nhất.

Theo README, mỗi key có 150 triệu token cho cả ba model. Đội cộng từ nhật ký ra khoảng 190 triệu token đã dùng mà key vẫn chạy, nên cần hỏi BTC còn bao nhiêu trước khi chạy thêm batch 100 bài.

v0.6.7 (30/12, bản nộp vòng 2) chỉ thay mã ví dụ trong câu lệnh, không đổi cách làm. Từ v0.5.0 tới v0.6.6, một ví dụ cú pháp trong câu lệnh Chromium dùng mã và lý do thật của bài public `d6.duyet-nghi-phep.s0100`, trùng đáp án bài này, nên điểm của `b0005`, `b0007`, `b0008` có một bài bị ảnh hưởng. Mọi mã lấy từ bài public tìm được đã thay bằng mã bịa. Chạy lại 6 bài màn hình sau khi thay (job `w1a`): 6/6 đúng, gồm cả bài trên.

**Quy tắc:** ví dụ trong câu lệnh, chú thích và hàm phải dùng mã bịa, không chép từ bài public.

v0.6.6 và v0.6.7 **chưa** chạy trọn 100 bài, nên các con số trên không dùng để đoán điểm private. Bài B2B s0101 hỏng ở 8 trong 9 lượt đầu, rồi đúng 4 lượt liên tiếp sau khi sửa xong.

Việc còn lại: tải hai file trong `nop_vong_2/` lên Google Drive và nộp. Vòng 2 chỉ nhận bài ngày 31/12/2026.

Chấm một lượt chạy (đứng ở thư mục gốc `VNPT-AI-Hackathon`):

```
python local_eval/grade.py vnptai-track2-kit-public-100/kit/jobs/<tên job>
```

Không đưa `local_eval/` và khóa API vào harness, image hay `code.zip`.

[task.py]: ../vnptai-track2-kit-public-100/kit/goi_claude/task.py
