"""Test thống kê bảng lớn (``table_stats`` trong kết quả convert).

Tái hiện lỗi đo được ở bench/summarize (2026-12-11): gặp sheet 1600 hàng, Claude tự viết script
(``python3 -c``, awk...) để đếm/cộng → bị chặn quyền, và giá trị hiếm (1 hợp đồng bị hủy) bị bỏ sót.
"""

from __future__ import annotations

from lazydoc_core.markdown.table_stats import MIN_DATA_ROWS, document_table_stats, profile_table, parse_number
from lazydoc_core.model import Document, Paragraph, Section, Table


def _contracts(n: int = 120) -> Table:
    statuses = ["Đang thực hiện", "Hoàn thành", "Tạm dừng"]
    rows = [["STT", "Mã HĐ", "Giá trị", "Trạng thái"]]
    for i in range(1, n + 1):
        status = "Hủy do khiếu nại" if i == 97 else statuses[i % 3]
        rows.append([str(i), f"HD-{i:04d}", f"{i * 10:,}", status])
    return Table(rows=rows)


def test_parse_number_handles_reader_formats() -> None:
    assert parse_number("1,234,568") == 1234568
    assert parse_number("-12.5") == -12.5
    assert parse_number("12.34%") == 12.34
    assert parse_number("1.5E+03") == 1500
    assert parse_number("HD-0001") is None
    assert parse_number("1,23") is None
    assert parse_number("") is None


def test_small_table_has_no_profile() -> None:
    assert profile_table(_contracts(MIN_DATA_ROWS - 1)) is None


def test_numeric_and_category_columns() -> None:
    profile = profile_table(_contracts())
    assert profile is not None
    assert profile["rows"] == 120
    columns = {c["name"]: c for c in profile["columns"]}

    value = columns["Giá trị"]
    assert value["type"] == "number"
    assert value["sum"] == sum(i * 10 for i in range(1, 121))
    assert (value["min"], value["max"]) == (10, 1200)

    status = columns["Trạng thái"]
    assert status["type"] == "category"
    # Đếm giá trị, nhiều → ít — giá trị hiếm ở cuối, không bị gộp mất
    assert status["counts"][-1] == ["Hủy do khiếu nại", 1]
    assert sum(count for _, count in status["counts"]) == 120

    code = columns["Mã HĐ"]
    assert code["type"] == "text"
    assert code["distinct"] == 120
    assert code["examples"] == ["HD-0001", "HD-0002", "HD-0003"]


def test_group_sums_by_category() -> None:
    profile = profile_table(_contracts())
    group = next(g for g in profile["group_sums"] if g["by"] == "Trạng thái" and g["column"] == "Giá trị")
    totals = dict(group["sums"])
    assert totals["Hủy do khiếu nại"] == 970
    assert sum(totals.values()) == sum(i * 10 for i in range(1, 121))


def test_without_header_uses_column_labels() -> None:
    rows = [[str(i), "A" if i % 2 else "B"] for i in range(MIN_DATA_ROWS + 5)]
    profile = profile_table(Table(rows=rows, has_header=False, column_labels=["B", "C"]))
    assert [c["name"] for c in profile["columns"]] == ["B", "C"]
    assert profile["rows"] == MIN_DATA_ROWS + 5


def test_empty_cells_counted_and_skipped() -> None:
    rows = [["Tên", "Số"]] + [[f"x{i}", "" if i % 4 == 0 else str(i)] for i in range(80)]
    column = profile_table(Table(rows=rows))["columns"][1]
    assert column["type"] == "number"
    assert column["empty"] == 20
    assert column["count"] == 60


def test_document_stats_name_section() -> None:
    doc = Document(
        title="x", source_name="x.xlsx", source_format="xlsx",
        sections=[
            Section(title="Thông tin", blocks=[Paragraph.from_text("a"), Table(rows=[["a", "b"], ["1", "2"]])]),
            Section(title="Hợp đồng con", blocks=[_contracts()]),
        ],
    )
    stats = document_table_stats(doc)
    assert len(stats) == 1
    assert stats[0]["section"] == "Hợp đồng con"
    assert stats[0]["rows"] == 120


# --- Dấu phân cách số: 1.500 kiểu VN là một nghìn năm trăm, không phải 1,5 ---


def _money(values: list[str], decimal_separator: str | None = None) -> Table:
    rows = [["Mã", "Số tiền"]] + [[f"M{i}", value] for i, value in enumerate(values)]
    return Table(rows=rows, decimal_separator=decimal_separator)


def test_parse_number_comma_decimal() -> None:
    assert parse_number("1.500.000", ",") == 1_500_000
    assert parse_number("1.234,5", ",") == 1234.5
    assert parse_number("12,5%", ",") == 12.5
    assert parse_number("250", ",") == 250
    assert parse_number("1.5", ",") is None  # nhóm nghìn phải đủ 3 chữ số
    assert parse_number("1,234,568", ",") is None


def test_comma_decimal_column_detected_from_unambiguous_values() -> None:
    """Tái hiện: CSV xuất từ phần mềm kế toán VN — trước đây ``1.500`` bị đọc thành 1,5."""
    values = ["1.500.000", "250.000", "12.500", "3.000"] * 15
    column = profile_table(_money(values))["columns"][1]
    assert column["type"] == "number"
    assert column["sum"] == (1_500_000 + 250_000 + 12_500 + 3_000) * 15
    assert column["min"] == 3_000


def test_ambiguous_dot_column_reports_both_readings() -> None:
    """Mọi giá trị đều đọc được theo cả hai cách (``1.500``) → không đoán, báo cả hai tổng."""
    values = [f"{i}.500" for i in range(1, 61)]
    profile = profile_table(_money(values))
    column = profile["columns"][1]
    assert column["type"] == "number_ambiguous"
    assert column["as_comma_decimal"]["sum"] == sum(i * 1000 + 500 for i in range(1, 61))
    assert column["as_dot_decimal"]["sum"] == sum(i + 0.5 for i in range(1, 61))
    assert "note" in column
    assert "sum" not in column
    assert "group_sums" not in profile


def test_known_decimal_point_is_not_ambiguous() -> None:
    """Giá trị Excel do reader định dạng luôn dùng dấu ``.`` thập phân."""
    values = [f"{i}.500" for i in range(1, 61)]
    column = profile_table(_money(values, decimal_separator="."))["columns"][1]
    assert column["type"] == "number"
    assert column["sum"] == sum(i + 0.5 for i in range(1, 61))


def test_us_thousands_column_still_detected() -> None:
    values = ["1,234,568", "99.5", "1,000"] * 20
    column = profile_table(_money(values))["columns"][1]
    assert column["type"] == "number"
    assert column["sum"] == (1_234_568 + 99.5 + 1_000) * 20


# --- Hàng bị cắt bởi --max-rows vẫn được thống kê ---


def test_omitted_rows_included_in_stats() -> None:
    """Tái hiện: X 100 hàng rồi Y 100 hàng, cắt còn 80 → thống kê cũ chỉ thấy X."""
    rows = [["Nhóm", "Giá trị"]] + [["X", "10"]] * 80
    table = Table(rows=rows, omitted_rows=[["X", "10"]] * 20 + [["Y", "10"]] * 100)
    profile = profile_table(table)
    assert profile["rows"] == 200
    assert profile["rows_in_markdown"] == 80
    group = dict(profile["columns"][0]["counts"])
    assert group == {"X": 100, "Y": 100}
    assert profile["columns"][1]["sum"] == 2000


def test_truncated_small_table_still_profiled() -> None:
    """Bảng render chỉ còn 20 hàng nhưng thực tế 200 hàng → vẫn có thống kê."""
    table = Table(rows=[["Nhóm", "Giá trị"]] + [["X", "1"]] * 20, omitted_rows=[["Y", "1"]] * 180)
    assert profile_table(table)["rows"] == 200


def test_plain_numbers_resolve_ambiguous_separator() -> None:
    # Số trơn đều < 1000 → '.' là phân cách nghìn (số ≥ 1000 luôn được nhóm)
    grouped = profile_table(_money(["500", "1.500", "250", "12.000"] * 15))["columns"][1]
    assert grouped["type"] == "number"
    assert grouped["sum"] == (500 + 1500 + 250 + 12000) * 15
    # Có số trơn ≥ 1000 → '.' không dùng để nhóm nghìn, là dấu thập phân
    decimal = profile_table(_money(["1500", "2.500"] * 30))["columns"][1]
    assert decimal["type"] == "number"
    assert decimal["sum"] == (1500 + 2.5) * 30
