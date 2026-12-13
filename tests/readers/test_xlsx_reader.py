"""Test XlsxReader: file sinh bằng openpyxl + file Excel thật do người dùng tạo."""

from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from lazydoc_core.markdown import render_markdown  # noqa: E402
from lazydoc_core.model import CellRange, ChartData, ChartSeries, Comment, Image, ShapeText, Table  # noqa: E402
from lazydoc_core.readers import ReadOptions, get_reader  # noqa: E402
from lazydoc_core.readers.base import AssetStore, ReadResult  # noqa: E402
from tests.readers.docx_factory import png_bytes  # noqa: E402

EXCEL_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "excel" / "sample.xlsx"


def build_workbook(path: Path) -> Path:
    """Workbook phủ các trường hợp: định dạng số/ngày, ô gộp, 2 vùng dữ liệu, công thức, sheet ẩn, ảnh."""
    from openpyxl.drawing.image import Image as XLImage

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Doanh thu"
    ws.append(["Khu vực", "Quý", "Doanh thu", "Tăng trưởng", "Ngày chốt"])
    ws.append(["Miền Bắc", "Q1", 1234567.891, 0.1234, dt.datetime(2026, 3, 31)])
    ws.append([None, "Q2", 2000000, 0.05, dt.datetime(2026, 6, 30)])
    ws.merge_cells("A2:A3")
    ws["A2"].value = "Miền Bắc"
    for row in (2, 3):
        ws.cell(row, 3).number_format = "#,##0"
        ws.cell(row, 4).number_format = "0.00%"
        ws.cell(row, 5).number_format = "dd/mm/yyyy"
    ws["C4"] = "=SUM(C2:C3)"
    ws["H10"] = "Ghi chú riêng"
    ws["H11"] = "Không thuộc bảng chính"
    image = XLImage(io.BytesIO(png_bytes()))
    ws.add_image(image, "J2")

    # openpyxl chỉ ghi tham chiếu ô, không ghi cache số liệu → reader phải tự lấy giá trị từ ô
    from openpyxl.chart import BarChart, Reference

    chart = BarChart()
    chart.title = "Doanh thu theo quý"
    chart.add_data(Reference(ws, min_col=3, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=2, min_row=2, max_row=3))
    ws.add_chart(chart, "A20")

    hidden = wb.create_sheet("Ẩn")
    hidden["A1"] = "bí mật"
    hidden.sheet_state = "hidden"

    big = wb.create_sheet("Lớn")
    for r in range(1, 51):
        big.append([f"dòng {r}", r])
    wb.create_sheet("Trống")
    wb.save(path)
    return path


def _read(path: Path, tmp_path: Path, max_rows: int | None = 2000) -> ReadResult:
    return get_reader(path).read(path, AssetStore(tmp_path / "assets", "x.assets"), ReadOptions(max_rows))


@pytest.fixture()
def generated(tmp_path: Path) -> ReadResult:
    return _read(build_workbook(tmp_path / "Báo cáo.xlsx"), tmp_path, max_rows=10)


def _section(result: ReadResult, title: str):
    return next(s for s in result.document.sections if s.title == title)


def test_sections_skip_hidden_sheet(generated: ReadResult) -> None:
    assert [s.title for s in generated.document.sections] == ["Doanh thu", "Lớn", "Trống"]
    assert generated.document.metadata["hidden_sheets"] == ["Ẩn"]
    assert any("sheet ẩn" in w for w in generated.warnings)


def test_main_table_formats_merges_and_uncached_formula(generated: ReadResult) -> None:
    blocks = _section(generated, "Doanh thu").blocks
    table = blocks[0]
    assert isinstance(table, Table) and table.has_header
    assert table.rows[0] == ["Khu vực", "Quý", "Doanh thu", "Tăng trưởng", "Ngày chốt"]
    assert table.rows[1] == ["Miền Bắc", "Q1", "1,234,568", "12.34%", "2026-03-31"]
    assert table.rows[2] == ["", "Q2", "2,000,000", "5.00%", "2026-06-30"]
    assert table.rows[3] == ["", "", "=SUM(C2:C3)", "", ""]
    assert CellRange(1, 0, 2, 0) in table.merges
    assert any("công thức chưa có giá trị" in w for w in generated.warnings)


def test_separate_region_and_image_in_position_order(generated: ReadResult) -> None:
    blocks = _section(generated, "Doanh thu").blocks
    kinds = [type(b).__name__ for b in blocks]
    # Bảng chính (hàng 1) → ảnh neo ở J2 (hàng 2) → bảng phụ H10 (hàng 10) → biểu đồ A20
    assert kinds == ["Table", "Image", "Table", "ChartData"]
    assert isinstance(blocks[1], Image) and blocks[1].path == "x.assets/image001.png"
    side = blocks[2]
    assert isinstance(side, Table)
    assert side.rows == [["Ghi chú riêng"], ["Không thuộc bảng chính"]]


def test_chart_without_cache_resolved_from_cells(generated: ReadResult) -> None:
    chart = next(b for b in _section(generated, "Doanh thu").blocks if isinstance(b, ChartData))
    assert chart.title == "Doanh thu theo quý"
    assert chart.categories == ["Q1", "Q2"]
    assert chart.series == [ChartSeries("Doanh thu", ["1,234,568", "2,000,000"])]
    assert not any("không lưu sẵn số liệu" in w for w in generated.warnings)


def test_truncation_warning_and_metadata(generated: ReadResult) -> None:
    table = _section(generated, "Lớn").blocks[0]
    assert len(table.rows) == 10
    assert generated.document.metadata["truncated_rows"] == 40
    assert any("bỏ 40 hàng" in w for w in generated.warnings)


def test_empty_sheet_marked(generated: ReadResult) -> None:
    assert _section(generated, "Trống").blocks == [Comment("sheet trống")]


def test_no_limit(tmp_path: Path) -> None:
    result = _read(build_workbook(tmp_path / "a.xlsx"), tmp_path, max_rows=None)
    assert len(_section(result, "Lớn").blocks[0].rows) == 50


# --- File Excel thật ---


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> ReadResult:
    if not EXCEL_SAMPLE.exists():
        pytest.skip("Chưa có file Excel mẫu tạo bằng Excel")
    return _read(EXCEL_SAMPLE, tmp_path_factory.mktemp("real"))


def test_real_shapes_with_connector_chain(real: ReadResult) -> None:
    blocks = _section(real, "Sheet1").blocks
    shapes = next(b for b in blocks if isinstance(b, ShapeText))
    assert shapes.texts == ["Step 1", "Step 2", "Step 3"]
    assert shapes.links == [("Step 1", "Step 2"), ("Step 2", "Step 3")]
    assert "Step 1 → Step 2 → Step 3" in render_markdown(real.document).text


def test_real_rich_text_image_and_no_header(real: ReadResult) -> None:
    blocks = _section(real, "Sheet1").blocks
    table = blocks[0]
    assert table.has_header is False and table.column_labels == ["B", "C"]
    assert ["", "Test 1 sample"] in table.rows
    assert any(isinstance(b, Image) for b in blocks)


def test_real_merged_and_second_region_around_chart(real: ReadResult) -> None:
    blocks = _section(real, "Sheet2").blocks
    assert [type(b).__name__ for b in blocks] == ["Table", "ChartData", "Table"]
    first, chart, second = blocks
    assert chart.title == "Chart"
    assert chart.categories == ["C1", "C2", "C3"]
    assert chart.series == [ChartSeries("Series 1", ["1", "2", "3"])]
    assert first.rows == [["Test", "", "Content"], ["1", "", "Check merge"]]
    assert CellRange(0, 0, 0, 1) in first.merges and CellRange(1, 0, 1, 1) in first.merges
    assert second.rows == [["C1", "C2", "C3"], ["1", "2", "3"]]


def test_report_title_row_and_full_stats(tmp_path: Path) -> None:
    """Tái hiện: tiêu đề gộp A1:D1 bị lấy làm hàng tiêu đề cột; thống kê chỉ tính phần bị cắt."""
    from lazydoc_core.markdown.table_stats import document_table_stats

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DoanhThu"
    ws["A1"] = "BÁO CÁO DOANH THU THÁNG 10"
    ws.merge_cells("A1:D1")
    ws.append([])
    ws.append(["STT", "Chi nhánh", "Loại", "Doanh thu"])
    for i in range(1, 121):
        ws.append([i, f"CN{i % 4}", "A" if i <= 60 else "B", 1000 * i])
    path = tmp_path / "report.xlsx"
    wb.save(path)

    result = _read(path, tmp_path, max_rows=30)
    table = _section(result, "DoanhThu").blocks[0]
    assert table.title == "BÁO CÁO DOANH THU THÁNG 10"
    assert table.has_header and table.rows[0] == ["STT", "Chi nhánh", "Loại", "Doanh thu"]
    stats = document_table_stats(result.document)[0]
    assert stats["title"] == "BÁO CÁO DOANH THU THÁNG 10"
    assert stats["rows"] == 120
    columns = {c["name"]: c for c in stats["columns"]}
    assert dict(columns["Loại"]["counts"]) == {"A": 60, "B": 60}
    assert columns["Doanh thu"]["sum"] == 1000 * sum(range(1, 121))
    text = render_markdown(result.document).text
    assert text.count("BÁO CÁO DOANH THU THÁNG 10") == 1


def test_chartsheet_read(tmp_path: Path) -> None:
    """Tái hiện: sheet biểu đồ riêng (chartsheet) bị bỏ qua không báo → mất số liệu biểu đồ."""
    from openpyxl.chart import BarChart, Reference

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Số liệu"
    ws.append(["Quý", "Doanh thu"])
    ws.append(["Q1", 100])
    ws.append(["Q2", 150])
    chart = BarChart()
    chart.title = "Doanh thu theo quý"
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    chartsheet = wb.create_chartsheet("Biểu đồ")
    chartsheet.add_chart(chart)
    path = tmp_path / "chart.xlsx"
    wb.save(path)

    result = _read(path, tmp_path)
    section = _section(result, "Biểu đồ")
    chart_block = next(b for b in section.blocks if isinstance(b, ChartData))
    assert chart_block.title == "Doanh thu theo quý"
    assert chart_block.series == [ChartSeries("Doanh thu", ["100", "150"])]
    assert result.document.metadata["sheets"] == 2


def test_hidden_rows_and_columns_with_data_warned(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Dữ liệu"
    for r in range(1, 6):
        ws.append([f"a{r}", r, f"cũ {r}"])
    ws.row_dimensions[3].hidden = True
    ws.row_dimensions[10].hidden = True  # hàng ẩn không có dữ liệu → không tính
    ws.column_dimensions["C"].hidden = True
    path = tmp_path / "an.xlsx"
    wb.save(path)

    result = _read(path, tmp_path)
    warning = next(w for w in result.warnings if "ẩn" in w and "Dữ liệu" in w)
    assert "1 hàng ẩn" in warning and "1 cột ẩn" in warning
    # Vẫn đưa vào markdown (không tự ý bỏ dữ liệu)
    assert ["a3", "3", "cũ 3"] in _section(result, "Dữ liệu").blocks[0].rows


def test_no_hidden_warning_for_plain_sheet(generated: ReadResult) -> None:
    assert not any("hàng ẩn" in w or "cột ẩn" in w for w in generated.warnings)
