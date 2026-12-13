---
name: lazydoc
description: Xử lý tài liệu Word (.docx, .doc), Excel (.xlsx, .xlsm, .xls), PowerPoint (.pptx, .ppt), PDF (kể cả PDF scan), CSV/TSV, TXT, Markdown và file ảnh — (1) chuyển sang Markdown giữ cấu trúc (heading, bảng kể cả ô gộp, từng sheet/slide, speaker notes, số liệu biểu đồ, SmartArt, công thức; trang scan được chép chữ, ảnh nhúng được mô tả) để đọc hoặc làm ngữ cảnh cho AI; (2) tóm tắt/phân tích một hoặc nhiều tài liệu thành báo cáo; (3) dịch tài liệu Office/text sang ngôn ngữ khác GIỮ NGUYÊN định dạng (đậm/nghiêng, bảng, ảnh, link, công thức, shape), tự áp bảng thuật ngữ, dịch dở vẫn tiếp tục được; (4) quản lý glossary. Convert Office/PDF/image documents to structured Markdown, summarize documents, translate documents while preserving formatting, manage translation glossary. Dùng khi người dùng muốn chuyển/trích xuất/đọc, tóm tắt, hỏi "file này nói gì", dịch file/thư mục tài liệu, hoặc thêm/xem/import thuật ngữ.
argument-hint: "[chuyển md | tóm tắt | dịch sang <ngôn ngữ> | glossary | setup] <file hoặc thư mục> [--out <thư mục>]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) Bash(py -3 "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) PowerShell(python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) PowerShell(py -3 "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) Read(//**/*.assets/*) Edit(//**/*.vision/*.md) Read(//**/*.md) Edit(//**/*.summary.md) Edit(//**/summary-*.md) Read(//**/.lazydoc-work/**) Edit(//**/.lazydoc-work/**/*.tgt.json)
---

# LazyDoc — đọc, tóm tắt, dịch tài liệu

Yêu cầu của người dùng: `$ARGUMENTS` (có thể trống — khi đó lấy từ hội thoại, hoặc hỏi). Tên file /
đường dẫn tương đối tính từ thư mục làm việc hiện tại — truyền thẳng cho lệnh, không đi tìm ở nơi khác.

`LAZYDOC` là viết tắt của lệnh sau (chạy nguyên văn, giữ ngoặc kép):

```
python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py"
```

Chạy **nguyên văn** từng lệnh, **không nối thêm** lệnh khác (`;`, `&&`, `|`, `echo $?`...) — lệnh ghép bị
chặn quyền. Mọi lệnh (trừ `guide`) in JSON có `exit_code` và `error` khi lỗi. `python` không có hoặc in
thông báo kiểu "Python was not found ... Microsoft Store" → thay `python` bằng `py -3` cho mọi lệnh.

Ngoài `LAZYDOC`, chỉ dùng tool Read / Grep / Write. **Không tự viết hay chạy script, lệnh khác** (`python -c`,
`python3`, `awk`, file `.py` tạm...) để đọc, đếm, cộng số liệu trong tài liệu — bị hỏi quyền, và trên
Windows `python3` còn mở Microsoft Store. Số liệu bảng lớn có sẵn trong `table_stats` của kết quả
`convert`; cần tìm dòng cụ thể → Grep trên file `.md`.

## Bước 1 — Chọn luồng việc

Xác định người dùng muốn gì rồi chạy **một lần** lệnh guide tương ứng; làm bước 2 (môi trường) rồi
làm theo đúng hướng dẫn trong guide:

| Người dùng muốn | Lệnh |
|---|---|
| Chuyển / trích xuất tài liệu sang `.md`, đọc nội dung, chuẩn bị làm ngữ cảnh cho AI | `LAZYDOC guide to-markdown` |
| Tóm tắt, tổng hợp, phân tích, "file này nói gì" | `LAZYDOC guide summarize` |
| Dịch file / thư mục tài liệu | `LAZYDOC guide translate` |
| Thêm / sửa / xem / xóa / import / export thuật ngữ (không dịch file) | `LAZYDOC guide glossary` |
| Hỏi LazyDoc là gì, dùng thế nào | `LAZYDOC guide readme` → trả lời gọn dựa trên nội dung, không bịa tính năng |
| Kiểm tra / cài lại môi trường (`setup`, `setup --force`) | Làm bước 2 (thêm `--force` cho `setup` nếu người dùng yêu cầu cài lại) |

Không rõ người dùng muốn gì (vd chỉ đưa đường dẫn file) → hỏi: chuyển Markdown, tóm tắt hay dịch.

## Bước 2 — Môi trường (mọi luồng trừ hỏi cách dùng)

Chạy `LAZYDOC doctor`.
- `exit_code` 0 → tiếp tục luồng việc.
- `exit_code` 3 → hỏi người dùng: "Lần đầu dùng cần cài thư viện xử lý tài liệu (~130 MB) vào thư mục
  riêng `<data_dir>`, không ảnh hưởng Python của máy. Đồng ý cài?" Đồng ý → `LAZYDOC setup`, rồi chạy lại
  `doctor`. Không đồng ý → dừng. `setup` báo `ok: false` → báo lỗi, trích phần cuối `error` kèm đường dẫn
  `log`, dừng.
- `exit_code` 4 → cần Python ≥ 3.10; hướng dẫn cài từ python.org (Windows: tick "Add python.exe to
  PATH") rồi dừng.
- `tools.libreoffice` = null → chỉ **thông báo** khi người dùng có file `.doc` / `.ppt` (cần LibreOffice).

Người dùng chỉ yêu cầu kiểm tra/cài môi trường → kết thúc bằng một câu: môi trường sẵn sàng hay chưa, kèm
version thư viện trong `packages` và việc người dùng cần làm (nếu có).
