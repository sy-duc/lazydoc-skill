"""Test hồi quy trên file Word do người dùng tạo bằng Microsoft Word (không sinh bằng code).

File thật chứa cấu trúc mà code khó sinh giống: biểu đồ, SmartArt, textbox vẽ tay, công thức, comment,
header/footer. Bỏ qua nếu file không có trong máy.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("docx")

from lazydoc_core.markdown import render_markdown  # noqa: E402
from lazydoc_core.model import ChartData, ChartSeries, ListItem, Paragraph, ShapeText  # noqa: E402
from lazydoc_core.readers import get_reader  # noqa: E402
from lazydoc_core.readers.base import AssetStore, ReadResult  # noqa: E402
from lazydoc_core.readers.docx_reader import _reading_order  # noqa: E402

WORD_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "word" / "sample-generated.docx"


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> ReadResult:
    if not WORD_SAMPLE.exists():
        pytest.skip("Chưa có file Word mẫu tạo bằng Word")
    assets = AssetStore(tmp_path_factory.mktemp("real") / "assets", "x.assets")
    return get_reader(WORD_SAMPLE).read(WORD_SAMPLE, assets)


def _blocks(result: ReadResult) -> list:
    return result.document.sections[0].blocks


def test_empty_toc_skipped(sample: ReadResult) -> None:
    text = render_markdown(sample.document).text
    assert "table of contents" not in text.lower()


def test_textboxes_merged_in_reading_order(sample: ReadResult) -> None:
    shapes = [b for b in _blocks(sample) if isinstance(b, ShapeText) and b.label is None]
    assert [s.texts for s in shapes] == [["Step 1", "Step 2"]]


def test_equation_linearized(sample: ReadResult) -> None:
    texts = [b.plain_text for b in _blocks(sample) if isinstance(b, Paragraph)]
    assert "x=(-b±√(b^2-4ac))/(2a)" in texts


def test_chart_data_from_cache(sample: ReadResult) -> None:
    chart = next(b for b in _blocks(sample) if isinstance(b, ChartData))
    assert chart.chart_type == "column"
    assert chart.categories == ["Category 1", "Category 2", "Category 3", "Category 4"]
    assert [s.name for s in chart.series] == ["Series 1", "Series 2", "Series 3"]
    assert chart.series[0] == ChartSeries("Series 1", ["4.3", "2.5", "3.5", "4.5"])


def test_smartart_nodes(sample: ReadResult) -> None:
    smartart = next(b for b in _blocks(sample) if isinstance(b, ShapeText) and b.label == "SmartArt")
    assert smartart.texts == ["Step 1", "Step 2", "Step 3"]
    assert smartart.levels == [0, 0, 0]
    assert not any("SmartArt" in w or "biểu đồ" in w for w in sample.warnings)


def test_bullets_and_hyperlink(sample: ReadResult) -> None:
    items = [(b.runs[0].text, b.ordered) for b in _blocks(sample) if isinstance(b, ListItem)]
    assert items == [("Test 1", False), ("Test 2", False), ("Test 3", False)]
    link = next(b for b in _blocks(sample) if isinstance(b, Paragraph) and b.plain_text == "Link")
    assert link.runs[0].link == "https://www.google.com/"


def test_comments_header_footer_excluded(sample: ReadResult) -> None:
    text = render_markdown(sample.document).text
    for excluded in ("Header", "Footer"):
        assert excluded not in text
    assert "\ntest\n" not in text  # nội dung comment


def test_reading_order_rows_and_unpositioned() -> None:
    shapes = [
        (1000, 900, 0, ["phải hàng 1"]),
        (None, None, 1, ["inline"]),
        (500_000, 0, 2, ["hàng 2"]),
        (1200, 100, 3, ["trái hàng 1"]),
    ]
    assert [s[3][0] for s in _reading_order(shapes)] == ["trái hàng 1", "phải hàng 1", "hàng 2", "inline"]
