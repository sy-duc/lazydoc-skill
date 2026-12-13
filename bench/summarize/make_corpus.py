"""Sinh bộ tài liệu cho thử nghiệm so sánh (xem ``scenarios.py``).

Chạy từ gốc repo bằng venv dev:

    .venv/Scripts/python.exe bench/summarize/make_corpus.py

Kết quả ở ``bench/summarize/corpus/`` (``s1/`` 6 file Office có cài dữ kiện, ``s3/`` 12 báo cáo tuần).
Sinh lại cho cùng kết quả (seed cố định). Biểu đồ và SmartArt của file Word lấy từ file mẫu thật
``tests/fixtures/word/sample-generated.docx`` (Word tạo) rồi thay số liệu/chữ, để giống file người dùng.
"""

from __future__ import annotations

import csv
import io
import random
import shutil
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import docx
import openpyxl
from lxml import etree
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(BENCH_DIR))

from scenarios import S3_EVENTS, S3_RISK_CODES  # noqa: E402
from tests.readers.docx_factory import add_footnote_reference, add_footnotes_part, add_textbox  # noqa: E402

CORPUS_DIR = BENCH_DIR / "corpus"
WORD_SAMPLE = REPO_ROOT / "tests" / "fixtures" / "word" / "sample-generated.docx"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"

# Doanh thu (tỷ đồng) theo vùng — chỉ nằm trong dữ liệu biểu đồ Word
CHART_QUARTERS = ["Q1/2027", "Q2/2027", "Q3/2027", "Q4/2027"]
CHART_SERIES = [
    ("Miền Bắc", [5.12, 5.40, 6.03, 6.21]),
    ("Miền Trung", [2.31, 2.48, 2.90, 3.05]),
    ("Miền Nam", [6.44, 6.97, 7.85, 8.12]),
]
SMARTART_STEPS = {
    "Step 1": "Tiếp nhận yêu cầu",
    "Step 2": "Hội đồng Thẩm định HT-K7 đánh giá",
    "Step 3": "Ban chỉ đạo phê duyệt",
}

SUBJECTS = [
    "Nhóm hạ tầng", "Nhóm phát triển phần mềm", "Nhóm kiểm thử", "Bộ phận vận hành",
    "Nhóm phân tích nghiệp vụ", "Đội hỗ trợ người dùng", "Nhóm bảo mật", "Nhóm dữ liệu",
]
ACTIONS = [
    "đã hoàn thành", "đang tiếp tục triển khai", "đã rà soát lại", "đã cập nhật",
    "đã phối hợp với khách hàng để làm rõ yêu cầu về", "đã chuẩn bị tài liệu cho", "đã tối ưu",
    "đã kiểm tra lại", "đã trình bày phương án cho",
]
OBJECTS = [
    "cấu hình cụm máy chủ ứng dụng", "luồng đăng nhập một lần", "báo cáo tổng hợp theo tháng",
    "quy trình sao lưu dữ liệu định kỳ", "giao diện quản trị danh mục", "kịch bản kiểm thử hồi quy",
    "tài liệu hướng dẫn sử dụng", "cơ chế phân quyền theo vai trò", "bộ chỉ số giám sát hệ thống",
    "module đồng bộ dữ liệu với hệ thống cũ", "cổng tiếp nhận hồ sơ trực tuyến",
    "chức năng tìm kiếm toàn văn", "kho lưu trữ tài liệu số", "quy trình xử lý sự cố",
]
TAILS = [
    "theo đúng kế hoạch đề ra.", "và đang chờ xác nhận từ phía khách hàng.",
    "sau khi nhận phản hồi từ buổi họp tuần trước.", "nhằm giảm thời gian xử lý cho người dùng cuối.",
    "và ghi nhận kết quả vào hệ thống quản lý công việc.", "với sự tham gia của đại diện các phòng ban.",
    "để chuẩn bị cho đợt kiểm thử chấp nhận sắp tới.", "trong khuôn khổ phạm vi đã thống nhất.",
]

S3_RISKS = [
    "nhà cung cấp thiết bị mạng có thể giao hàng chậm do thiếu linh kiện",
    "dữ liệu khách hàng cũ có nhiều bản ghi trùng lặp, chưa có quy tắc gộp",
    "hai kỹ sư chủ chốt của nhóm dữ liệu sắp nghỉ phép dài ngày cùng lúc",
    "chứng thư số của cổng thanh toán hết hạn trước ngày nghiệm thu",
    "khách hàng chưa chốt mẫu báo cáo, có nguy cơ phải làm lại giao diện",
    "giấy phép phần mềm cơ sở dữ liệu chưa được gia hạn cho môi trường thử nghiệm",
    "đường truyền giữa hai trung tâm dữ liệu không ổn định vào giờ cao điểm",
    "yêu cầu bảo mật mới của khách hàng làm tăng khối lượng kiểm thử xâm nhập",
    "hệ thống cũ không có API, phải trích xuất dữ liệu thủ công",
    "người dùng thí điểm phản hồi giao diện khó dùng trên thiết bị di động",
    "thay đổi quy định lưu trữ hồ sơ điện tử có hiệu lực giữa kỳ dự án",
    "ngân sách đào tạo bị cắt giảm, thiếu kinh phí cho đợt đào tạo thứ hai",
]


def _sentence(rng: random.Random) -> str:
    return f"{rng.choice(SUBJECTS)} {rng.choice(ACTIONS)} {rng.choice(OBJECTS)} {rng.choice(TAILS)}"


def _paragraph(rng: random.Random, sentences: int = 4) -> str:
    return " ".join(_sentence(rng) for _ in range(sentences))


def _append_element(document: docx.document.Document, element: etree._Element) -> None:
    """Chèn phần tử XML vào cuối thân tài liệu (trước ``sectPr``)."""
    document.element.body.sectPr.addprevious(element)


def _rewrite_zip(path: Path, edits: dict[str, Callable[[bytes], bytes]]) -> None:
    """Sửa một số part trong file zip (docx/xlsx/pptx) và ghi lại."""
    with zipfile.ZipFile(path) as zf:
        items = {name: zf.read(name) for name in zf.namelist()}
    for name, edit in edits.items():
        items[name] = edit(items[name])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items.items():
            zf.writestr(name, data)


def _edit_chart(data: bytes) -> bytes:
    """Thay tên series, danh mục, giá trị trong cache của biểu đồ Word."""
    root = etree.fromstring(data)
    ns = {"c": C_NS}
    for ser, (name, values) in zip(root.iter(f"{{{C_NS}}}ser"), CHART_SERIES):
        ser.find("c:tx//c:v", ns).text = name
        for pt, category in zip(ser.findall("c:cat//c:pt", ns), CHART_QUARTERS):
            pt.find("c:v", ns).text = category
        for pt, value in zip(ser.findall("c:val//c:pt", ns), values):
            pt.find("c:v", ns).text = str(value)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _edit_embedded_workbook(data: bytes) -> bytes:
    """Đồng bộ workbook nhúng của biểu đồ với cache (mở biểu đồ trong Word thấy cùng số liệu)."""
    workbook = openpyxl.load_workbook(io.BytesIO(data))
    sheet = workbook.active
    for col, (name, values) in enumerate(CHART_SERIES, start=2):
        sheet.cell(1, col, name)
        for row, value in enumerate(values, start=2):
            sheet.cell(row, col, value)
    for row, category in enumerate(CHART_QUARTERS, start=2):
        sheet.cell(row, 1, category)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _replace_text(mapping: dict[str, str]) -> Callable[[bytes], bytes]:
    def edit(data: bytes) -> bytes:
        text = data.decode("utf-8")
        for old, new in mapping.items():
            text = text.replace(f">{old}<", f">{new}<")
        return text.encode("utf-8")

    return edit


def build_progress_report(path: Path) -> None:
    """Báo cáo tiến độ (Word): biểu đồ, SmartArt, textbox, footnote + ngày ký 03/03/2027."""
    rng = random.Random(11)
    d = docx.Document(str(WORD_SAMPLE))
    body = d.element.body
    elements = list(body)
    chart_p, smartart_p = elements[1], elements[2]
    for element in elements:
        if element is not body.sectPr:
            body.remove(element)
    # Đoạn SmartArt của file mẫu còn kèm textbox vẽ tay "Step 1/Step 2" → bỏ, chỉ giữ SmartArt
    for run in list(smartart_p):
        xml = etree.tostring(run).decode("utf-8")
        if "txbx" in xml and "relIds" not in xml:
            smartart_p.remove(run)

    d.add_heading("Báo cáo tiến độ dự án Nền tảng Số — Quý 3/2027", 0)
    d.add_paragraph(
        "Báo cáo tổng hợp tình hình triển khai dự án Nền tảng Số trong quý 3/2027, gồm kết quả kinh "
        "doanh theo vùng, quy trình quản lý thay đổi và tình hình tài chính của hợp đồng triển khai."
    )
    p = d.add_paragraph("Thông tin liên hệ chính của dự án được ghi trong khung bên cạnh.")
    add_textbox(p, ["Người phụ trách dự án: Lương Ngọc Diệp", "Điện thoại nội bộ: 4417"])

    d.add_heading("1. Doanh thu theo vùng", 1)
    d.add_paragraph("Biểu đồ dưới đây thể hiện doanh thu (tỷ đồng) của ba vùng theo từng quý năm 2027.")
    _append_element(d, chart_p)
    d.add_paragraph(
        "Doanh thu tăng đều qua các quý ở cả ba vùng; vùng dẫn đầu giữ vị trí trong suốt năm. Vùng "
        "có quy mô nhỏ nhất cần thêm chương trình kích cầu trong năm tới."
    )
    d.add_paragraph(_paragraph(rng, 5))

    d.add_heading("2. Quy trình phê duyệt thay đổi", 1)
    d.add_paragraph("Mọi yêu cầu thay đổi phạm vi phải đi qua quy trình ba bước như sơ đồ sau.")
    _append_element(d, smartart_p)
    d.add_paragraph(_paragraph(rng, 4))

    d.add_heading("3. Tài chính và hợp đồng", 1)
    p = d.add_paragraph(
        "Hợp đồng triển khai HD-2027-118 được ký ngày 03/03/2027, thời gian thực hiện 18 tháng. Ngân "
        "sách được kiểm soát theo kế hoạch, có trích lập quỹ dự phòng rủi ro"
    )
    add_footnote_reference(p, 1)
    p.add_run(".")
    d.add_paragraph(_paragraph(rng, 4))

    d.add_heading("4. Kiến nghị", 1)
    for text in (
        "Đẩy nhanh việc chuẩn hóa dữ liệu trước khi mở rộng người dùng.",
        "Tổ chức đánh giá giữa kỳ với khách hàng vào đầu quý 4.",
        "Bổ sung nhân sự kiểm thử cho giai đoạn 2.",
    ):
        # File mẫu Word không có style "List Bullet"
        d.add_paragraph(f"– {text}")
    d.save(str(path))
    add_footnotes_part(path, {
        1: "Quỹ dự phòng rủi ro được duyệt là 312 triệu đồng, chỉ giải ngân khi có quyết định của Ban chỉ đạo.",
    })
    _rewrite_zip(path, {
        "word/charts/chart1.xml": _edit_chart,
        "word/embeddings/Microsoft_Excel_Worksheet.xlsx": _edit_embedded_workbook,
        "word/diagrams/data1.xml": _replace_text(SMARTART_STEPS),
        "word/diagrams/drawing1.xml": _replace_text(SMARTART_STEPS),
        "word/header1.xml": _replace_text({"Header": "Dự án Nền tảng Số — Tài liệu nội bộ"}),
        "word/footer1.xml": _replace_text({"Footer": "Ban Quản lý dự án"}),
    })


def _architecture_png() -> bytes:
    """Ảnh sơ đồ kiến trúc có chữ — mã dự án chỉ có trong ảnh."""
    image = Image.new("RGB", (1200, 520), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
        small = ImageFont.truetype("arial.ttf", 28)
    except OSError:
        font = ImageFont.load_default(size=34)
        small = ImageFont.load_default(size=28)
    draw.text((40, 30), "SƠ ĐỒ KIẾN TRÚC HỆ THỐNG", fill="black", font=font)
    for i, label in enumerate(("Cổng web", "Dịch vụ API", "Cơ sở dữ liệu")):
        x = 60 + i * 380
        draw.rectangle((x, 140, x + 300, 260), outline="navy", width=4)
        draw.text((x + 30, 180), label, fill="navy", font=small)
        if i < 2:
            draw.line((x + 300, 200, x + 380, 200), fill="black", width=4)
    draw.text((60, 330), "Mã dự án nội bộ: PX-2290", fill="darkred", font=font)
    draw.text((60, 400), "Máy chủ chính: SRV-HN-04 · Dự phòng: SRV-HCM-02", fill="black", font=small)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _bullets(slide, lines: list[str]) -> None:
    frame = slide.placeholders[1].text_frame
    frame.text = lines[0]
    for line in lines[1:]:
        frame.add_paragraph().text = line


def build_deployment_plan(path: Path) -> None:
    """Kế hoạch triển khai (PowerPoint): notes, biểu đồ, ảnh có chữ + giá trị hợp đồng 21,4 tỷ."""
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "Kế hoạch triển khai dự án Nền tảng Số"
    slide.placeholders[1].text = "Ban Quản lý dự án — 2027"

    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Phạm vi và hợp đồng"
    _bullets(slide, [
        "Hợp đồng triển khai HD-2027-118",
        "Giá trị hợp đồng: 21,4 tỷ đồng",
        "Thời gian thực hiện: 18 tháng",
        "Ba hạng mục: Hạ tầng, Phần mềm, Đào tạo",
    ])

    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Các mốc bàn giao"
    _bullets(slide, [
        "Giai đoạn 1: Hạ tầng và tích hợp",
        "Giai đoạn 2: Mở rộng người dùng",
        "Giai đoạn 3: Đào tạo và chuyển giao",
    ])
    slide.notes_slide.notes_text_frame.text = (
        "Nhắc khán giả: hạn chót bàn giao giai đoạn 1 là 28/09/2027 — không được lùi vì gắn với điều "
        "khoản phạt chậm tiến độ."
    )

    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Tiến độ theo hạng mục"
    chart_data = CategoryChartData()
    chart_data.categories = ["Hạ tầng", "Phần mềm", "Đào tạo"]
    chart_data.add_series("Tỉ lệ hoàn thành (%)", (63, 41, 18))
    slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.6), Inches(8), Inches(5), chart_data
    )

    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Sơ đồ kiến trúc"
    slide.shapes.add_picture(io.BytesIO(_architecture_png()), Inches(0.8), Inches(1.8), width=Inches(8.4))

    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Thảo luận"
    _bullets(slide, ["Nguồn lực cho giai đoạn 2", "Phương án đào tạo người dùng cuối"])
    prs.save(str(path))


def build_contract_list(path: Path) -> None:
    """Danh sách hợp đồng (Excel): ngày ký 17/03/2027 + 1600 hợp đồng con, hàng 1497 bị hủy."""
    rng = random.Random(23)
    workbook = openpyxl.Workbook()
    info = workbook.active
    info.title = "Thông tin chung"
    info["A1"] = "Thông tin hợp đồng chính"
    info.merge_cells("A1:B1")
    for row in (
        ("Mã hợp đồng", "HD-2027-118"),
        ("Ngày ký", "17/03/2027"),
        ("Chủ đầu tư", "Công ty CP Hạ tầng Số Delta"),
        ("Thời gian thực hiện", "18 tháng"),
    ):
        info.append(row)

    sheet = workbook.create_sheet("Hợp đồng con")
    sheet.append(["STT", "Mã HĐ", "Đối tác", "Giá trị (triệu đồng)", "Trạng thái"])
    partners = [
        "Công ty An Phát", "Công ty Minh Long", "Công ty Sao Việt", "Công ty Đông Á", "Công ty Phú Gia",
        "Công ty Bình Minh", "Công ty Trường Sơn", "Công ty Kim Ngân", "Công ty Thái Hòa", "Công ty Hưng Thịnh",
    ]
    statuses = ["Đang thực hiện", "Hoàn thành", "Tạm dừng"]
    for i in range(1, 1601):
        status = "Hủy do khiếu nại" if i == 1497 else rng.choice(statuses)
        sheet.append([i, f"HD-2026-{i:04d}", rng.choice(partners), rng.randint(50, 2000), status])
    workbook.save(str(path))


def build_kickoff_minutes(path: Path) -> None:
    """Biên bản họp khởi động (Word, chữ thường): giá trị hợp đồng 18,6 tỷ."""
    rng = random.Random(37)
    d = docx.Document()
    d.add_heading("Biên bản họp khởi động dự án Nền tảng Số", 0)
    d.add_paragraph("Thời gian: 10/03/2027. Địa điểm: phòng họp tầng 5, trụ sở chủ đầu tư.")
    d.add_paragraph(
        "Thành phần: đại diện chủ đầu tư, đại diện Ban Quản lý dự án, đại diện nhà thầu và tư vấn giám sát."
    )
    d.add_heading("1. Nội dung thống nhất", 1)
    d.add_paragraph(
        "Giá trị hợp đồng HD-2027-118 được chốt ở mức 18,6 tỷ đồng (đã gồm VAT). Các bên thống nhất "
        "phạm vi gồm ba hạng mục: hạ tầng, phần mềm và đào tạo."
    )
    d.add_paragraph(_paragraph(rng, 5))
    d.add_heading("2. Phân công", 1)
    for text in (
        "Chủ đầu tư cung cấp dữ liệu hệ thống cũ trước ngày 31/03/2027.",
        "Nhà thầu nộp kế hoạch chi tiết trong hai tuần.",
        "Tư vấn giám sát lập lịch kiểm tra hằng tháng.",
    ):
        d.add_paragraph(text, style="List Number")
    d.add_heading("3. Ý kiến khác", 1)
    d.add_paragraph(_paragraph(rng, 4))
    d.save(str(path))


def build_contractors_csv(path: Path) -> None:
    """Danh sách nhà thầu (CSV — đối chứng, đọc trực tiếp được)."""
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Vai trò", "Tên công ty", "Hạng mục", "Đầu mối"])
        writer.writerow(["Nhà thầu chính", "Công ty TNHH Hòa Bình Xanh", "Toàn bộ", "Phòng Dự án"])
        writer.writerow(["Thầu phụ", "Công ty Mạng Lưới Việt", "Hạ tầng mạng", "Phòng Kỹ thuật"])
        writer.writerow(["Thầu phụ", "Trung tâm Đào tạo Tri Thức", "Đào tạo", "Phòng Đào tạo"])
        writer.writerow(["Tư vấn giám sát", "Công ty Tư vấn Chính Xác", "Giám sát", "Văn phòng tư vấn"])


def build_operations_guide(path: Path) -> None:
    """Hướng dẫn vận hành (Word, chữ thường) — tài liệu gây nhiễu, không có dữ kiện cài."""
    rng = random.Random(41)
    d = docx.Document()
    d.add_heading("Hướng dẫn vận hành hệ thống", 0)
    for i, title in enumerate(("Khởi động hệ thống", "Sao lưu và phục hồi", "Xử lý sự cố thường gặp"), 1):
        d.add_heading(f"{i}. {title}", 1)
        for _ in range(3):
            d.add_paragraph(_paragraph(rng, 4))
    d.save(str(path))


def _paragraph_with(rng: random.Random, sentence: str, sentences: int = 5) -> str:
    """Đoạn văn thường có chèn ``sentence`` ở giữa (không đứng riêng một đoạn)."""
    parts = [_sentence(rng) for _ in range(sentences)]
    parts.insert(sentences // 2, sentence)
    return " ".join(parts)


def build_weekly_report(path: Path, week: int, risk_code: str, risk: str, event: str) -> None:
    """Báo cáo tuần (Word, ~10.000 ký tự) — rủi ro mới nằm giữa mục 3; sự kiện riêng chèn giữa một đoạn
    văn của mục 2 (tuần lẻ) hoặc mục 5 (tuần chẵn)."""
    rng = random.Random(100 + week)
    event_section, event_paragraph = (2, 3) if week % 2 else (5, 2)
    d = docx.Document()
    d.add_heading(f"Báo cáo tuần {week:02d} — Dự án Nền tảng Số", 0)
    d.add_paragraph(f"Kỳ báo cáo: tuần {week:02d} năm 2027. Người lập: thư ký dự án.")
    d.add_heading("1. Công việc đã hoàn thành", 1)
    for _ in range(14):
        d.add_paragraph(_sentence(rng), style="List Bullet")
    d.add_heading("2. Kết quả chi tiết", 1)
    for i in range(6):
        hit = event_section == 2 and i == event_paragraph
        d.add_paragraph(_paragraph_with(rng, event) if hit else _paragraph(rng, 5))
    d.add_heading("3. Vấn đề phát sinh", 1)
    d.add_paragraph(_paragraph(rng, 4))
    d.add_paragraph(
        f"Rủi ro mới {risk_code}: {risk}. Mức độ: cao. Biện pháp: báo cáo Ban chỉ đạo và theo dõi hằng tuần."
    )
    d.add_paragraph(_paragraph(rng, 4))
    d.add_heading("4. Kế hoạch tuần tới", 1)
    for _ in range(10):
        d.add_paragraph(_sentence(rng), style="List Bullet")
    d.add_heading("5. Ghi chú", 1)
    for i in range(5):
        hit = event_section == 5 and i == event_paragraph
        d.add_paragraph(_paragraph_with(rng, event) if hit else _paragraph(rng, 5))
    d.save(str(path))


def main() -> None:
    """Sinh lại toàn bộ bộ tài liệu."""
    if CORPUS_DIR.exists():
        shutil.rmtree(CORPUS_DIR)
    s1 = CORPUS_DIR / "s1"
    s3 = CORPUS_DIR / "s3"
    s1.mkdir(parents=True)
    s3.mkdir(parents=True)
    build_progress_report(s1 / "bao-cao-tien-do-Q3.docx")
    build_deployment_plan(s1 / "ke-hoach-trien-khai.pptx")
    build_contract_list(s1 / "danh-sach-hop-dong.xlsx")
    build_kickoff_minutes(s1 / "bien-ban-hop-khoi-dong.docx")
    build_contractors_csv(s1 / "nha-thau.csv")
    build_operations_guide(s1 / "huong-dan-van-hanh.docx")
    for week, (code, risk, (event, _)) in enumerate(zip(S3_RISK_CODES, S3_RISKS, S3_EVENTS), start=1):
        build_weekly_report(s3 / f"bao-cao-tuan-{week:02d}.docx", week, code, risk, event)
    for path in sorted(CORPUS_DIR.rglob("*.*")):
        print(f"{path.relative_to(CORPUS_DIR)}  {path.stat().st_size:,} B")


if __name__ == "__main__":
    main()
