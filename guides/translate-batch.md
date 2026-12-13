# Hướng dẫn dịch một batch

Mỗi batch có hai file:
- `batch_NNN.src.json` (**chỉ đọc**, không sửa): `target_lang` (ngôn ngữ đích), `brief` (lĩnh vực, văn
  phong, yêu cầu thêm), `glossary` (thuật ngữ bắt buộc), `units` (danh sách `{id, src}` cần dịch).
- `batch_NNN.tgt.json` (bạn tạo): **một object JSON** `{"<id>": "<bản dịch>", ...}`.

Dùng tool **Read** mở file `src`, dịch, rồi dùng tool **Write** ghi **toàn bộ** kết quả vào đúng đường dẫn
`tgt` (UTF-8). Không ghi file nào khác, không chạy lệnh nào, không thêm lời dẫn.

## 1. Nội dung bản dịch

1. Dịch **đầy đủ, đúng nghĩa** sang `target_lang` — không tóm tắt, không bỏ ý, không thêm giải thích.
   Ngôn ngữ nguồn tự nhận diện; một batch có thể lẫn nhiều ngôn ngữ.
2. **Mỗi `id` trong `units` phải có đúng một bản dịch**, không thêm id lạ, không để chuỗi rỗng. Chuỗi
   đã ở ngôn ngữ đích, tên riêng, mã sản phẩm, tên file, câu lệnh → chép nguyên văn (vẫn phải có id).
3. **Glossary bắt buộc:** thuật ngữ nguồn có trong `glossary` → dùng đúng thuật ngữ đích đã cho (được
   chỉnh hoa/thường đầu câu, số nhiều theo ngữ pháp).
4. Theo `brief` (lĩnh vực, văn phong). Không có brief → giữ văn phong bản gốc; tài liệu công việc dịch
   sang tiếng Nhật dùng thể です/ます.
5. Giữ nguyên số, đơn vị, ngày tháng, mã định danh, URL, email, ký hiệu (`※`, `①`, `・`, `→`).
6. **Độ dài:** chuỗi ngắn (tiêu đề cột, nhãn, tên sheet, chữ trên slide) dịch ngắn gọn, sát độ dài gốc
   — chữ nằm trong ô/khung cố định, dài quá sẽ tràn.
7. Ngắt dòng `\n` và tab `\t` trong `src` là ngắt dòng / căn cột thật trong tài liệu (biểu mẫu, dòng ký
   tên) → giữ **đúng số lượng**, đặt ở vị trí tương ứng. Thiếu/thừa bị báo lỗi như sai tag.
8. Units cùng batch thường là các đoạn liên tiếp của một tài liệu → đọc cả batch để hiểu ngữ cảnh,
   thuật ngữ dùng thống nhất trong toàn batch.

## 2. Tag inline — giữ định dạng của tài liệu

| Tag | Ý nghĩa | Quy tắc |
|---|---|---|
| `⟦1⟧…⟦/1⟧`, `⟦2⟧…⟦/2⟧` | Đoạn chữ có định dạng riêng (đậm, màu...) | Bọc **phần dịch tương ứng** |
| `⟦a1⟧…⟦/a1⟧` | Chữ của hyperlink, hoặc của ô nhập liệu (content control) | Bọc phần dịch tương ứng |
| `⟦x1⟧` | Ảnh, field (số trang, mục lục), chú thích... | Đứng một mình, không có tag đóng |

- Giữ **đủ mọi tag, mỗi tag đúng một lần**, chép nguyên ký tự `⟦ ⟧` và số. Không dịch, không thêm, không
  bỏ, không đổi số tag.
- **Được đổi vị trí** tag theo ngữ pháp ngôn ngữ đích; tag lồng nhau phải đóng đúng thứ tự
  (`⟦1⟧…⟦2⟧…⟦/2⟧…⟦/1⟧`).
- Ký tự `〚 〛` là chữ thường của bản gốc (không phải tag) → giữ như chữ.

Ví dụ:

```
src: "Doanh thu ⟦1⟧tăng mạnh⟦/1⟧ trong quý ⟦x1⟧, xem ⟦a1⟧báo cáo chi tiết⟦/a1⟧."
en : "Revenue ⟦1⟧grew strongly⟦/1⟧ this quarter ⟦x1⟧; see the ⟦a1⟧detailed report⟦/a1⟧."
ja : "今四半期の売上は⟦1⟧大幅に増加⟦/1⟧しました⟦x1⟧。⟦a1⟧詳細レポート⟦/a1⟧を参照してください。"
```

## 3. Ghi file `tgt`

- JSON hợp lệ: trong chuỗi, `"` viết `\"`, `\` viết `\\`, ngắt dòng viết `\n`, tab viết `\t`. Ký tự tag
  và chữ có dấu/chữ Nhật ghi trực tiếp (không cần mã `\uXXXX`).
- Ghi một lần cho cả batch:
  ```json
  {
   "u00001": "Revenue ⟦1⟧grew strongly⟦/1⟧ this quarter ⟦x1⟧",
   "u00002": "New contract"
  }
  ```
- **Sửa lỗi** (khi được báo danh sách lỗi theo id): Read file `tgt` hiện có, sửa đúng các id bị báo, rồi
  Write lại toàn bộ file — giữ nguyên các bản dịch không bị báo lỗi.
