# Luồng: chuyển tài liệu sang Markdown

**Hỗ trợ:** `.docx`, `.xlsx`, `.xlsm`, `.xls`, `.csv`, `.tsv`, `.pptx`, `.pdf`, ảnh (`.png`, `.jpg`,
`.jpeg`, `.gif`, `.webp`, `.bmp`, `.tif`, `.tiff`); `.doc` và `.ppt` cần LibreOffice. Trang PDF scan /
lỗi font và file ảnh: Claude đọc ảnh và chép chữ; ảnh nhúng: Claude mô tả nội dung. Ảnh gốc luôn được
giữ trong `.md` để đối chiếu.

## Bước 1 — Chuyển đổi

Làm theo đúng thứ tự các bước A–C dưới đây, kèm `--out` / `--max-rows` nếu người dùng chỉ định.

<!-- include: convert -->

## Bước 2 — Báo kết quả

Với mỗi phần tử trong `results` (lần convert cuối):
- `ok: true` → `✓ <tên file> → <output>` kèm số ảnh, ước lượng token (`est_tokens`), và `warnings` (nếu
  có) diễn đạt lại ngắn gọn.
- `ok: false` → `✗ <tên file>: <error>`.

Kết thúc bằng một dòng tổng: bao nhiêu file thành công / thất bại.

**Không tự đọc lại toàn bộ file `.md`** sau khi convert (tốn usage) — chỉ đọc khi người dùng hỏi về nội
dung. File lớn có `parts` (khoảng dòng chia sẵn tại heading) hoặc `outline` → đọc theo từng đoạn thay vì
cả file.

Gợi ý bước tiếp theo: hỏi đáp về nội dung tài liệu, tóm tắt, hoặc dịch.
