# LazyDoc

Skill cho Claude Code giúp **đọc, tóm tắt và dịch tài liệu** Word, Excel, PowerPoint, PDF, ảnh — ngay trong
Claude Code, dùng gói Claude bạn đang có, không cần API key.

## Bắt đầu nhanh

1. **Cần có:** Claude Code và **Python 3.10+** (Windows: khi cài từ [python.org](https://www.python.org/downloads/)
   nhớ tick *Add python.exe to PATH*).
2. **Cài skill:** giải nén file zip vào thư mục skill của Claude Code, sao cho có file:
   - Windows: `%USERPROFILE%\.claude\skills\lazydoc\SKILL.md`
   - macOS / Linux: `~/.claude/skills/lazydoc/SKILL.md`
3. **Mở Claude Code và nói việc cần làm**, ví dụ `Tóm tắt file D:/Bao-cao/Q3.docx`.
   Lần đầu, Claude xin cài thư viện xử lý tài liệu (~130 MB, vào `~/.lazydoc/`, không ảnh hưởng Python của
   máy) — đồng ý là xong.

## Làm được gì

Nói bằng lời thường, hoặc gõ `/lazydoc` kèm yêu cầu. Đưa đường dẫn file hoặc cả thư mục (Claude liệt kê
file để bạn chọn). Kết quả nằm trong thư mục `lazydoc-output/` cạnh file gốc.

| Việc | Ví dụ | Kết quả |
|---|---|---|
| **Tóm tắt** một hoặc nhiều file | `Tóm tắt các file trong D:/Bao-cao/Q3` | Báo cáo `….summary.md`: ý chính, số liệu, rủi ro, việc cần làm |
| **Dịch giữ nguyên định dạng** | `Dịch "D:/Hop dong/HĐ.docx" sang tiếng Anh` | `HĐ.en.docx` — giữ đậm/nghiêng, bảng, ảnh, link, công thức |
| **Chuyển sang Markdown** để đọc, hỏi đáp, làm ngữ cảnh cho AI | `Chuyển D:/Tai-lieu/quy-trinh.pdf sang markdown` | `quy-trinh.pdf.md` + thư mục ảnh |
| **Bảng thuật ngữ** cho bản dịch | `Thêm thuật ngữ: máy chủ = server = サーバー` | Lưu vào glossary, tự áp khi dịch |

Sau khi tóm tắt hay chuyển Markdown, cứ hỏi tiếp về nội dung: *"Hợp đồng này hết hạn khi nào?"*

**Định dạng hỗ trợ**
- Đọc, tóm tắt: `.docx` `.xlsx` `.xls` `.pptx` `.pdf` (kể cả PDF scan) `.csv` `.txt` `.md`, ảnh `.png` `.jpg`…
- Dịch: `.docx` `.xlsx` `.xlsm` `.pptx` `.csv` `.txt` `.md`.
- File đời cũ `.doc` `.ppt` (và dịch `.xls` mà vẫn giữ định dạng) cần cài thêm
  [LibreOffice](https://www.libreoffice.org).

## Khi dịch, Claude sẽ hỏi

- **Ngôn ngữ đích** (nếu bạn chưa nói) và **lĩnh vực / văn phong**, vd "hợp đồng, trang trọng". Không có yêu
  cầu gì thì bỏ qua.
- **Xác nhận trước khi dịch file dài**, kèm ước lượng usage. Dừng giữa chừng không sao: lần sau yêu cầu dịch
  lại file đó là làm tiếp từ chỗ dừng.

Bảng thuật ngữ được áp **tự động**. Quản lý bằng lời: `Thêm thuật ngữ …`, `Xem glossary`,
`Xóa thuật ngữ máy chủ`, `Import glossary từ D:/thuat-ngu.csv` (hoặc từ app LazyDoc bản cũ). Glossary chung
lưu ở `~/.lazydoc/glossary.json`; glossary riêng cho một dự án lưu ở `.lazydoc/glossary.json` trong thư mục
đang mở.

## Cần biết

- **Chưa dịch được:** PDF (hãy chuyển sang Markdown để đọc nội dung), chữ trong ảnh, biểu đồ, comment.
- **Mở bản dịch kiểm tra trước khi gửi:** chữ dịch dài hơn có thể tràn khung. File Word có tham chiếu chéo sẽ
  hỏi *cập nhật field* khi mở → chọn **Yes**.
- Chữ Claude đọc từ ảnh / trang scan **có thể sai** — file `.md` luôn giữ ảnh gốc ngay cạnh để đối chiếu.
- Sheet Excel rất lớn: mặc định lấy 2.000 hàng mỗi sheet (số liệu thống kê vẫn tính trên toàn bộ); muốn lấy
  hết thì nói *"lấy tất cả các hàng"*.
- Tài liệu lớn, nhiều trang scan, nhiều ảnh thì tốn nhiều usage — Claude báo ước lượng và hỏi trước.
- File được xử lý trên máy bạn; nội dung chỉ gửi tới Claude như khi bạn chat. File gốc không bao giờ bị ghi đè.

## Cập nhật, gỡ, gặp lỗi

- **Cập nhật:** xóa thư mục `lazydoc` cũ, giải nén bản mới vào cùng chỗ.
- **Gỡ:** xóa thư mục `lazydoc` và `~/.lazydoc/venv` (giữ `~/.lazydoc/glossary.json` nếu muốn giữ thuật ngữ).
- **Lỗi môi trường:** `/lazydoc setup` để kiểm tra, `/lazydoc setup --force` để cài lại thư viện.
- **Báo file đang mở / bị khóa:** đóng file trong Word/Excel rồi làm lại.
- **Dùng chung cho cả nhóm trong một dự án:** đặt skill vào `<dự án>/.claude/skills/lazydoc/`.
