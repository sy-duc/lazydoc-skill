"""Kiểm tra output render bằng parser CommonMark thật (markdown-it-py, bật bảng GFM).

Test so chuỗi ở test_render.py chỉ chứng minh output "trông như mong đợi"; test này chứng minh
parser **hiểu đúng cấu trúc**: heading là heading, bảng là bảng, chữ đã escape không thành list/quote.
"""

from __future__ import annotations

import pytest

from lazydoc_core.markdown import render_markdown
from lazydoc_core.model import (
    CellRange,
    Document,
    Heading,
    ListItem,
    Paragraph,
    Section,
    Table,
    TextRun,
)

markdown_it = pytest.importorskip("markdown_it")


def _tokens(doc: Document) -> list:
    parser = markdown_it.MarkdownIt("commonmark").enable("table")
    text = render_markdown(doc).text
    # Bỏ front matter (markdown-it gốc không hiểu YAML front matter)
    body = text.split("\n---\n", 1)[1]
    return parser.parse(body)


def _types(tokens: list) -> list[str]:
    return [t.type for t in tokens]


def test_tricky_paragraph_stays_single_paragraph() -> None:
    text = "# không heading\n> không quote\n- không list\n1. không số\n---\n| không bảng |\n==="
    doc = Document("T", "t.docx", "docx", [Section(blocks=[Paragraph.from_text(text)])])
    types = _types(_tokens(doc))
    # Chỉ có heading tiêu đề tài liệu + đúng một đoạn văn
    assert types.count("heading_open") == 1
    assert types.count("paragraph_open") == 1
    for forbidden in ("blockquote_open", "bullet_list_open", "ordered_list_open", "hr", "table_open"):
        assert forbidden not in types


def test_emphasis_only_where_intended() -> None:
    runs = [TextRun("*sao* và _gạch_ và snake_case và 5 * 3 "), TextRun("đậm", bold=True)]
    tokens = _tokens(Document("T", "t.docx", "docx", [Section(blocks=[Paragraph(runs)])]))
    inline = [t for t in tokens if t.type == "inline"][-1]
    child_types = [c.type for c in inline.children]
    assert child_types.count("strong_open") == 1
    assert "em_open" not in child_types


def test_table_parsed_with_expected_shape() -> None:
    table = Table(
        rows=[["Nhóm", "Giá trị"], ["A|B", "1\n2"], ["", "3"]],
        merges=[CellRange(1, 0, 2, 0)],
    )
    tokens = _tokens(Document("T", "t.xlsx", "xlsx", [Section(title="Sheet1", blocks=[table])]))
    types = _types(tokens)
    assert types.count("table_open") == 1
    assert types.count("tr_open") == 3
    cells = [t.content for t in tokens if t.type == "inline"][2:]
    assert cells[:2] == ["Nhóm", "Giá trị"]
    assert cells[2] == "A|B"
    assert cells[4] == "A|B"


def test_headings_and_nested_list_structure() -> None:
    blocks = [
        Heading("Chương 1", 1),
        ListItem([TextRun("một")], ordered=True),
        ListItem([TextRun("con")], level=1),
        ListItem([TextRun("hai")], ordered=True),
    ]
    tokens = _tokens(Document("T", "t.docx", "docx", [Section(blocks=blocks)]))
    headings = [t.tag for t in tokens if t.type == "heading_open"]
    assert headings == ["h1", "h2"]
    types = _types(tokens)
    assert types.count("ordered_list_open") == 1
    assert types.count("bullet_list_open") == 1
