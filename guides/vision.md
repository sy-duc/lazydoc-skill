# Hướng dẫn đọc ảnh cho tài liệu Markdown

Có hai loại việc, phân biệt theo tên file cần ghi (`write_to`):

| File cần ghi | Việc | Kết quả được ghép vào `.md` |
|---|---|---|
| `page_NNN.md` | **Chép chữ** một trang (PDF scan, PDF lỗi font, file ảnh) | Thay cho trang đó, ngay trên ảnh gốc |
| `image_<tên>.md` | **Mô tả** một ảnh nhúng trong tài liệu | Ngay dưới ảnh, dạng `> **Mô tả ảnh:** ...` |

Với mỗi việc: dùng tool **Read** mở ảnh `image`, rồi dùng tool **Write** ghi kết quả (UTF-8) vào **đúng**
đường dẫn `write_to`. Không ghi file nào khác, không sửa ảnh. Chỉ ghi nội dung — không thêm lời dẫn
kiểu "Đây là nội dung...".

## A. Chép chữ trang (`page_NNN.md`)

1. **Chép nguyên văn**, đúng ngôn ngữ gốc. Không dịch, không tóm tắt, không diễn giải, không sửa lỗi
   chính tả của bản gốc. Tiếng Việt giữ đủ dấu; tiếng Nhật giữ nguyên kanji/kana.
2. **Giữ cấu trúc** bằng markdown:
   - Tiêu đề → `##`, `###` (không dùng `#` — cấp đó dành cho tên tài liệu).
   - Danh sách → `-` hoặc `1.`; đoạn văn cách nhau một dòng trống.
   - Bảng → bảng markdown (`| a | b |` + dòng `| --- | --- |`). Ô gộp: lặp lại giá trị ở các ô liên quan.
   - Chữ in đậm/nghiêng rõ ràng → `**đậm**`, `*nghiêng*`.
3. **Chỗ không chắc chắn**: ghi từ đoán kèm `[?]` (vd `Nguyễn Văn A[?]`). Không đọc được hẳn → `[?]`.
   Không bịa số liệu: số không đọc rõ ghi `[?]`.
4. **Thành phần không phải chữ**:
   - Chữ ký → `[chữ ký]`; con dấu → `[con dấu: <chữ đọc được trên dấu>]`; logo → `[logo: <tên>]`.
   - Ảnh/hình minh họa → `_[Hình: <mô tả ngắn một câu>]_`.
   - Biểu đồ → mô tả ngắn; có nhãn số rõ ràng thì thêm bảng số liệu. Số ước lượng theo trục (không có
     nhãn) phải ghi rõ "ước lượng".
   - Chữ viết tay → chép nếu đọc được, kèm `[viết tay]` ở đầu đoạn.
5. **Bỏ qua**: header/footer lặp lại, số trang, đường kẻ trang trí.
6. Trang trống → ghi đúng `[trang trống]`. Không mở/đọc được ảnh → ghi đúng `[không đọc được ảnh]`
   (tài liệu sẽ chỉ giữ ảnh tham chiếu).

## B. Mô tả ảnh nhúng (`image_<tên>.md`)

1. Viết bằng **ngôn ngữ người dùng đang chat**, 1–3 câu: ảnh thể hiện gì và **ý chính muốn truyền tải**
   trong tài liệu (vd "Sơ đồ quy trình duyệt đơn 4 bước: ... → ...; bước 3 có nhánh từ chối").
2. **Chữ có trong ảnh** (tiêu đề, nhãn, số liệu, nội dung screenshot) → chép **nguyên văn** theo ngôn
   ngữ gốc, sau phần mô tả. Bảng/số liệu đọc rõ → bảng markdown; số ước lượng → ghi "ước lượng".
3. Ảnh trang trí, không mang thông tin (nền, hoa văn, ảnh bìa chung chung) → một câu ngắn, vd
   "Ảnh trang trí, không chứa thông tin."
4. Không đoán danh tính người trong ảnh; chỉ mô tả vai trò/bối cảnh nếu cần.
5. Không mở/đọc được ảnh → ghi đúng `[không đọc được ảnh]`.
