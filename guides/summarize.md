# Luồng: tóm tắt tài liệu

**Ngôn ngữ:** viết báo cáo và trả lời bằng **ngôn ngữ người dùng đang chat**. Mẫu báo cáo bên dưới viết
tiếng Việt — nếu người dùng chat bằng ngôn ngữ khác thì dịch cả tiêu đề mục.

## Bước 1 — Chuyển tài liệu sang Markdown

Làm theo đúng thứ tự các bước A–C dưới đây với đầu vào của người dùng (kèm `--out` nếu có). Từ kết quả
`convert` (lần chạy cuối), ghi nhớ với mỗi file thành công: `output` (file `.md`), `est_tokens`,
`outline`, `parts` (nếu có), `table_stats` (nếu có), `warnings`. File lỗi → ghi nhận để báo, bỏ qua khi
tóm tắt.

<!-- include: convert -->

## Bước 2 — Đọc nội dung

**Đọc hết nội dung của mọi file** — tóm tắt dựa trên những gì đã đọc. Grep chỉ để tìm thêm/đối chiếu,
**không thay cho việc đọc** (đọc vài dòng khớp từ khóa sẽ bỏ sót ý không chứa từ khóa đó). Không được
kết luận "không có ..." về một file chưa đọc hết.

- **Kết quả `convert` không có `read_groups`** (tổng `total_est_tokens` ≤ ~60.000) → tự đọc **toàn bộ**
  từng file `.md`, lần lượt, ghi chú ý chính của từng file trước khi sang file sau. File có `parts` → Read
  từng phần như hướng dẫn ở bước 1 (không Read cả file một lần — sẽ sót phần đuôi).
- **Có `read_groups`** (nội dung nhiều — kể cả khi từng file đều nhỏ): mỗi nhóm giao cho một
  **subagent**. Gọi **mọi subagent trong cùng một message, mỗi lệnh Agent đặt
  `run_in_background: false`** — vẫn chạy song song, và quyền của skill chỉ còn hiệu lực khi chưa kết thúc
  lượt trả lời (không chạy nền rồi dừng chờ). Prompt cho subagent:
  - Danh sách `items` của nhóm: đường dẫn file `.md`, và khoảng dòng `start_line`–`end_line` nếu có (Read
    với `offset` = `start_line`, `limit` = `end_line − start_line + 1`; không có khoảng dòng → đọc cả file);
    mục có `table_header` → chép nguyên văn dòng đó vào prompt, nói rõ là tiêu đề cột của bảng mà khoảng
    dòng bắt đầu ở giữa; ngôn ngữ người dùng đang chat.
  - Yêu cầu **đọc hết** các mục và trả về **ghi chú chi tiết** theo từng file (không phải tóm tắt ngắn):
    mọi ý chính, sự kiện, số liệu, tên riêng, ngày tháng, việc được giao/yêu cầu, rủi ro, điểm mơ hồ; ghi
    rõ file và heading nguồn. Không bịa thêm.
  - Subagent báo không đọc được file (bị chặn quyền) → tự đọc tuần tự từng mục (Read với
    `offset`/`limit`), ghi chú xong mục này mới đọc mục sau.
- **Bảng lớn** (có trong `table_stats`): lấy số liệu tổng hợp từ `table_stats`, chỉ đọc vài hàng đầu để
  hiểu cấu trúc; nêu ngoại lệ (giá trị hiếm trong `counts`) trong báo cáo.
- Nếu ghi chú gộp lại vẫn quá lớn (> ~30.000 token) → gom thành nhóm, tóm lược từng nhóm rồi mới viết
  báo cáo.
- **Ảnh:** mô tả ảnh và chữ chép từ trang scan đã có sẵn trong `.md` — chỉ mở ảnh gốc khi phần chữ
  không đủ nghĩa. Nội dung đọc từ ảnh có thể sai sót → khi dựa vào số liệu từ ảnh, ghi rõ nguồn là ảnh.

## Bước 3 — Viết báo cáo

**Triết lý:** báo cáo phải giúp người đọc hiểu mọi thứ **mà không cần đọc file gốc**. Không chỉ tóm tắt
mà còn **phân tích, bổ sung kiến thức, đề xuất hành động**. Chỉ dùng thông tin có trong tài liệu; phần
kiến thức bổ sung phải ghi rõ là bổ sung. Mục không có nội dung thì bỏ, không viết "không có".

**Độ dài tương xứng nội dung, không lặp ý — rút gọn câu chữ, không bỏ dữ kiện:** giữ mọi số liệu cụ thể
(kể cả số trong biểu đồ, bảng), tên người/đơn vị phụ trách, mốc thời gian, ngoại lệ — viết "chi nhánh A
dẫn đầu, 12,3 tỷ (tháng 6)" chứ không chỉ "chi nhánh A dẫn đầu".
- Nhiều file **cùng loại, cùng mẫu** (báo cáo tuần, biên bản định kỳ, phiếu cùng biểu mẫu) → mục 2 là
  **một bảng** `| File | Điểm riêng |` (mỗi file một dòng), không viết mục con cho từng file.
- Mục 3 chỉ kết nối, so sánh, chỉ ra mâu thuẫn giữa các file — không chép lại nội dung đã có ở mục 2.
- Phần nội dung lặp lại giữa các file (khung mẫu, việc thường kỳ) → một câu ở mục 1, không liệt kê lại.

Ghi file bằng tool **Write** (UTF-8), đặt trong thư mục chứa file `.md` output:
- 1 file → `<tên file gốc>.summary.md` (vd `Báo cáo.docx.summary.md`).
- Nhiều file → `summary-<YYYYMMDD-HHmm>.md`.

Mẫu (điều chỉnh tiêu đề mục 3 theo nội dung thực tế; tài liệu không liên quan nhau thì tổng hợp riêng):

```markdown
# Báo cáo tổng hợp tài liệu

- **Ngày tạo**: YYYY-MM-DD HH:mm
- **Số file**: N file
- **Nguồn**: [<tên file 1>](<đường dẫn tương đối tới file .md 1>), ...

## 1. Tổng quan chung

Ý nghĩa, mục đích chung của toàn bộ tài liệu. Mối liên hệ giữa các file (hoặc ghi rõ các file không
liên quan nhau).

## 2. Phân tích từng file

### 2.1. <Tên file gốc>
- **Ngôn ngữ**: (chỉ ghi khi khác ngôn ngữ người dùng đang chat)
- **Loại tài liệu**: Báo cáo / Hợp đồng / Bảng dữ liệu / Thuyết trình / Biên bản / ...
- **Ý nghĩa**: File nói về gì, phục vụ mục đích gì.
- **Nội dung chính**:
  - ...
- **Bổ sung kiến thức**: Giải thích thuật ngữ, khái niệm, quy trình file đề cập nhưng chưa rõ.
- **Lưu ý đặc biệt**: Biểu đồ/hình ảnh quan trọng, trang scan (nội dung đọc từ ảnh), phần bị cắt bớt
  (vd sheet quá lớn), trang chưa đọc được.

## 3. Tổng hợp nội dung chi tiết

Kết nối thông tin giữa các file, chỉ ra điểm bổ sung hoặc mâu thuẫn.

### 3.1. Chủ đề / Nội dung chính
### 3.2. Số liệu / Dữ kiện quan trọng
### 3.3. Vấn đề / Rủi ro được đề cập

## 4. Đề xuất và hướng đi tiếp theo

- **Việc cần làm**: (nếu tài liệu giao việc) liệt kê cụ thể.
- **Giải pháp / hướng tiếp cận**: (nếu tài liệu nêu vấn đề).
- **Câu hỏi cần làm rõ**: điểm mơ hồ, thiếu, mâu thuẫn — cần xác nhận lại với người gửi tài liệu.
- **Nên tìm hiểu thêm**: (nếu cần).

- [ ] Hành động 1
- [ ] Hành động 2
```

## Bước 4 — Trả lời người dùng

Trong chat, trình bày **ngắn gọn**: tổng quan (mục 1, vài câu), 3–5 ý quan trọng nhất, việc cần làm
(nếu có), rồi đường dẫn file báo cáo chi tiết. File lỗi/chưa đọc được → liệt kê kèm lý do. Gợi ý bước
tiếp: hỏi đáp thêm về tài liệu.
