"""Test PptxReader: file sinh bằng python-pptx + file PowerPoint thật do người dùng tạo."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

pytest.importorskip("pptx")

from pptx import Presentation  # noqa: E402
from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE  # noqa: E402
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE  # noqa: E402
from pptx.oxml import parse_xml  # noqa: E402
from pptx.util import Inches  # noqa: E402

from lazydoc_core.markdown import render_markdown  # noqa: E402
from lazydoc_core.model import (  # noqa: E402
    CellRange,
    ChartData,
    ChartSeries,
    Comment,
    Image,
    ListItem,
    Notes,
    Paragraph,
    ShapeText,
    Table,
)
from lazydoc_core.readers import get_reader  # noqa: E402
from lazydoc_core.readers.base import AssetStore, ReadResult  # noqa: E402
from tests.readers.docx_factory import png_bytes  # noqa: E402

PPTX_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "powerpoint" / "sample.pptx"
A_NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def build_presentation(path: Path) -> Path:
    """Bộ slide phủ: bullet nhiều cấp, đánh số, link, notes, biểu đồ, bảng gộp, textbox, nhóm shape
    có connector, video, slide ẩn."""
    prs = Presentation()

    # Slide 1: nội dung bullet nhiều cấp + notes
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Kế hoạch Q3"
    frame = slide.placeholders[1].text_frame
    frame.text = "Mục tiêu"
    for text, level in (("Tăng doanh thu", 1), ("Miền Bắc", 2), ("Giảm chi phí", 0)):
        paragraph = frame.add_paragraph()
        paragraph.text = text
        paragraph.level = level
    numbered = frame.add_paragraph()
    numbered.text = "Bước đầu tiên"
    numbered._p.get_or_add_pPr().append(parse_xml(f'<a:buAutoNum {A_NS} type="arabicPeriod"/>'))
    plain = frame.add_paragraph()
    plain.text = "Không bullet"
    plain._p.get_or_add_pPr().append(parse_xml(f"<a:buNone {A_NS}/>"))
    link = frame.add_paragraph()
    run = link.add_run()
    run.text = "Xem báo cáo"
    run.font.bold = True
    run.hyperlink.address = "https://example.com/q3"
    slide.notes_slide.notes_text_frame.text = "Nhấn mạnh miền Bắc."

    # Slide 2: biểu đồ + bảng gộp + textbox bên phải
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Số liệu"
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("2026", (10, 12.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.5), Inches(1.5), Inches(4), Inches(3), data)
    table = slide.shapes.add_table(3, 3, Inches(0.5), Inches(5), Inches(6), Inches(1.5)).table
    for r, row in enumerate([["Khu vực", "Q1", ""], ["Bắc", "1", "2"], ["Nam", "3", "4"]]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    table.cell(0, 1).merge(table.cell(0, 2))
    textbox = slide.shapes.add_textbox(Inches(5), Inches(1.5), Inches(3), Inches(1))
    textbox.text_frame.text = "Ghi chú bên phải"

    # Slide 3: nhóm shape có connector + ảnh + video
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Quy trình"
    group = slide.shapes.add_group_shape()
    first = group.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(2), Inches(1.5), Inches(0.8))
    first.text_frame.text = "Nhận yêu cầu"
    second = group.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(3), Inches(2), Inches(1.5), Inches(0.8))
    second.text_frame.text = "Xử lý"
    arrow = group.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
    arrow.begin_connect(first, 3)
    arrow.end_connect(second, 1)
    slide.shapes.add_picture(io.BytesIO(png_bytes()), Inches(0.5), Inches(4))
    slide.shapes.add_movie(io.BytesIO(b"fake-video"), Inches(5), Inches(4), Inches(2), Inches(1.5),
                           mime_type="video/mp4", poster_frame_image=io.BytesIO(png_bytes("blue")))

    # Slide 4: ẩn
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Phụ lục"
    slide._element.set("show", "0")

    prs.save(path)
    return path


def _read(path: Path, tmp_path: Path) -> ReadResult:
    return get_reader(path).read(path, AssetStore(tmp_path / "assets", "x.assets"))


@pytest.fixture()
def generated(tmp_path: Path) -> ReadResult:
    return _read(build_presentation(tmp_path / "Thuyết trình.pptx"), tmp_path)


def _slide(result: ReadResult, number: int) -> list:
    return result.document.sections[number - 1].blocks


def test_slide_titles_and_hidden(generated: ReadResult) -> None:
    assert [s.title for s in generated.document.sections] == [
        "Slide 1: Kế hoạch Q3", "Slide 2: Số liệu", "Slide 3: Quy trình", "Slide 4: Phụ lục (ẩn)",
    ]
    assert generated.document.metadata["hidden_slides"] == [4]


def test_bullets_levels_numbering_plain_and_link(generated: ReadResult) -> None:
    blocks = _slide(generated, 1)
    items = [(b.runs[0].text, b.level, b.ordered) for b in blocks if isinstance(b, ListItem)]
    assert items == [
        ("Mục tiêu", 0, False), ("Tăng doanh thu", 1, False), ("Miền Bắc", 2, False),
        ("Giảm chi phí", 0, False), ("Bước đầu tiên", 0, True), ("Xem báo cáo", 0, False),
    ]
    assert [b.plain_text for b in blocks if isinstance(b, Paragraph)] == ["Không bullet"]
    link_run = next(b for b in blocks if isinstance(b, ListItem) and b.runs[0].text == "Xem báo cáo").runs[0]
    assert link_run.bold and link_run.link == "https://example.com/q3"


def test_notes_at_end_of_slide(generated: ReadResult) -> None:
    last = _slide(generated, 1)[-1]
    assert isinstance(last, Notes)
    assert [p.plain_text for p in last.blocks] == ["Nhấn mạnh miền Bắc."]


def test_chart_table_and_textbox_in_reading_order(generated: ReadResult) -> None:
    blocks = _slide(generated, 2)
    # Biểu đồ (trái, 1.5") và textbox (phải, 1.5") cùng hàng → trái trước; bảng ở dưới (5")
    assert [type(b).__name__ for b in blocks] == ["ChartData", "Paragraph", "Table"]
    chart, textbox, table = blocks
    assert isinstance(chart, ChartData) and chart.categories == ["Q1", "Q2"]
    assert chart.series == [ChartSeries("2026", ["10", "12.5"])]
    assert textbox.plain_text == "Ghi chú bên phải"
    assert isinstance(table, Table) and table.has_header
    assert table.rows[0] == ["Khu vực", "Q1", ""]
    assert table.merges == [CellRange(0, 1, 0, 2)]


def test_group_shapes_connector_picture_and_video(generated: ReadResult) -> None:
    blocks = _slide(generated, 3)
    shapes = next(b for b in blocks if isinstance(b, ShapeText))
    assert shapes.texts == ["Nhận yêu cầu", "Xử lý"]
    assert shapes.links == [("Nhận yêu cầu", "Xử lý")]
    assert any(isinstance(b, Image) for b in blocks)
    assert any(isinstance(b, Comment) and b.text.startswith("media:") for b in blocks)
    assert any("video" in w for w in generated.warnings)


def test_hidden_slide_without_content_marked(generated: ReadResult) -> None:
    assert _slide(generated, 4) == [Comment("slide không có nội dung")]


# --- File PowerPoint thật ---


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> ReadResult:
    if not PPTX_SAMPLE.exists():
        pytest.skip("Chưa có file PowerPoint mẫu tạo bằng PowerPoint")
    return _read(PPTX_SAMPLE, tmp_path_factory.mktemp("real"))


def test_real_title_slide_subtitle_bullets(real: ReadResult) -> None:
    assert real.document.sections[0].title == "Slide 1: Test"
    items = [b.runs[0].text for b in _slide(real, 1) if isinstance(b, ListItem)]
    assert items == ["Test 1", "Test 2"]


def test_real_table_header_merge(real: ReadResult) -> None:
    table = next(b for b in _slide(real, 2) if isinstance(b, Table))
    assert table.has_header
    assert table.rows[0] == ["Column  1", "Column 2", ""]
    assert CellRange(0, 1, 0, 2) in table.merges


def test_real_shapes_chain_and_hidden_slide(real: ReadResult) -> None:
    text = render_markdown(real.document).text
    assert "Step 1 → Step 2 → Step 3" in text
    assert "## Slide 4: Hide Slide (ẩn)" in text
    assert real.document.metadata["hidden_slides"] == [4]
