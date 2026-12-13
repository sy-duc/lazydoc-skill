# Thử nghiệm so sánh: tóm tắt/hỏi đáp bằng skill lazydoc và prompt thường

Trả lời câu hỏi: với việc đọc nhiều tài liệu Office (tóm tắt, hỏi đáp), skill có hơn việc người dùng
chat thẳng với Claude Code hay không. Kết quả dùng để quyết định giữ hay bỏ luồng tóm tắt, và làm mốc so
sánh sau khi viết lại luồng đọc.

## Cách chấm

Bộ tài liệu sinh bằng code, có **cài sẵn dữ kiện** ở những chỗ cách đọc thông thường dễ bỏ sót. Chấm
điểm = đếm dữ kiện xuất hiện trong câu trả lời, không chấm tay theo cảm nhận. Chi tiết: `scenarios.py`.

| Dữ kiện | Nằm ở |
|---|---|
| Doanh thu miền Nam Q3 | Chỉ có trong dữ liệu biểu đồ Word |
| Đơn vị thẩm định bước 2 | SmartArt Word |
| Người phụ trách dự án | Textbox Word |
| Quỹ dự phòng | Footnote Word |
| Hạn chót giai đoạn 1 | Speaker notes PowerPoint |
| Tỉ lệ hoàn thành hạ tầng | Biểu đồ PowerPoint |
| Mã dự án nội bộ | Chữ trong ảnh nhúng PowerPoint |
| Hợp đồng bị hủy | Hàng 1497 / 1600 của sheet Excel |
| Nhà thầu chính | CSV — đối chứng, cách nào cũng đọc được |
| 2 mâu thuẫn | Ngày ký (Word ≠ Excel), giá trị hợp đồng (Word ≠ PowerPoint) |

Ba tình huống:

| Mã | Việc | Bộ tài liệu |
|---|---|---|
| `s1` | Tóm tắt 6 file | `corpus/s1` (~32.000 token sau convert) |
| `s2` | Hỏi 9 câu cụ thể + câu hỏi về mâu thuẫn | `corpus/s1` |
| `s3` | Tóm tắt 12 báo cáo tuần: điểm mới từng tuần + liệt kê rủi ro (mỗi file 1 mã rủi ro + 1 sự kiện riêng chèn giữa đoạn văn, không có từ khóa chung — phải đọc từng file) | `corpus/s3` (~42.000 token) |

Hai cách chạy (chi tiết trong docstring `run_bench.py`): `skill` (`/lazydoc ...`, quyền mặc định) và
`plain` (cùng yêu cầu, chặn tool Skill, cho phép sẵn shell/đọc/ghi như người dùng bấm đồng ý mọi hộp
thoại; chặn cài thư viện vào Python chung bằng `PIP_REQUIRE_VIRTUALENV`).

## Chạy

```bash
.venv/Scripts/python.exe bench/summarize/make_corpus.py          # sinh bộ tài liệu (cần venv dev)
python bench/summarize/run_bench.py --out <thư mục kết quả>      # 3 tình huống × 2 cách × 2 lần
python bench/summarize/grade.py <thư mục kết quả>                # chấm → <thư mục>/report.md
```

- Cần skill đã deploy (`tools/deploy.py`) và venv `~/.lazydoc/venv` đã cài (để không tính bước setup).
- Mỗi lần chạy tốn usage thật của gói Claude (cả bộ ước lượng 0,8–1,5 triệu token) — hỏi trước khi chạy.
- Chạy dở bị dừng → chạy lại cùng lệnh, lần đã có `meta.json` được bỏ qua.

## Giới hạn

- `s3` đổi thiết kế ngày 2026-12-12 (thêm sự kiện riêng mỗi tuần): kết quả `s3` trong
  `results/2026-12-11-*` và `results/2026-12-12-v0.1.2.md` thuộc bản cũ, không so trực tiếp được.
- Regex chấm có thể lọt trường hợp diễn đạt lạ (vd viết số bằng chữ) — xem `grade.json` từng lần chạy
  (có danh sách file được chấm) khi kết quả bất thường.
- "Mâu thuẫn chỉ ra" = có cả hai giá trị + một từ chỉ mâu thuẫn ở bất kỳ đâu trong câu trả lời — gần
  đúng, nên đọc lại câu trả lời khi hai cách chênh nhau.
- Bản `plain` được cho phép sẵn mọi lệnh shell; người dùng thật sẽ bị hỏi quyền nhiều lần (ước lượng qua
  cột "Lệnh shell").
