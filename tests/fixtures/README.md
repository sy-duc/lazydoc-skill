# File mẫu cho test

| File | Nguồn | Dùng trong |
|---|---|---|
| `word/sample-factory.docx` | Sinh bằng `python -m tests.fixtures.make_samples` (từ `tests/readers/docx_factory.py`) | Chạy thử end-to-end. **Không sửa tay** — bị ghi đè mỗi lần sinh lại. |
| `word/sample-generated.docx` | Người dùng tạo bằng Microsoft Word | `tests/readers/test_docx_real_samples.py` — chứa biểu đồ, SmartArt, textbox vẽ tay, công thức, comment, header/footer. |
| `excel/sample.xlsx` | Người dùng tạo bằng Microsoft Excel | `tests/readers/test_xlsx_reader.py` — rich text, shape + connector, ảnh, ô gộp, 2 vùng dữ liệu, biểu đồ cột. |
| `powerpoint/sample.pptx` | Người dùng tạo bằng Microsoft PowerPoint | `tests/readers/test_pptx_reader.py` — slide tiêu đề có bullet, bảng gộp tiêu đề, shape + connector, ảnh, slide ẩn. |
| `pdf/sample-generated.pdf` | Export từ `word/sample-generated.docx` | `tests/readers/test_pdf_reader.py` — header/footer lặp, biểu đồ + SmartArt dạng vector, bullet font Symbol, công thức, link. |

Test đơn vị dùng file sinh trong thư mục tạm (không phụ thuộc file ở đây); chỉ test hồi quy "real
samples" đọc file người dùng tạo và tự bỏ qua nếu file không có.

## Còn có thể bổ sung thủ công (file Word thật)

Các mục chưa có trong `sample-generated.docx`, thêm khi tiện (mỗi mục kèm một dòng mô tả ngay trước):

1. Mục lục **có mục** (References → Table of Contents, sau khi đã có heading).
2. Heading nhiều cấp, bảng có ô gộp ngang/dọc, ảnh trong ô bảng, ảnh floating.
3. Danh sách nhiều cấp tùy chỉnh (Multilevel List) và danh sách đánh số bắt đầu lại từ 1.
4. Tracked changes thật (bật Track Changes, thêm/xóa vài chữ, **không** Accept).
5. Footnote và endnote có nội dung.
6. Hyperlink nội bộ tới heading, cross-reference.
7. Content control: checkbox, dropdown (Developer tab).
8. Đoạn tiếng Nhật; đoạn có ký tự đặc biệt `*`, `_`, `<Tên>`, `|`, `#`.
9. Bản lưu dạng Word 97-2003 (`.doc`) — cần LibreOffice để test.

### Excel (`excel/sample.xlsx`)

1. Công thức đã được Excel tính (vd `=SUM(...)`) — kiểm tra lấy đúng giá trị, không lấy công thức.
2. Ô định dạng phần trăm, tiền tệ, ngày tháng, giờ.
3. Một sheet ẩn (chuột phải tab → Hide).
4. Nhóm shape (chọn nhiều shape → Group) có mũi tên nối bên trong; mũi tên rẽ nhánh (A → B, A → C).
5. Biểu đồ đường có 2 series và tiêu đề trục; biểu đồ tròn.
6. Bản lưu dạng Excel 97-2003 (`.xls`).

### PowerPoint (`powerpoint/sample.pptx`)

Phần còn thiếu đang được phủ bằng file sinh code (`test_pptx_reader.build_presentation`), trừ SmartArt:

1. SmartArt (Insert → SmartArt), nên có 2 cấp.
2. Biểu đồ chèn bằng PowerPoint; bullet 3 cấp trong placeholder nội dung; speaker notes.
3. Bản lưu dạng PowerPoint 97-2003 (`.ppt`).

### PDF (`pdf/`)

Scan, lỗi font TCVN3, mật khẩu, khóa copy, 2 cột, bảng kẻ ô đang được sinh bằng code
(`tests/readers/pdf_factory.py`). Nên bổ sung file thật khi có:

1. PDF scan thật (máy scan hoặc chụp điện thoại, có chữ nghiêng/mờ) — chép chữ bằng Claude mới được thử
   trên ảnh render sạch; và một PDF scan > 5 trang để thử chia việc cho subagent.
2. PDF tiếng Việt cũ dùng font VNI/TCVN3 (copy ra bị lỗi dấu).
3. PDF nhiều cột thật (bài báo, tạp chí) và PDF có bảng không kẻ viền.
