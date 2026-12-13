"""Test DocxReader trên file sinh bởi docx_factory."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("docx")

from lazydoc_core.model import (  # noqa: E402
    CellRange,
    Comment,
    Footnotes,
    Heading,
    Image,
    ListItem,
    Paragraph,
    ShapeText,
    Table,
)
from lazydoc_core.readers import get_reader  # noqa: E402
from lazydoc_core.readers.base import AssetStore, ReadResult  # noqa: E402
from tests.readers.docx_factory import build_rich_docx  # noqa: E402


@pytest.fixture(scope="module")
def rich(tmp_path_factory: pytest.TempPathFactory) -> tuple[ReadResult, Path]:
    root = tmp_path_factory.mktemp("docx")
    source = build_rich_docx(root / "Báo cáo.docx")
    assets_dir = root / "assets"
    result = get_reader(source).read(source, AssetStore(assets_dir, "Báo cáo.docx.assets"))
    return result, assets_dir


def _blocks(result: ReadResult) -> list:
    return result.document.sections[0].blocks


def _paragraph_texts(result: ReadResult) -> list[str]:
    return [b.plain_text for b in _blocks(result) if isinstance(b, Paragraph)]


def test_metadata_and_title(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert result.document.title == "Báo cáo.docx"
    assert result.document.source_format == "docx"
    assert result.document.metadata["doc_title"] == "Báo cáo thử nghiệm"
    assert result.document.metadata["tables"] == 1
    assert result.document.metadata["images"] == 1


def test_toc_content_control_skipped(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert not any("........" in t for t in _paragraph_texts(result))


def test_headings_with_levels(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    headings = [(b.text, b.level) for b in _blocks(result) if isinstance(b, Heading)]
    assert headings == [
        ("Báo cáo quý 3", 1),
        ("Chương 1: Tổng quan", 1),
        ("Chương 2: Chi tiết", 1),
        ("2.1 Danh sách", 2),
    ]


def test_runs_keep_formatting_hyperlink_and_footnote_marker(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    paragraph = next(b for b in _blocks(result) if isinstance(b, Paragraph) and b.plain_text.startswith("Doanh thu"))
    assert paragraph.plain_text == (
        "Doanh thu tăng mạnh và lợi nhuận ổn định. Xem trang chủ để biết thêm[^1]."
    )
    by_text = {run.text: run for run in paragraph.runs}
    assert by_text["tăng mạnh"].bold
    assert by_text["ổn định"].italic
    assert by_text["trang chủ"].link == "https://example.com/bao-cao"


def test_field_uses_displayed_result(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert "Trang hiện tại: 5" in _paragraph_texts(result)


def test_tracked_changes_keep_insertions_drop_deletions(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert "Nội dung được thêm" in _paragraph_texts(result)


def test_math_as_plain_text_with_warning(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert "Công thức: E=mc²" in _paragraph_texts(result)
    assert any("Công thức toán" in w for w in result.warnings)


def test_decorative_line_dropped(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert "----------" not in _paragraph_texts(result)


def test_lists_from_styles(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    items = [(b.runs[0].text, b.level, b.ordered) for b in _blocks(result) if isinstance(b, ListItem)]
    assert items == [
        ("Bước một", 0, True),
        ("Ý phụ A", 1, False),
        ("Bước hai", 0, True),
        ("Gạch đầu dòng", 0, False),
    ]


def test_inline_image_exported_after_its_paragraph(rich: tuple[ReadResult, Path]) -> None:
    result, assets_dir = rich
    blocks = _blocks(result)
    index = next(i for i, b in enumerate(blocks) if isinstance(b, Paragraph) and b.plain_text.startswith("Hình 1"))
    assert blocks[index].plain_text == "Hình 1:  biểu đồ minh họa"
    image = blocks[index + 1]
    assert isinstance(image, Image)
    assert image.path == "Báo cáo.docx.assets/image001.png"
    assert (assets_dir / "image001.png").stat().st_size > 0


def test_textbox_read_once_from_choice_branch(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    shapes = [b for b in _blocks(result) if isinstance(b, ShapeText)]
    assert [s.texts for s in shapes] == [["Kế hoạch", "Thực hiện"]]


def test_table_merges_and_nested_table(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    table = next(b for b in _blocks(result) if isinstance(b, Table))
    assert table.rows[0][0] == "Khu vực\nlồng A · lồng B"
    assert table.rows[1] == ["Miền Bắc", "10", "20"]
    assert table.rows[2] == ["", "30", "40"]
    assert table.rows[3] == ["Tổng", "", "100"]
    assert CellRange(1, 0, 2, 0) in table.merges
    assert CellRange(3, 0, 3, 1) in table.merges


def test_footnotes_collected_at_end(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    last = result.document.sections[-1].blocks
    assert last == [Footnotes([("1", "Số liệu chưa kiểm toán.")])]


def test_no_chart_comment_without_chart(rich: tuple[ReadResult, Path]) -> None:
    result, _ = rich
    assert not any(isinstance(b, Comment) for b in _blocks(result))


def test_doc_without_libreoffice_raises_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lazydoc_core.readers import libreoffice
    from lazydoc_core.readers.base import MissingToolError

    monkeypatch.setattr(libreoffice, "find_tool", lambda name: None)
    legacy = tmp_path / "cu.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(MissingToolError, match="LibreOffice"):
        get_reader(legacy).read(legacy, AssetStore(tmp_path / "a", "a"))


# --- Đánh số danh sách / heading theo numbering.xml ---


def _add_numbering(document, levels: list[tuple[str, str, int]], restart_of: str | None = None) -> str:
    """Thêm định nghĩa đánh số; ``levels`` = (numFmt, lvlText, start) từng cấp. Trả về numId mới.

    ``restart_of``: numId đã có — tạo num mới dùng chung abstractNum nhưng bắt đầu lại từ 1.
    """
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn

    numbering = document.part.numbering_part.element
    nums = numbering.findall(qn("w:num"))
    num_id = str(900 + len(nums))
    if restart_of is None:
        abstract_id = str(900 + len(numbering.findall(qn("w:abstractNum"))))
        lvls = "".join(
            f'<w:lvl w:ilvl="{i}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>'
            f'<w:lvlText w:val="{text}"/></w:lvl>'
            for i, (fmt, text, start) in enumerate(levels)
        )
        abstract = parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{abstract_id}">{lvls}</w:abstractNum>')
        first_num = numbering.find(qn("w:num"))
        if first_num is not None:
            first_num.addprevious(abstract)
        else:
            numbering.append(abstract)
        override = ""
    else:
        source = next(n for n in nums if n.get(qn("w:numId")) == restart_of)
        abstract_id = source.find(qn("w:abstractNumId")).get(qn("w:val"))
        override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    numbering.append(parse_xml(
        f'<w:num {nsdecls("w")} w:numId="{num_id}"><w:abstractNumId w:val="{abstract_id}"/>{override}</w:num>'
    ))
    return num_id


def _numbered(paragraph, num_id: str, level: int = 0):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    paragraph._p.get_or_add_pPr().append(parse_xml(
        f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{level}"/><w:numId w:val="{num_id}"/></w:numPr>'
    ))
    return paragraph


def _read_docx(document, path: Path) -> ReadResult:
    document.save(path)
    return get_reader(path).read(path, AssetStore(path.parent / "assets", "x.assets"))


def _labels(result: ReadResult) -> list[tuple[str | None, str]]:
    return [(b.label, b.runs[0].text) for b in _blocks(result) if isinstance(b, ListItem)]


def test_list_number_continues_after_paragraph(tmp_path: Path) -> None:
    """Tái hiện: mục thứ ba sau một đoạn chen giữa bị render thành "1."."""
    import docx

    d = docx.Document()
    d.add_paragraph("Một", style="List Number")
    d.add_paragraph("Hai", style="List Number")
    d.add_paragraph("Đoạn chen giữa.")
    d.add_paragraph("Ba", style="List Number")
    assert _labels(_read_docx(d, tmp_path / "a.docx")) == [("1.", "Một"), ("2.", "Hai"), ("3.", "Ba")]


def test_custom_multilevel_labels(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    num = _add_numbering(d, [("decimal", "Điều %1.", 5), ("lowerLetter", "%2)", 1), ("decimal", "%1.%2.%3", 1)])
    _numbered(d.add_paragraph("Phạm vi"), num)
    _numbered(d.add_paragraph("điểm a"), num, 1)
    _numbered(d.add_paragraph("chi tiết"), num, 2)
    _numbered(d.add_paragraph("điểm b"), num, 1)
    _numbered(d.add_paragraph("Đối tượng"), num)
    _numbered(d.add_paragraph("điểm a mới"), num, 1)
    result = _read_docx(d, tmp_path / "b.docx")
    assert _labels(result) == [
        ("Điều 5.", "Phạm vi"), ("a)", "điểm a"), ("5.a.1", "chi tiết"), ("b)", "điểm b"),
        ("Điều 6.", "Đối tượng"), ("a)", "điểm a mới"),
    ]
    assert all(b.ordered for b in _blocks(result) if isinstance(b, ListItem))


def test_roman_and_zero_padded_formats(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    num = _add_numbering(d, [("upperRoman", "%1.", 1), ("decimalZero", "%2.", 9)])
    for text, level in [("A", 0), ("x", 1), ("y", 1), ("B", 0), ("C", 0), ("D", 0)]:
        _numbered(d.add_paragraph(text), num, level)
    assert [label for label, _ in _labels(_read_docx(d, tmp_path / "c.docx"))] == [
        "I.", "09.", "10.", "II.", "III.", "IV.",
    ]


def test_numbered_heading_keeps_label(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    num = _add_numbering(d, [("upperRoman", "Chương %1", 1), ("decimal", "%1.%2", 1)])
    _numbered(d.add_paragraph("Quy định chung", style="Heading 1"), num)
    _numbered(d.add_paragraph("Phạm vi", style="Heading 2"), num, 1)
    _numbered(d.add_paragraph("Tổ chức thực hiện", style="Heading 1"), num)
    headings = [b.text for b in _blocks(_read_docx(d, tmp_path / "d.docx")) if isinstance(b, Heading)]
    assert headings == ["Chương I Quy định chung", "I.1 Phạm vi", "Chương II Tổ chức thực hiện"]


def test_restart_numbering_with_start_override(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    first = _add_numbering(d, [("decimal", "%1.", 1)])
    _numbered(d.add_paragraph("a"), first)
    _numbered(d.add_paragraph("b"), first)
    second = _add_numbering(d, [], restart_of=first)
    _numbered(d.add_paragraph("c"), second)
    _numbered(d.add_paragraph("d"), first)
    assert [label for label, _ in _labels(_read_docx(d, tmp_path / "e.docx"))] == ["1.", "2.", "1.", "2."]


def test_numbered_paragraphs_in_table_cell_keep_labels(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    num = _add_numbering(d, [("lowerLetter", "%1)", 1)])
    cell = d.add_table(rows=1, cols=1).cell(0, 0)
    _numbered(cell.paragraphs[0], num).add_run("Điều kiện một")
    _numbered(cell.add_paragraph("Điều kiện hai"), num)
    table = next(b for b in _blocks(_read_docx(d, tmp_path / "f.docx")) if isinstance(b, Table))
    assert table.rows[0][0] == "a) Điều kiện một\nb) Điều kiện hai"


def test_wingdings_symbol_checkbox_kept(tmp_path: Path) -> None:
    """``w:sym`` (ô đánh dấu Wingdings trong biểu mẫu) từng bị bỏ mất."""
    import docx
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    d = docx.Document()
    p = d.add_paragraph("Đồng ý: ")
    p.add_run()._r.append(parse_xml(f'<w:sym {nsdecls("w")} w:font="Wingdings" w:char="F0FE"/>'))
    p.add_run(" Có  ")
    p.add_run()._r.append(parse_xml(f'<w:sym {nsdecls("w")} w:font="Wingdings" w:char="F0A8"/>'))
    p.add_run(" Không")
    texts = [b.plain_text for b in _blocks(_read_docx(d, tmp_path / "g.docx")) if isinstance(b, Paragraph)]
    assert texts == ["Đồng ý: ☑ Có  ☐ Không"]


def test_tracked_changes_warned(rich: tuple[ReadResult, Path]) -> None:
    """Thay đổi chưa chấp nhận được trộn vào như văn bản thường → phải báo để người dùng biết."""
    result, _ = rich
    assert any("thay đổi chưa chấp nhận" in w for w in result.warnings)


def test_no_tracked_changes_no_warning(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    d.add_paragraph("Văn bản sạch.")
    assert not any("thay đổi chưa chấp nhận" in w for w in _read_docx(d, tmp_path / "x.docx").warnings)
