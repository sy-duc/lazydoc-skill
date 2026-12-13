# Các bước chuyển tài liệu sang Markdown (dùng chung cho các luồng của lazydoc)

## A. Chọn file

- Người dùng đưa **thư mục** và đã nói rõ xử lý **tất cả** file → bỏ bước chọn, sang bước B với chính
  thư mục đó (`convert` nhận thư mục: lấy mọi file đọc được bên trong).
- Người dùng đưa **thư mục**, glob, hoặc nhiều đường dẫn mà chưa rõ lấy file nào → chạy
  `LAZYDOC scan <đường dẫn...>` (thêm `--recursive` nếu người dùng muốn lấy cả thư mục con). Liệt kê
  kết quả **đánh số**: tên · kích thước · định dạng, đánh dấu file `supported: false` là "chưa hỗ trợ".
  Hỏi người dùng chọn: nhận số, khoảng (`1-3`), hoặc "tất cả" (= mọi file được hỗ trợ).
- Chỉ có **đúng một** file phù hợp, hoặc người dùng đưa thẳng file → bỏ qua bước hỏi.

## B. Chuyển đổi

Chạy một lệnh cho tất cả file đã chọn (đường dẫn có khoảng trắng phải đặt trong ngoặc kép):

```
LAZYDOC convert "<file 1>" "<file 2>" ...
```

Lấy cả thư mục: `LAZYDOC convert "<thư mục>"` (thêm `--recursive` để lấy cả thư mục con).

- `--out "<thư mục>"` nếu người dùng chỉ định nơi lưu. Mặc định: `lazydoc-output/` cạnh file gốc, gồm
  `<tên file gốc>.md` + thư mục ảnh `<tên file gốc>.assets/`. Chạy lại ghi đè output cũ của chính file đó.
- Bảng tính mặc định lấy tối đa 2000 hàng có dữ liệu mỗi sheet; `--max-rows <N>` nếu người dùng muốn
  nhiều hơn (`0` = không giới hạn — cảnh báo file `.md` có thể rất lớn).
- `error` báo PDF **cần mật khẩu** / **mật khẩu không đúng** → hỏi người dùng mật khẩu, chạy lại riêng
  file đó với `--password "<mật khẩu>"`. Không nhắc lại mật khẩu trong câu trả lời.
- `warnings` có "hạn chế sao chép" → nói rõ file bị chủ sở hữu cấm copy nội dung và **hỏi người dùng xác
  nhận** có quyền sử dụng nội dung trước khi đọc/tóm tắt/dịch.

Mỗi phần tử `results` thành công có: `output` (file `.md`), `est_tokens`, `outline` (heading kèm số
dòng), `parts` (chỉ khi file không đọc hết được trong một lần Read — quá nhiều token hoặc quá 1.800 dòng:
khoảng dòng chia sẵn; phần bắt đầu giữa bảng có `table_header` = dòng tiêu đề cột của bảng đó),
`warnings`, `vision` (nếu có ảnh cần Claude đọc), `table_stats` (chỉ khi có bảng ≥ 50 hàng — xem dưới).
Ngoài `results`: `total_est_tokens` (tổng mọi file) và `read_groups` (chỉ khi tổng lớn: kế hoạch đọc chia
nhóm cho subagent, phủ mọi file/phần).

**Đọc file `.md` có `parts`:** không Read cả file một lần (tool Read chỉ trả tối đa 2000 dòng / ~25.000
token — phần đuôi bị bỏ sót mà không báo). Read lần lượt từng phần với `offset` = `start_line`, `limit` =
`end_line − start_line + 1`. Phần có `table_header` → đọc kèm dòng đó để biết cột nào là gì.

**`table_stats`** — thống kê tính sẵn cho mỗi bảng lớn: `section` (sheet/phần chứa bảng), `title` (nếu
có), `rows`, từng cột (`number`: `sum`/`min`/`max`/`mean`; `category`: `counts` đếm từng giá trị, nhiều →
ít; `text`: số giá trị khác nhau + ví dụ), `group_sums` (tổng cột số theo từng giá trị của cột phân loại).
Dùng các số này thay vì đọc hết hàng hay tự tính. Giá trị chỉ xuất hiện 1–2 lần trong `counts` thường là
ngoại lệ đáng nêu → Grep giá trị đó trong file `.md` để biết dòng cụ thể.
- Thống kê tính trên **toàn bộ** dữ liệu. Có `rows_in_markdown` → bảng bị cắt bởi `--max-rows`: `.md` chỉ
  chứa ngần ấy hàng, nhưng `rows`/`counts`/`sum` là của cả bảng — Grep không thấy hàng nằm ngoài phần đó.
- Cột `number_ambiguous`: không rõ `.`/`,` là phân cách nghìn hay dấu thập phân (vd `1.500`) → có hai bộ
  số `as_comma_decimal` (`1.500` = 1500, kiểu VN) và `as_dot_decimal` (`1.500` = 1,5). Chọn theo ngữ cảnh
  (tên cột, đơn vị tiền...) và nói rõ cách hiểu đã chọn trong câu trả lời.

## C. Đọc ảnh (chỉ khi `vision` có việc chưa làm)

`vision` có hai danh sách, mỗi phần tử có `image` (ảnh cần xem) và `write_to` (file cần ghi):
- `pending_pages`: trang chỉ đọc được bằng ảnh (PDF scan / lỗi font, file ảnh) → **chép chữ**.
- `pending_images`: ảnh nhúng trong tài liệu (đã bỏ icon, ảnh trùng, ảnh trang scan) → **mô tả**.

1. Đếm tổng số việc (trang + ảnh) của mọi file.
   - **≤ 10 việc** → làm luôn, không hỏi.
   - **> 10 việc** → báo người dùng số trang, số ảnh và usage ước lượng (~3.000 token/trang, ~1.500
     token/ảnh), hỏi chọn: **làm hết** (mặc định), **chỉ chép chữ trang**, hoặc **bỏ qua** (`.md` đã có
     sẵn link ảnh để tham chiếu).
2. Chạy `LAZYDOC guide vision` (một lần) để lấy hướng dẫn đọc ảnh.
3. Với mỗi việc: **Read** ảnh `image` rồi **Write** kết quả vào đúng đường dẫn `write_to`, theo hướng dẫn
   (phần A cho `page_*.md`, phần B cho `image_*.md`).
   - **≤ 5 việc**: tự làm lần lượt.
   - **> 5 việc**: chia nhóm tối đa 5 việc, giao mỗi nhóm cho một **subagent**. Gọi **mọi subagent
     trong cùng một message, mỗi lệnh Agent đặt `run_in_background: false`** — vẫn chạy song song, và
     quyền của skill chỉ còn hiệu lực khi chưa kết thúc lượt trả lời (không chạy nền rồi dừng chờ). Prompt
     cho subagent gồm: **nguyên văn** hướng dẫn đọc ảnh ở trên (subagent không đọc được file trong
     thư mục skill), ngôn ngữ người dùng đang chat, danh sách cặp `ảnh → file cần ghi` của nhóm, yêu cầu chỉ ghi
     đúng các file đó rồi báo lại số việc đã xong.
4. Chạy lại **đúng lệnh convert ở bước B** (cho các file vừa làm) → chữ chép và mô tả được ghép vào
   `.md`. Việc nào vẫn còn trong `pending_*` thì làm tiếp.

Có nội dung do Claude đọc từ ảnh → khi báo lại, nhắc người dùng có thể **sai sót**, ảnh gốc được giữ
ngay cạnh trong `.md` để đối chiếu.
