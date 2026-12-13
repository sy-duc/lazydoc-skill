"""Test tách bảng từ lưới ô của sheet."""

from __future__ import annotations

from lazydoc_core.model import CellRange
from lazydoc_core.readers.sheet_tables import Cell, Merge, build_tables, column_letter


def _cells(rows: dict[tuple[int, int], object]) -> dict[tuple[int, int], Cell]:
    return {pos: Cell(str(v), is_text=isinstance(v, str)) for pos, v in rows.items()}


def test_column_letter() -> None:
    assert [column_letter(i) for i in (1, 26, 27, 28, 702, 703)] == ["A", "Z", "AA", "AB", "ZZ", "AAA"]


def test_separate_regions_become_separate_tables_in_reading_order() -> None:
    cells = _cells({
        (20, 1): "Bảng dưới", (21, 1): 5,
        (1, 1): "Tên", (1, 2): "Số", (2, 1): "a", (2, 2): 1,
        (1, 10): "Phải", (2, 10): 9,
    })
    tables, truncated = build_tables(cells, [])
    assert truncated == 0
    assert [(t.top, t.left) for t in tables] == [(1, 1), (1, 10), (20, 1)]
    assert tables[0].table.rows == [["Tên", "Số"], ["a", "1"]]


def test_one_empty_row_or_column_does_not_split_region() -> None:
    cells = _cells({(1, 1): "A", (1, 3): "B", (3, 1): 1, (3, 3): 2})
    tables, _ = build_tables(cells, [])
    assert len(tables) == 1
    # Hàng/cột trống ở giữa bị lọc bỏ
    assert tables[0].table.rows == [["A", "B"], ["1", "2"]]


def test_header_detection() -> None:
    with_header, _ = build_tables(_cells({(1, 1): "Tên", (1, 2): "Tuổi", (2, 1): "An", (2, 2): 30}), [])
    assert with_header[0].table.has_header is True
    without_header, _ = build_tables(_cells({(1, 2): 1, (1, 3): "x", (2, 2): 2, (2, 3): "y"}), [])
    table = without_header[0].table
    assert table.has_header is False
    assert table.column_labels == ["B", "C"]


def test_merges_remapped_after_dropping_empty_columns() -> None:
    cells = _cells({(1, 1): "Nhóm", (1, 4): "Ghi chú", (2, 1): "x", (2, 4): "y"})
    # A1:C1 gộp; cột B, C trống ngoài vùng gộp → vẫn giữ vì nằm trong vùng gộp có dữ liệu
    tables, _ = build_tables(cells, [Merge(1, 1, 1, 3)])
    table = tables[0].table
    assert table.rows[0] == ["Nhóm", "", "", "Ghi chú"]
    assert table.merges == [CellRange(0, 0, 0, 2)]
    assert table.has_header is True


def test_merge_with_empty_origin_ignored() -> None:
    cells = _cells({(1, 1): "a", (2, 1): "b"})
    tables, _ = build_tables(cells, [Merge(5, 5, 6, 6)])
    assert tables[0].table.merges == []


def test_truncation_counts_data_rows() -> None:
    cells = _cells({(r, 1): f"dòng {r}" for r in range(1, 11)})
    tables, truncated = build_tables(cells, [], max_rows=3)
    assert truncated == 7
    assert [row[0] for row in tables[0].table.rows] == ["dòng 1", "dòng 2", "dòng 3"]


def test_whitespace_only_cells_ignored() -> None:
    tables, _ = build_tables(_cells({(1, 1): "   ", (5, 5): "x"}), [])
    assert len(tables) == 1 and tables[0].table.rows == [["x"]]


# --- Dòng tiêu đề phía trên bảng ---


def _report(title_cells: dict[tuple[int, int], object]) -> dict[tuple[int, int], Cell]:
    rows: dict[tuple[int, int], object] = dict(title_cells)
    rows.update({(3, 1): "STT", (3, 2): "Chi nhánh", (3, 3): "Doanh thu"})
    rows.update({(r, c): v for r in range(4, 7) for c, v in ((1, r - 3), (2, f"CN{r}"), (3, r * 1000))})
    return _cells(rows)


def test_merged_title_row_becomes_table_title() -> None:
    """Tái hiện: tiêu đề gộp A1:C1 từng bị lấy làm hàng tiêu đề cột, lặp lại ở mọi cột."""
    tables, _ = build_tables(_report({(1, 1): "BÁO CÁO DOANH THU"}), [Merge(1, 1, 1, 3)])
    table = tables[0].table
    assert table.title == "BÁO CÁO DOANH THU"
    assert table.has_header is True
    assert table.rows[0] == ["STT", "Chi nhánh", "Doanh thu"]
    assert table.merges == []
    assert tables[0].top == 1


def test_several_single_cell_title_rows_joined() -> None:
    cells = _report({(1, 1): "CÔNG TY ABC", (2, 1): "Báo cáo tháng 10"})
    table = build_tables(cells, [])[0][0].table
    assert table.title == "CÔNG TY ABC — Báo cáo tháng 10"
    assert table.rows[0] == ["STT", "Chi nhánh", "Doanh thu"]


def test_numeric_single_cell_first_row_is_not_title() -> None:
    cells = _cells({(1, 1): 2026, (2, 1): "a", (2, 2): "b", (3, 1): "c", (3, 2): "d"})
    table = build_tables(cells, [])[0][0].table
    assert table.title is None
    assert table.rows[0] == ["2026", ""]


def test_single_column_table_keeps_first_row() -> None:
    table = build_tables(_cells({(1, 1): "Ghi chú", (2, 1): "x"}), [])[0][0].table
    assert table.title is None
    assert table.rows == [["Ghi chú"], ["x"]]


# --- Hàng bị cắt (--max-rows) vẫn giữ cho thống kê ---


def test_truncated_rows_kept_as_omitted_rows() -> None:
    """Tái hiện: thống kê chỉ tính trên phần còn lại sau khi cắt → mất cả nhóm Y."""
    cells = {(1, 1): Cell("Nhóm"), (1, 2): Cell("Giá trị")}
    for r in range(2, 202):
        cells[(r, 1)] = Cell("X" if r <= 101 else "Y")
        cells[(r, 2)] = Cell("10", is_text=False)
    tables, truncated = build_tables(cells, [], max_rows=80)
    table = tables[0].table
    assert truncated == 121
    assert len(table.rows) == 80
    assert len(table.omitted_rows) == 121
    assert table.omitted_rows[-1] == ["Y", "10"]


def test_omitted_rows_fill_vertical_merge_and_stay_in_table_columns() -> None:
    cells = {(1, 1): Cell("Nhóm"), (1, 2): Cell("Số"), (2, 1): Cell("A")}
    for r in range(2, 8):
        cells[(r, 2)] = Cell(str(r), is_text=False)
    cells[(6, 9)] = Cell("bảng khác")  # ngoài cột của bảng → không lẫn vào
    tables, _ = build_tables(cells, [Merge(2, 1, 7, 1)], max_rows=3)
    main = next(t.table for t in tables if t.left == 1)
    assert main.rows == [["Nhóm", "Số"], ["A", "2"], ["", "3"]]
    assert main.omitted_rows == [["A", "4"], ["A", "5"], ["A", "6"], ["A", "7"]]


def test_decimal_separator_passed_to_tables() -> None:
    tables, _ = build_tables(_cells({(1, 1): "a", (1, 2): 1}), [], decimal_separator=".")
    assert tables[0].table.decimal_separator == "."


def test_sparse_single_cells_are_not_titles() -> None:
    """Vùng ô rải rác (mỗi hàng một ô) không có hàng tiêu đề cột phía sau → không tách tiêu đề."""
    cells = _cells({(1, 2): "Ghi chú", (2, 3): "mục một", (3, 3): "mục hai"})
    table = build_tables(cells, [])[0][0].table
    assert table.title is None
    assert len(table.rows) == 3
