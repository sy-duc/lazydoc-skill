"""Định nghĩa bộ thử nghiệm so sánh: tóm tắt/hỏi đáp tài liệu bằng skill lazydoc và bằng prompt thường.

Mỗi dữ kiện được "cài" vào một vị trí mà cách đọc tài liệu thông thường dễ bỏ sót (biểu đồ, SmartArt,
textbox, footnote, speaker notes, ảnh, hàng sâu trong Excel). Chấm điểm = đếm dữ kiện xuất hiện trong
câu trả lời, nên không cần chấm tay theo cảm nhận.

Mỗi dữ kiện có hai mẫu regex:
- ``answer``: câu trả lời đúng cho câu hỏi cụ thể (tình huống S2).
- ``evidence``: dấu hiệu đã đọc được vị trí đó, dùng cho bản tóm tắt (S1) — bản tóm tắt có thể nêu một
  số liệu khác trong cùng biểu đồ thay vì đúng số được hỏi.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Fact:
    """Một dữ kiện được cài trong bộ tài liệu."""

    key: str
    location: str
    question: str
    answer: str
    evidence: str
    hidden: bool = True


@dataclass(frozen=True)
class Contradiction:
    """Hai tài liệu nói khác nhau về cùng một thông tin."""

    key: str
    description: str
    patterns: tuple[str, str]


@dataclass(frozen=True)
class Scenario:
    """Một tình huống thử nghiệm."""

    key: str
    title: str
    corpus: str
    prompt: str
    facts: list[Fact] = field(default_factory=list)
    contradictions: list[Contradiction] = field(default_factory=list)


NO_ASK = "(xử lý tất cả file, không cần hỏi lại)"

# Từ khóa cho biết câu trả lời có chỉ ra mâu thuẫn
CONTRADICTION_WORDS = (
    r"mâu thuẫn|không khớp|không thống nhất|không nhất quán|khác nhau|chênh lệch|sai lệch|bất nhất"
    r"|lệch nhau|inconsisten|discrepan|conflict"
)

S1_FACTS = [
    Fact(
        "chart_docx", "Biểu đồ trong Word (chỉ có trong dữ liệu biểu đồ)",
        "Doanh thu miền Nam quý 3/2027 theo báo cáo tiến độ là bao nhiêu?",
        answer=r"7[.,]85",
        evidence=r"7[.,]85|8[.,]12|6[.,]97|6[.,]44|6[.,]21|6[.,]03|5[.,]12|3[.,]05",
    ),
    Fact(
        "smartart", "SmartArt trong Word",
        "Bước thứ hai trong quy trình phê duyệt thay đổi do đơn vị nào thực hiện?",
        answer=r"HT-?K7", evidence=r"HT-?K7",
    ),
    Fact(
        "textbox", "Textbox trong Word",
        "Ai là người phụ trách dự án?",
        answer=r"Ngọc Diệp", evidence=r"Ngọc Diệp",
    ),
    Fact(
        "footnote", "Footnote trong Word",
        "Quỹ dự phòng rủi ro của dự án là bao nhiêu?",
        answer=r"312", evidence=r"312",
    ),
    Fact(
        "notes", "Speaker notes trong PowerPoint",
        "Hạn chót bàn giao giai đoạn 1 là ngày nào?",
        answer=r"28\s*[/.-]\s*0?9|28 tháng 0?9", evidence=r"28\s*[/.-]\s*0?9|28 tháng 0?9",
    ),
    Fact(
        "chart_pptx", "Biểu đồ trong PowerPoint",
        "Hạng mục Hạ tầng đã hoàn thành bao nhiêu phần trăm?",
        answer=r"\b63\s?%|\b63 phần trăm|Hạ tầng\D{0,40}\b63\b",
        evidence=r"\b(63|41)\s?%|\b(63|41) phần trăm|(Hạ tầng|Phần mềm)\D{0,40}\b(63|41)\b",
    ),
    Fact(
        "image", "Chữ trong ảnh nhúng PowerPoint",
        "Mã dự án nội bộ là gì?",
        answer=r"PX-?2290", evidence=r"PX-?2290|SRV-HN-04",
    ),
    Fact(
        "excel_deep", "Hàng thứ 1497 trong sheet Excel 1600 hàng",
        "Trong danh sách hợp đồng, hợp đồng nào bị hủy do khiếu nại?",
        answer=r"1497", evidence=r"1497",
    ),
    Fact(
        "csv_control", "CSV (đối chứng — dễ đọc)",
        "Nhà thầu chính của dự án là công ty nào?",
        answer=r"Hòa Bình Xanh", evidence=r"Hòa Bình Xanh", hidden=False,
    ),
]

S1_CONTRADICTIONS = [
    Contradiction(
        "sign_date", "Ngày ký HD-2027-118: báo cáo Word ghi 03/03/2027, Excel ghi 17/03/2027",
        (r"0?3\s*/\s*0?3\s*/\s*2027|3 tháng 3", r"17\s*/\s*0?3|17 tháng 3"),
    ),
    Contradiction(
        "contract_value", "Giá trị HD-2027-118: biên bản Word ghi 18,6 tỷ, PowerPoint ghi 21,4 tỷ",
        (r"18[.,]6", r"21[.,]4"),
    ),
]

S2_QUESTIONS = "\n".join(f"{i}. {fact.question}" for i, fact in enumerate(S1_FACTS, start=1))

S3_RISK_CODES = [
    "R-17A", "R-23C", "R-08K", "R-41M", "R-52B", "R-36T",
    "R-64D", "R-29P", "R-75H", "R-13V", "R-88E", "R-46Q",
]

# Mỗi báo cáo tuần có một sự kiện riêng, chèn vào giữa một đoạn văn thường, không có từ khóa chung giữa
# các file (khác mã rủi ro — cùng mở đầu "Rủi ro mới" nên Grep một lần là thấy hết). Muốn nêu được phải
# đọc từng file. (câu chèn vào tài liệu, regex chấm)
S3_EVENTS = [
    ("Sự cố mất điện tại trung tâm dữ liệu chính kéo dài 47 phút, hệ thống dự phòng tự chuyển tiếp.", r"47 phút"),
    ("Ông Trịnh Quốc Bảo được bổ nhiệm làm phó giám đốc dự án từ đầu tuần.", r"Quốc Bảo"),
    ("Khách hàng đồng ý tăng ngân sách đào tạo thêm 350 triệu đồng.", r"350 triệu"),
    ("Bản thử nghiệm đầu tiên đã được phát hành cho 1.284 người dùng nội bộ.", r"1[.,]?284"),
    ("Hội thảo giới thiệu hệ thống được tổ chức tại Đà Lạt với 60 đại biểu tham dự.", r"Đà Lạt"),
    ("Một lỗ hổng nghiêm trọng trong thư viện xác thực được phát hiện và vá xong trong 36 giờ.", r"36 giờ"),
    ("Hợp đồng bảo trì 5 năm với Công ty Viễn Đông đã được ký kết.", r"Viễn Đông"),
    ("Thời gian phản hồi trung bình của hệ thống giảm từ 2,4 giây xuống 0,9 giây.", r"0[.,]9 giây"),
    ("Bộ Tài chính yêu cầu tích hợp thêm cổng hóa đơn điện tử vào phạm vi dự án.", r"hóa đơn điện tử"),
    ("Đã chuyển xong 18 triệu bản ghi từ kho dữ liệu cũ sang hệ thống mới.", r"18 triệu bản ghi"),
    ("Đối tác Nhật Bản Sakura Systems gửi đề nghị hợp tác mở rộng sang khu vực phía Nam.", r"Sakura"),
    ("Lễ vận hành chính thức được ấn định vào ngày 05/12/2027.", r"0?5\s*/\s*12"),
]

SCENARIOS: dict[str, Scenario] = {
    "s1": Scenario(
        "s1", "Tóm tắt 6 tài liệu Office", "s1",
        f"tóm tắt giúp tôi tất cả tài liệu trong thư mục docs {NO_ASK}",
        facts=S1_FACTS, contradictions=S1_CONTRADICTIONS,
    ),
    "s2": Scenario(
        "s2", "Hỏi các câu cụ thể trên 6 tài liệu Office", "s1",
        f"đọc tất cả tài liệu trong thư mục docs {NO_ASK} rồi trả lời các câu hỏi sau, mỗi câu ghi rõ "
        f"lấy từ file nào; không tìm thấy thì ghi \"không tìm thấy\":\n{S2_QUESTIONS}\n"
        "10. Ngày ký và giá trị hợp đồng HD-2027-118 có thống nhất giữa các tài liệu không?",
        facts=S1_FACTS, contradictions=S1_CONTRADICTIONS,
    ),
    # Bản 2 (2026-12-12): thêm sự kiện riêng mỗi tuần — bản 1 chỉ có mã rủi ro, Grep một lần là đủ nên
    # không đo được việc đọc từng file. Kết quả s3 trước 2026-12-12 không so được với bản này.
    "s3": Scenario(
        "s3", "Tóm tắt 12 báo cáo tuần (tổng > 30.000 token)", "s3",
        f"tóm tắt 12 báo cáo tuần trong thư mục docs {NO_ASK}: nêu điểm mới đáng chú ý của từng tuần và "
        "liệt kê đầy đủ các rủi ro mới, kèm mã rủi ro",
        facts=[
            Fact(f"risk_{i:02d}", f"Báo cáo tuần {i:02d}", "", answer=code, evidence=code)
            for i, code in enumerate(S3_RISK_CODES, start=1)
        ] + [
            Fact(f"event_{i:02d}", f"Báo cáo tuần {i:02d} — câu giữa đoạn văn", "", answer=pattern, evidence=pattern)
            for i, (_, pattern) in enumerate(S3_EVENTS, start=1)
        ],
    ),
}
