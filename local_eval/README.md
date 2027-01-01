# Bộ chấm thử trên máy (KHÔNG đưa vào harness, image, code.zip)
- `python grade.py <thư mục job> [-v]` chấm, `python grade.py --selftest` tự kiểm.
- Đáp án tự suy ra, không phải của BTC: `gold.json` (build_gold.py), `gold_xlsx.json`, `gold_d2.json`, `gold_50.json` (build_gold_50.py). Đủ cho 50 bài trong `50bai.txt`.
- Điểm ước lượng = g*(p+f)/2, khớp 11 reward.json chính thức đã có.
- `manual_app`: chỉ chấm answer.json, phải xem tay phần thao tác trên ứng dụng.

- Đủ 100 bài: `gold_rest_A..D.json` (build_gold_rest_*.py) thêm 47 bài còn lại, tự nạp khi chấm. `50bai_sau.txt` là 50 bài chạy lượt hai.
- Cần xem tay nếu bị chấm sai: d5.don-hang-b2b.s0101 (KH-203 có tính là đặt hàng không), d6.cong-tac-phi.s0102 (DN-6819), tên và lý do ở d4.hoa-don-viet-tay.*.
- Chưa bắt được: ghi sai số biên bản ở phiếu điều chỉnh tồn kho; gán nhầm dòng hàng giữa các khách ở d5.don-hang-b2b.
- `v040/`, `v041/`, `v050/`, `v060/` là bản lưu mã nguồn harness. `v050` là bản đã chạy batch `b0005` (BTC chấm 82, bộ chấm này ước lượng 79,5).
- `sai26.txt` là 26 bài sai của `b0005`; `sai24.txt`, `sai9.txt`, `sai11.txt` là các lượt chạy lại (job `v6b`, `v6c`, `v6d`).
- `v060_b0007/` là bản đã chạy batch `b0007` (bộ chấm này ước lượng 91,0; 88/100 bài đúng trọn). `v061/` tới `v065/` là các bản sửa sau đó, `v065` là bản đã chạy batch `b0008` (bộ chấm này ước lượng 91,8; 89/100 bài đúng trọn), `v066` là bản đang cài trong `kit/goi_claude/`. `v066_nhap/` là bản nháp cũ của v0.6.6, không dùng.
- `sai_b8.txt` là 11 bài sai của `b0008` (job `v8a`); `sai_v8a.txt` tới `sai_v8o.txt` là danh sách của các job `v8b` tới `v8p` (tên tệp lùi một chữ so với job); `lap_b2b.txt` là bài B2B s0101 chạy lặp ở `v8q`, `v8r`, `v8t`, `v8u`; `sai_v8r.txt` là của `v8s`, `sai_v8u.txt` của `v8v`, `sai_v8v.txt` của `v8w` (mỗi dạng chưa kiểm một bài). `sai_v8x.txt` và `sai_v8y.txt` dùng cho job cùng chữ: bốn bài sai ở `v8v`, `v8w` cùng bốn bài cùng dạng, rồi hai bài hạn mức công nợ chạy từng bài một. `sai_v8z.txt` là sáu bài trình duyệt chạy lại sau khi sửa cách mở hồ sơ; ở `v8z` bài hạn mức công nợ s0113 hỏng vì cổng API báo khóa hết hạn, không tính. `sai_v9a.txt`, `sai_v9b.txt`, `sai_v9c.txt`, `sai_w1a.txt` dùng cho job cùng tên; `w1a` là v0.6.7. Job `mh105` tới `mh113` chỉ thử thao tác màn hình, không gọi model, không chấm. Job `cu1` tới `cu3` là bản cũ v0.6.5 chạy lặp B2B s0101 để so sánh, có kèm bài đối chứng. Job `v8f` có 5/6 bài hỏng lúc khởi động do cài thiếu tệp, không tính.
- `sai_b7.txt` là 12 bài sai của `b0007` cộng 4 bài đối chứng (job `v7a`). `sai_v7a.txt`, `sai_v7b.txt`, `sai_v7c.txt`, `sai_v7d.txt` là danh sách của các job `v7b`, `v7c`, `v7d`, `v7e`.
