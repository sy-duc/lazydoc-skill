# Luồng: quản lý bảng thuật ngữ (glossary)

Dùng lệnh phù hợp với yêu cầu, rồi báo kết quả:

| Việc | Lệnh |
|---|---|
| Thêm / sửa | `LAZYDOC glossary add "vi=máy chủ" "en=server" ["ja=サーバー"] [--note "CNTT"]` |
| Xem / tìm | `LAZYDOC glossary list [--find "<từ>"]` |
| Xóa | `LAZYDOC glossary remove "<thuật ngữ>"` |
| Import CSV | `LAZYDOC glossary import "<file.csv>"` (dạng `lang_from,term_from,lang_to,term_to` của tool cũ, hoặc header mã ngôn ngữ `vi,en,ja,note`) |
| Chuyển từ app LazyDoc cũ | `LAZYDOC glossary import --lazydoc-app` |
| Xuất CSV (mở bằng Excel) | `LAZYDOC glossary export "<file.csv>"` |

- Mặc định ghi vào glossary **chung** (`~/.lazydoc/glossary.json`, dùng cho mọi dự án). Thêm `--project`
  khi người dùng muốn thuật ngữ chỉ cho dự án hiện tại (`./.lazydoc/glossary.json` — ưu tiên hơn glossary
  chung khi trùng).
- Mã ngôn ngữ dạng ISO: `vi`, `en`, `ja`, `zh`, `ko`... `add` gộp vào thuật ngữ đã có chung một giá trị.
- `import` báo `conflicts` (cặp mâu thuẫn bản dịch đã có, bị bỏ qua) → liệt kê cho người dùng chọn giữ
  bản nào, sửa bằng `add`.
- Glossary được áp **tự động** khi dịch, không cần thao tác thêm.
