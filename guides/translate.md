# Luồng: dịch tài liệu giữ định dạng

**Dịch được:** `.docx`, `.xlsx`, `.xlsm`, `.pptx`, `.csv`, `.tsv`, `.txt`, `.md`; `.doc`, `.ppt` cần
LibreOffice (`.xls` không có LibreOffice vẫn dịch được nhưng mất định dạng). File đích: `<tên gốc>.<mã
ngôn ngữ>.<đuôi>` (vd `Báo cáo.en.docx`) trong `lazydoc-output/` cạnh file gốc, không ghi đè file có sẵn.
**Không dịch:** file ảnh, chữ trong ảnh, biểu đồ; PDF chưa hỗ trợ ở phiên bản này → gợi ý
chuyển sang Markdown (`LAZYDOC guide to-markdown`) nếu người dùng chỉ cần đọc nội dung.

Thêm/sửa thuật ngữ theo yêu cầu người dùng: xem `LAZYDOC guide glossary`.

## Bước 1 — Chọn file, ngôn ngữ, brief

1. **File:** người dùng đưa thư mục/nhiều đường dẫn → `LAZYDOC scan <đường dẫn...>` (`--recursive` nếu
   muốn lấy thư mục con), liệt kê **đánh số** các file dịch được (theo danh sách ở đầu), hỏi chọn. Đúng
   một file → bỏ qua bước hỏi.
2. **Hỏi một lần** (gộp một câu hỏi, bỏ phần người dùng đã nói rõ):
   - Ngôn ngữ đích (chưa nói → hỏi; gợi ý Việt / Anh / Nhật).
   - **Brief:** lĩnh vực + văn phong + yêu cầu thêm (vd "Hợp đồng thương mại; trang trọng; giữ nguyên tên
     công ty"). Đề xuất sẵn dựa trên tên file và — nếu có — báo cáo tóm tắt `<tên file gốc>.summary.md`
     trong `lazydoc-output/` cạnh file (Read). Người dùng không có yêu cầu → brief rỗng.
   - Glossary được áp **tự động**, không cần hỏi.

## Bước 2 — Chuẩn bị

Mỗi file một lệnh (mã ngôn ngữ ISO: `vi`, `en`, `ja`...):

```
LAZYDOC translate-prepare "<file>" --to <mã> --brief "<brief>"
```

Thêm `--out "<thư mục>"` nếu người dùng chỉ định nơi lưu. Ghi nhớ của mỗi file: `work_dir`, `output`,
`pending` (batch cần dịch: `src`, `tgt`), `batches_total`, `est_tokens` (usage ước lượng của phần còn
phải dịch).

- `exit_code` 1 → ghi nhận `error` để báo, bỏ qua file đó.
- `warnings` có "mất định dạng" (vd `.xls` khi máy không có LibreOffice) → báo và **hỏi xác nhận** trước
  khi dịch file đó.
- `resumed: true` và `batches_done` > 0 → đã có bản dịch dở cùng nội dung: báo "đã dịch X/Y phần" và
  hỏi **tiếp tục** (mặc định) hay **dịch lại từ đầu** (chạy lại lệnh trên, thêm `--fresh`; cũng cần
  `--fresh` khi người dùng đổi brief).
- `to_translate` = 0 → không có chữ cần dịch, báo người dùng.

## Bước 3 — Dịch các batch

Đếm tổng batch `pending` và cộng `est_tokens` của mọi file.

- **> 3 batch → hỏi xác nhận trước khi dịch** (tốn nhiều usage): báo số file, số batch và usage ước lượng
  (tổng `est_tokens`, làm tròn, vd "khoảng 120.000 token"), hỏi: **dịch hết** (mặc định) hay **dừng**
  (có thể chọn bớt file). Chỉ dịch khi người dùng đồng ý; dừng → giữ thư mục làm việc, lần sau chạy lại
  sẽ tiếp tục.

Chạy `LAZYDOC guide translate-batch` (một lần) để lấy hướng dẫn dịch, rồi:

- **≤ 3 batch** → tự làm lần lượt: Read `src` → dịch theo hướng dẫn → Write `tgt`.
- **> 3 batch** (đã được đồng ý) → chia nhóm tối đa 3 batch, giao mỗi nhóm cho một **subagent**. Gọi **mọi subagent trong cùng một
  message, mỗi lệnh Agent đặt `run_in_background: false`** — vẫn chạy song song, và quyền đọc/ghi của skill
  chỉ còn hiệu lực khi chưa kết thúc lượt trả lời (không chạy nền rồi dừng lại chờ). Prompt cho subagent:
  **nguyên văn** hướng dẫn dịch ở trên (subagent không đọc được file trong thư mục skill), danh sách cặp
  `src → tgt` của nhóm, yêu cầu chỉ ghi đúng các file `tgt` đó rồi báo lại số batch đã xong.
  Subagent báo không đọc/ghi được file (bị chặn quyền) → tự dịch tuần tự các batch đó.

Bị dừng giữa chừng không sao: batch nào đã có `tgt` hợp lệ được giữ, chạy lại skill sẽ tiếp tục.

## Bước 4 — Kiểm tra, sửa lỗi

Với mỗi file: `LAZYDOC translate-status "<work_dir>"`.
- `ready: true` → bước 5.
- Còn `pending`: batch `missing` → dịch tiếp; batch `incomplete`/`invalid` → đọc `errors` (theo id) và
  sửa đúng các id đó theo phần "Sửa lỗi" của hướng dẫn, rồi `status` lại. Sau 2 vòng sửa vẫn lỗi → báo
  người dùng các id lỗi, hỏi có ghép phần đã dịch không (bước 5 thêm `--allow-partial`: chuỗi lỗi giữ
  nguyên gốc).
- `glossary_warnings` (bản dịch chưa dùng thuật ngữ glossary) → xem lại từng id, sửa nếu đúng là bỏ sót
  (không bắt buộc khi ngữ cảnh khác nghĩa).

## Bước 5 — Ghép file đích

```
LAZYDOC translate-apply "<work_dir>"
```

- `exit_code` 1 với "đang mở" / "bị khóa" → nhờ người dùng đóng file đích trong Office rồi chạy lại.
- `exit_code` 1 với "File đích không hợp lệ" → không có file nào bị ghi; báo người dùng lỗi.

## Bước 6 — Báo kết quả

Mỗi file: `✓ <tên file> → <output>` (hoặc `✗ <tên file>: <error>`), kèm:
- `warnings` diễn đạt lại ngắn gọn (vd tên sheet giữ nguyên vì công thức tham chiếu, đoạn giữ nguyên vì
  sai tag); `missing_units` > 0 → số chuỗi còn giữ nguyên gốc kèm vài ví dụ (`missing_examples`).
- Nhắc: biểu đồ và chữ trong ảnh không được dịch; nên mở file kiểm tra lại bố cục (chữ dịch dài hơn có
  thể tràn khung).
- `warnings` có "cập nhật field" (file Word có tham chiếu chéo) → dặn người dùng: khi mở file, Word hỏi
  cập nhật field → chọn **Yes** để tham chiếu ("Bảng 1", tiêu đề mục) hiển thị theo bản dịch.

Thư mục làm việc (`work_dir`) được **giữ lại** để sửa bản dịch rồi ghép lại (`translate-apply`). Hỏi người
dùng có muốn xóa không; đồng ý → `LAZYDOC translate-clean "<work_dir>"` cho từng file.

Chỉ khi thấy thuật ngữ chuyên ngành **lặp lại trong các batch đã dịch** mà chưa có trong glossary → nêu
2–5 thuật ngữ cụ thể kèm bản dịch đã dùng, đề xuất thêm (`glossary add`) để các lần dịch sau thống nhất.
Không thấy thì bỏ qua phần này.
