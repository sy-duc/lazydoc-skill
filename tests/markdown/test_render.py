"""Test renderer markdown — tập trung vào các trường hợp dễ làm vỡ cấu trúc."""

from __future__ import annotations

from lazydoc_core.markdown import render_markdown
from lazydoc_core.markdown.render import escape_inline, escape_line_start, render_runs
from lazydoc_core.model import (
    CellRange,
    ChartData,
    ChartSeries,
    Comment,
    Document,
    Heading,
    Image,
    ListItem,
    Notes,
    Paragraph,
    RawMarkdown,
    Section,
    ShapeText,
    Table,
    TextRun,
)


def _doc(*sections: Section, **metadata: object) -> Document:
    return Document(
        title="Báo cáo.docx",
        source_name="Báo cáo.docx",
        source_format="docx",
        sections=list(sections),
        metadata=dict(metadata),
    )


def _body(doc: Document) -> str:
    """Phần sau front matter và tiêu đề tài liệu."""
    text = render_markdown(doc).text
    return text.split("# Báo cáo.docx\n", 1)[1].strip("\n")


# --- Front matter & heading ---


def test_front_matter_and_title() -> None:
    text = render_markdown(_doc(pages=3, ocr_pages=[2, 3])).text
    assert text.startswith('---\nsource: "Báo cáo.docx"\nformat: "docx"\npages: 3\nocr_pages: [2, 3]\n---\n')
    assert "\n# Báo cáo.docx\n" in text
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_heading_levels_shift_by_section_title() -> None:
    untitled = Section(blocks=[Heading("Mở đầu", 1), Heading("Chi tiết", 2)])
    titled = Section(title="Sheet1", kind="sheet", blocks=[Heading("Bảng", 1)])
    body = _body(_doc(untitled, titled))
    assert "## Mở đầu" in body
    assert "### Chi tiết" in body
    assert "## Sheet1" in body
    assert "### Bảng" in body


def test_heading_level_clamped_to_six() -> None:
    body = _body(_doc(Section(title="S", blocks=[Heading("Sâu", 9)])))
    assert "###### Sâu" in body
    assert "#######" not in body


def test_outline_line_numbers_point_to_headings() -> None:
    doc = _doc(
        Section(title="Slide 1", kind="slide", blocks=[Paragraph.from_text("a")]),
        Section(title="Slide 2", kind="slide", blocks=[Heading("Con", 1)]),
    )
    result = render_markdown(doc)
    lines = result.text.split("\n")
    assert [(e.level, e.title) for e in result.outline] == [
        (1, "Báo cáo.docx"), (2, "Slide 1"), (2, "Slide 2"), (3, "Con"),
    ]
    for entry in result.outline:
        assert lines[entry.line - 1] == "#" * entry.level + " " + entry.title


def test_stats_filled() -> None:
    result = render_markdown(_doc(Section(blocks=[Paragraph.from_text("xin chào")])))
    assert result.char_count == len(result.text)
    assert result.est_tokens > 0


# --- Escape ---


def test_escape_line_start_block_markers() -> None:
    assert escape_line_start("# không phải heading") == "\\# không phải heading"
    assert escape_line_start("> trích") == "\\> trích"
    assert escape_line_start("- gạch") == "\\- gạch"
    assert escape_line_start("1. mục") == "1\\. mục"
    assert escape_line_start("---") == "\\---"
    assert escape_line_start("| cột") == "\\| cột"
    assert escape_line_start("#hashtag") == "#hashtag"
    assert escape_line_start("2026 là năm") == "2026 là năm"


def test_escape_inline_keeps_text_readable() -> None:
    assert escape_inline("5 * 3 = 15") == "5 * 3 = 15"
    assert escape_inline("*quan trọng*") == "\\*quan trọng\\*"
    assert escape_inline("biến snake_case") == "biến snake_case"
    assert escape_inline("_nghiêng_") == "\\_nghiêng\\_"
    assert escape_inline("<Tên khách hàng> và <b>") == "<Tên khách hàng> và \\<b>"
    assert escape_inline("a < b") == "a < b"
    assert escape_inline("C:\\Users") == "C:\\\\Users"


def test_paragraph_escapes_and_hard_breaks() -> None:
    body = _body(_doc(Section(blocks=[Paragraph.from_text("Dòng 1\n- không phải list\n===")])))
    assert body == "Dòng 1\\\n\\- không phải list\\\n\\==="


# --- Inline ---


def test_runs_bold_italic_link_and_whitespace() -> None:
    runs = [
        TextRun("Doanh thu "),
        TextRun("tăng mạnh ", bold=True),
        TextRun("trong "),
        TextRun("quý", italic=True),
        TextRun(" · "),
        TextRun("xem", link="https://vd.com/a b"),
    ]
    assert render_runs(runs) == "Doanh thu **tăng mạnh** trong *quý* · [xem](<https://vd.com/a b>)"


def test_adjacent_runs_same_format_merged() -> None:
    assert render_runs([TextRun("ab", bold=True), TextRun("cd", bold=True)]) == "**abcd**"


def test_bold_italic_combined() -> None:
    assert render_runs([TextRun("x", bold=True, italic=True)]) == "***x***"


# --- Bảng ---


def test_table_basic_with_pipe_and_newline() -> None:
    table = Table(rows=[["Tên", "Ghi chú"], ["A|B", "dòng 1\ndòng 2"]])
    body = _body(_doc(Section(blocks=[table])))
    assert body == (
        "| Tên | Ghi chú |\n"
        "| --- | --- |\n"
        "| A\\|B | dòng 1<br>dòng 2 |"
    )


def test_table_merged_cells_filled() -> None:
    table = Table(
        rows=[["Nhóm", "Q1", "Q2"], ["Miền Bắc", "10", "20"], ["", "30", "40"]],
        merges=[CellRange(1, 0, 2, 0)],
    )
    body = _body(_doc(Section(blocks=[table])))
    assert "| Miền Bắc | 10 | 20 |" in body
    assert "| Miền Bắc | 30 | 40 |" in body


def test_table_ragged_rows_padded_and_merge_out_of_bounds_ignored() -> None:
    table = Table(rows=[["a", "b", "c"], ["d"]], merges=[CellRange(5, 5, 6, 6)])
    body = _body(_doc(Section(blocks=[table])))
    assert "| d |  |  |" in body


def test_table_without_header_uses_column_labels() -> None:
    table = Table(rows=[["1", "2"]], has_header=False, column_labels=["A", "B"])
    body = _body(_doc(Section(blocks=[table])))
    assert body.startswith("| A | B |\n| --- | --- |\n| 1 | 2 |")


def test_empty_table_skipped() -> None:
    assert _body(_doc(Section(blocks=[Table(rows=[])]))) == ""


def test_table_title() -> None:
    body = _body(_doc(Section(blocks=[Table(rows=[["x"]], title="Bảng 1")])))
    assert body.startswith("**Bảng 1**\n\n| x |")


# --- Danh sách ---


def test_lists_nested_and_numbered() -> None:
    blocks = [
        ListItem([TextRun("Một")], ordered=True),
        ListItem([TextRun("Con a")], level=1),
        ListItem([TextRun("Con b")], level=1),
        ListItem([TextRun("Hai")], ordered=True),
        Paragraph.from_text("Hết"),
    ]
    body = _body(_doc(Section(blocks=blocks)))
    assert body == "1. Một\n    - Con a\n    - Con b\n2. Hai\n\nHết"


def test_ordered_counter_resets_after_other_block() -> None:
    blocks = [
        ListItem([TextRun("a")], ordered=True),
        Paragraph.from_text("xen giữa"),
        ListItem([TextRun("b")], ordered=True),
    ]
    assert _body(_doc(Section(blocks=blocks))) == "1. a\n\nxen giữa\n\n1. b"


# --- Ảnh, biểu đồ, shape, notes, comment ---


def test_image_path_with_spaces() -> None:
    body = _body(_doc(Section(blocks=[Image("a.assets/hình 1.png", alt="Sơ đồ [v2]")])))
    assert body == "![Sơ đồ \\[v2\\]](<a.assets/hình 1.png>)"


def test_image_with_description_blockquote() -> None:
    image = Image("a.assets/image001.png", description="Biểu đồ doanh thu tăng dần.\n\n| Q1 | Q2 |\n| --- | --- |")
    body = _body(_doc(Section(blocks=[image])))
    assert body == (
        "![](a.assets/image001.png)\n\n"
        "> **Mô tả ảnh:**\n>\n> Biểu đồ doanh thu tăng dần.\n>\n> | Q1 | Q2 |\n> | --- | --- |"
    )


def test_chart_data_rendered_as_table() -> None:
    chart = ChartData(
        chart_type="bar",
        title="Doanh thu",
        categories=["Q1", "Q2"],
        series=[ChartSeries("2025", ["10", "12"]), ChartSeries("2026", ["11"])],
        x_title="Quý",
        y_title="Tỷ đồng",
    )
    body = _body(_doc(Section(blocks=[chart])))
    assert body.startswith("**Biểu đồ (bar): Doanh thu**\n\nTrục X: Quý · Trục Y: Tỷ đồng\n\n")
    assert "| Danh mục | 2025 | 2026 |" in body
    assert "| Q2 | 12 |  |" in body


def test_chart_without_categories_uses_index() -> None:
    chart = ChartData(chart_type="line", series=[ChartSeries("s", ["1", "2"])])
    assert "| 2 | 2 |" in _body(_doc(Section(blocks=[chart])))


def test_shapes_blockquote_list() -> None:
    body = _body(_doc(Section(blocks=[ShapeText(["Bắt đầu", "Kết thúc\nhết", "  "])])))
    assert body == "> **Hình khối:**\n> - Bắt đầu\n> - Kết thúc\n>   hết"


def test_shapes_with_link_chain() -> None:
    shapes = ShapeText(["A", "B", "C"], links=[("A", "B"), ("B", "C")])
    body = _body(_doc(Section(blocks=[shapes])))
    assert body == "> **Hình khối:**\n> - A\n> - B\n> - C\n>\n> **Liên kết:** A → B → C"


def test_smartart_levels_and_label() -> None:
    shapes = ShapeText(["Kế hoạch", "Lập dự toán", "Thực hiện"], levels=[0, 1, 0], label="SmartArt")
    body = _body(_doc(Section(blocks=[shapes])))
    assert body == "> **SmartArt:**\n> - Kế hoạch\n>   - Lập dự toán\n> - Thực hiện"


def test_link_chains_branch_and_cycle() -> None:
    from lazydoc_core.markdown.render import link_chains

    # A tách nhánh sang B và C; B → D
    assert link_chains([("A", "B"), ("A", "C"), ("B", "D")]) == [["A", "B", "D"], ["A", "C"]]
    # Hai nhánh hội tụ về D rồi D → E
    assert link_chains([("B", "D"), ("C", "D"), ("D", "E")]) == [["B", "D"], ["C", "D"], ["D", "E"]]
    # Vòng khép kín vẫn được liệt kê
    assert link_chains([("X", "Y"), ("Y", "X")]) == [["X", "Y", "X"]]


def test_notes_blockquote_with_inner_blocks_not_in_outline() -> None:
    notes = Notes([Paragraph.from_text("Nói chậm"), Heading("Phụ", 1)])
    result = render_markdown(_doc(Section(title="Slide 1", blocks=[notes])))
    assert "> **Ghi chú:**\n>\n> Nói chậm\n>\n> ### Phụ" in result.text
    assert [e.title for e in result.outline] == ["Báo cáo.docx", "Slide 1"]


def test_comment_and_raw_markdown() -> None:
    blocks = [Comment("ocr: trang 7 -- độ tin cậy thấp"), RawMarkdown("| a |\n| --- |")]
    body = _body(_doc(Section(blocks=blocks)))
    assert body == "<!-- ocr: trang 7 — độ tin cậy thấp -->\n\n| a |\n| --- |"


def test_empty_blocks_do_not_add_blank_lines() -> None:
    blocks = [Paragraph.from_text("  "), Paragraph([]), Paragraph.from_text("x")]
    assert _body(_doc(Section(blocks=blocks))) == "x"


# --- Nhãn số thứ tự gốc (ListItem.label) ---


def test_numeric_label_kept_as_marker() -> None:
    """Tái hiện: mục "3." nằm sau một đoạn chen giữa từng bị đánh lại thành "1."."""
    blocks = [
        ListItem([TextRun("a")], ordered=True, label="1."),
        Paragraph.from_text("xen giữa"),
        ListItem([TextRun("b")], ordered=True, label="3."),
        ListItem([TextRun("c")], ordered=True, label="4)"),
    ]
    assert _body(_doc(Section(blocks=blocks))) == "1. a\n\nxen giữa\n\n3. b\n4) c"


def test_non_numeric_label_rendered_as_bullet_text() -> None:
    blocks = [
        ListItem([TextRun("Phạm vi")], ordered=True, label="Điều 5."),
        ListItem([TextRun("điểm a")], level=1, ordered=True, label="a)"),
        ListItem([TextRun("Tổng quan")], ordered=True, label="II."),
    ]
    body = _body(_doc(Section(blocks=blocks)))
    assert body == "- Điều 5. Phạm vi\n    - a) điểm a\n- II. Tổng quan"
