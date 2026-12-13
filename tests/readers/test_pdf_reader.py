"""Test PdfReader: phân loại trang, dựng cấu trúc, mật khẩu, file PDF thật của người dùng."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("pymupdf")

from lazydoc_core import cli  # noqa: E402
from lazydoc_core.markdown import render_markdown  # noqa: E402
from lazydoc_core.model import Comment, Heading, Image, ListItem, Paragraph, ShapeText, Table  # noqa: E402
from lazydoc_core.readers import PasswordRequiredError, ReadOptions, get_reader  # noqa: E402
from lazydoc_core.readers.base import AssetStore, ReadResult  # noqa: E402
from lazydoc_core.readers.layout import column_order  # noqa: E402
from lazydoc_core.readers.pdf_reader import looks_garbled, normalize_text  # noqa: E402
from tests.readers.pdf_factory import (  # noqa: E402
    TCVN3_GARBLED,
    build_copy_restricted_pdf,
    build_encrypted_pdf,
    build_scan_pdf,
    build_text_pdf,
)

PDF_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "pdf" / "sample-generated.pdf"


def _read(path: Path, tmp_path: Path, password: str | None = None) -> ReadResult:
    return get_reader(path).read(path, AssetStore(tmp_path / "assets", "x.assets"), ReadOptions(password=password))


def _blocks(result: ReadResult) -> list:
    return result.document.sections[0].blocks


# --- Hàm thuần ---


def test_normalize_text() -> None:
    assert normalize_text(" mục") == "• mục"
    assert normalize_text("𝑥=𝑏") == "x=b"
    assert normalize_text("ﬁle name­x") == "file namex"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (TCVN3_GARBLED, True),
        ("Coäng hoøa xaõ hoäi chuû nghóa Vieät Nam - Ñoäc laäp Töï do Haïnh phuùc", True),  # VNI
        ("��� ab �", True),
        ("Cộng hòa xã hội chủ nghĩa Việt Nam — Độc lập Tự do Hạnh phúc", False),
        ("Die Größe der Straße ist für uns wichtig und wir freuen uns über den Erfolg des Jahres.", False),
        ("Le château de la forêt est très beau et nous sommes allés le voir avec nos élèves.", False),
        (" Test 1  Test 2 · Test 3", False),
        ("売上高は前年比で増加しました。", False),
    ],
)
def test_looks_garbled(text: str, expected: bool) -> None:
    assert looks_garbled(text) is expected


def test_column_order_two_columns_with_spanning_title() -> None:
    items = [((72, 100, 540, 116), "title")]
    items += [((72, 150 + i * 40, 250, 162 + i * 40), f"L{i}") for i in range(4)]
    items += [((330, 150 + i * 40, 520, 162 + i * 40), f"R{i}") for i in range(4)]
    assert column_order(items, 612) == ["title", "L0", "L1", "L2", "L3", "R0", "R1", "R2", "R3"]


def test_column_order_single_column() -> None:
    items = [((72, 200, 300, 212), "b"), ((72, 100, 300, 112), "a"), ((320, 100, 500, 112), "a2")]
    assert column_order(items, 612) == ["a", "a2", "b"]


# --- PDF có lớp chữ ---


@pytest.fixture()
def text_pdf(tmp_path: Path) -> tuple[ReadResult, str]:
    result = _read(build_text_pdf(tmp_path / "report.pdf"), tmp_path)
    return result, render_markdown(result.document).text


def test_metadata_and_page_markers(text_pdf: tuple[ReadResult, str]) -> None:
    result, text = text_pdf
    assert result.document.metadata["pages"] == 3
    assert result.document.metadata["doc_title"] == "Annual Report 2026"
    for n in (1, 2, 3):
        assert f"<!-- trang {n} -->" in text
    assert "ocr_pages" not in result.document.metadata


def test_header_footer_removed(text_pdf: tuple[ReadResult, str]) -> None:
    _, text = text_pdf
    assert "ACME Corporation" not in text
    assert "Page 1" not in text and "Page 3" not in text


def test_headings_by_font_size_and_bold(text_pdf: tuple[ReadResult, str]) -> None:
    result, _ = text_pdf
    headings = [(b.text, b.level) for b in _blocks(result) if isinstance(b, Heading)]
    assert ("Annual Report", 1) in headings
    assert ("Introduction", 2) in headings
    assert ("Details", 2) in headings
    assert any(text == "Summary" for text, _ in headings)


def test_paragraph_joins_hyphenated_lines(text_pdf: tuple[ReadResult, str]) -> None:
    result, _ = text_pdf
    texts = [b.plain_text for b in _blocks(result) if isinstance(b, Paragraph)]
    assert "Revenue grew strongly this year thanks to better information systems and new markets." in texts


def test_bullets_nested_and_numbered(text_pdf: tuple[ReadResult, str]) -> None:
    result, _ = text_pdf
    items = [("".join(r.text for r in b.runs), b.level, b.ordered) for b in _blocks(result) if isinstance(b, ListItem)]
    assert ("First point", 0, False) in items
    assert ("Nested point", 1, False) in items
    assert ("Step one", 0, True) in items and ("Step two", 0, True) in items


def test_link_table_and_image(text_pdf: tuple[ReadResult, str]) -> None:
    result, _ = text_pdf
    link_paragraph = next(b for b in _blocks(result) if isinstance(b, Paragraph) and "website" in b.plain_text)
    assert any(run.link == "https://example.com/report" for run in link_paragraph.runs)
    table = next(b for b in _blocks(result) if isinstance(b, Table))
    assert table.rows == [["Region", "Revenue"], ["North", "1,200"], ["South", "900"]]
    assert table.has_header
    assert any(isinstance(b, Image) for b in _blocks(result))


def test_two_column_reading_order(text_pdf: tuple[ReadResult, str]) -> None:
    _, text = text_pdf
    page3 = text.split("<!-- trang 3 -->", 1)[1]
    positions = [page3.index(s) for s in (
        "Two Column Section Title", "Left column paragraph 1", "Left column paragraph 4",
        "Right column paragraph 1", "Right column paragraph 4",
    )]
    assert positions == sorted(positions)


# --- Phân loại trang cần OCR ---


def test_scan_and_garbled_pages_rendered_for_claude(tmp_path: Path) -> None:
    result = _read(build_scan_pdf(tmp_path / "mixed.pdf"), tmp_path)
    pages = result.document.metadata["ocr_pages"]
    assert [(p["page"], p["reason"], p["status"]) for p in pages] == [
        (2, "trang ảnh/scan", "pending"),
        (3, "lớp chữ lỗi font", "pending"),
    ]
    assert pages[0]["image"] == "x.assets/page002-scan001.png"
    assert (tmp_path / "assets" / "page002-scan001.png").stat().st_size > 0
    text = render_markdown(result.document).text
    assert "<!-- trang 2: chưa chép chữ từ ảnh (trang ảnh/scan) -->" in text
    assert "![Trang 2 — ảnh gốc](x.assets/page002-scan001.png)" in text
    assert TCVN3_GARBLED not in text
    assert any("chưa chép chữ" in w for w in result.warnings)


def test_ocr_texts_inserted_before_original_image(tmp_path: Path) -> None:
    path = build_scan_pdf(tmp_path / "mixed.pdf")
    options = ReadOptions(ocr_texts={2: "## Biên bản\n\nNội dung chép từ ảnh."})
    result = get_reader(path).read(path, AssetStore(tmp_path / "assets", "x.assets"), options)
    text = render_markdown(result.document).text
    page2 = text.split("<!-- trang 2:", 1)[1]
    assert page2.index("## Biên bản") < page2.index("![Trang 2 — ảnh gốc]")
    assert result.document.metadata["ocr_pages"][0]["status"] == "done"
    assert any("do Claude chép từ ảnh" in w for w in result.warnings)


# --- Mật khẩu, hạn chế copy ---


def test_password_required_wrong_and_correct(tmp_path: Path) -> None:
    path = build_encrypted_pdf(tmp_path / "secret.pdf", "mat-khau")
    with pytest.raises(PasswordRequiredError, match="cần mật khẩu"):
        _read(path, tmp_path)
    with pytest.raises(PasswordRequiredError, match="không đúng"):
        _read(path, tmp_path, password="sai")
    result = _read(path, tmp_path, password="mat-khau")
    assert "Secret content" in render_markdown(result.document).text


def test_copy_restricted_warns(tmp_path: Path) -> None:
    result = _read(build_copy_restricted_pdf(tmp_path / "locked.pdf"), tmp_path)
    assert result.document.metadata["copy_restricted"] is True
    assert any("hạn chế sao chép" in w for w in result.warnings)
    assert "Readable but copying" in render_markdown(result.document).text


def test_cli_password_error_not_echoed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = build_encrypted_pdf(tmp_path / "secret.pdf", "mat-khau")
    cli.main(["convert", str(path), "--password", "sai-bet", "--out", str(tmp_path / "out")])
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["results"][0]["ok"] is False
    assert "sai-bet" not in output


# --- File PDF thật (export từ Word) ---


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> tuple[ReadResult, str]:
    if not PDF_SAMPLE.exists():
        pytest.skip("Chưa có file PDF mẫu")
    result = _read(PDF_SAMPLE, tmp_path_factory.mktemp("real"))
    return result, render_markdown(result.document).text


def test_real_header_footer_and_heading(real: tuple[ReadResult, str]) -> None:
    result, text = real
    assert "Header" not in text and "Footer" not in text
    assert Heading("Contents", 1) in _blocks(result)


def test_real_chart_and_smartart_rendered_as_figures(real: tuple[ReadResult, str]) -> None:
    result, _ = real
    figures = [b for b in _blocks(result) if isinstance(b, Image) and "figure" in b.path]
    assert len(figures) == 2  # biểu đồ + SmartArt (3 khối và mũi tên gộp thành một hình)
    labels = [b.texts for b in _blocks(result) if isinstance(b, ShapeText)]
    assert any("Category 1" in t and "Series 3" in t for t in labels)
    assert ["Step 1", "Step 2", "Step 3"] in labels


def test_real_bullets_link_and_clean_stdout(real: tuple[ReadResult, str], tmp_path: Path,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    result, _ = real
    items = ["".join(r.text for r in b.runs) for b in _blocks(result) if isinstance(b, ListItem)]
    assert items == ["Test 1", "Test 2", "Test 3"]
    link = next(b for b in _blocks(result) if isinstance(b, Paragraph) and b.plain_text == "Link")
    assert link.runs[0].link == "https://www.google.com/"
    # stdout của CLI phải là JSON thuần (PyMuPDF không được in gợi ý lẫn vào)
    cli.main(["convert", str(PDF_SAMPLE), "--out", str(tmp_path / "o")])
    assert json.loads(capsys.readouterr().out)["ok_count"] == 1


# --- Nhãn số thứ tự gốc ---


def test_list_labels_kept_across_pages(tmp_path: Path) -> None:
    """Tái hiện: "4." ở trang sau thành "1.", "a)" thành "3.", "I." thành "1."."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    lines = ["This opening paragraph is long enough to set the body text size.",
             "1. First item of the list", "2. Second item of the list", "3. Third item of the list"]
    for i, text in enumerate(lines):
        page.insert_text((72, 72 + i * 20), text, fontsize=11)
    page = doc.new_page()
    lines = ["4. Fourth item on the next page", "a) Point a of the clause", "b) Point b of the clause",
             "II. SECOND PART OF THE REPORT"]
    for i, text in enumerate(lines):
        page.insert_text((72, 72 + i * 20), text, fontsize=11)
    path = tmp_path / "lists.pdf"
    doc.save(path)

    result = _read(path, tmp_path)
    labels = [(b.label, "".join(r.text for r in b.runs)) for b in _blocks(result) if isinstance(b, ListItem)]
    assert labels == [
        ("1.", "First item of the list"), ("2.", "Second item of the list"), ("3.", "Third item of the list"),
        ("4.", "Fourth item on the next page"), ("a)", "Point a of the clause"), ("b)", "Point b of the clause"),
        ("II.", "SECOND PART OF THE REPORT"),
    ]
    text = render_markdown(result.document).text
    assert "4. Fourth item on the next page" in text
    assert "- a) Point a of the clause" in text
    assert "- II. SECOND PART OF THE REPORT" in text


# --- Trang scan có lớp chữ mỏng (chữ ký số, số trang) ---


def _scan_page_with_text(path: Path, lines: list[str]) -> Path:
    import pymupdf

    from tests.readers.docx_factory import png_bytes

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png_bytes("white", (612, 792)))
    for i, text in enumerate(lines):
        page.insert_text((72, 72 + i * 16), text, fontsize=10)
    doc.save(path)
    return path


def test_scan_with_signature_stamp_needs_ocr(tmp_path: Path) -> None:
    """Tái hiện: trang scan có thêm dòng "Ký bởi..." của phần mềm ký số (≥ 25 ký tự) bị coi là trang
    có chữ, ảnh nền bị bỏ → mất toàn bộ nội dung trang, không cảnh báo."""
    path = _scan_page_with_text(tmp_path / "signed.pdf", ["Signed by: ABC COMPANY - Date: 12/12/2026 10:15"])
    result = _read(path, tmp_path)
    pages = result.document.metadata["ocr_pages"]
    assert [(p["page"], p["status"]) for p in pages] == [(1, "pending")]
    assert "chữ ký số" in pages[0]["reason"]
    text = render_markdown(result.document).text
    assert "![Trang 1 — ảnh gốc]" in text


def test_scan_with_full_ocr_layer_keeps_text(tmp_path: Path) -> None:
    lines = [f"Line {i} of the contract text recognised by the scanner software." for i in range(40)]
    result = _read(_scan_page_with_text(tmp_path / "ocr.pdf", lines), tmp_path)
    assert "ocr_pages" not in result.document.metadata
    assert any(isinstance(b, Paragraph) and "Line 3 of the contract" in b.plain_text for b in _blocks(result))


# --- Trang không có lớp chữ nhưng có nội dung vẽ (chữ đã chuyển thành nét vẽ), trang trống ---


def test_vector_only_page_needs_ocr(tmp_path: Path) -> None:
    """Tái hiện: PDF xuất từ Canva/Illustrator với chữ chuyển thành nét vẽ → không có lớp chữ, không
    có ảnh → trước đây thành "trang trống", mất cả trang không báo."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    for row in range(30):
        for col in range(12):  # mỗi "chữ" là một nét vẽ nhỏ, như glyph đã chuyển thành path
            x, y = 72 + col * 38, 72 + row * 22
            page.draw_line((x, y), (x + 8, y + 10))
    path = tmp_path / "outlined.pdf"
    doc.save(path)

    pages = _read(path, tmp_path).document.metadata["ocr_pages"]
    assert [(p["page"], p["status"]) for p in pages] == [(1, "pending")]
    assert "nét vẽ" in pages[0]["reason"]


def test_blank_pages_warned(tmp_path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Page one has enough text to be a normal text page.", fontsize=11)
    doc.new_page()
    path = tmp_path / "blank.pdf"
    doc.save(path)
    result = _read(path, tmp_path)
    assert any("trang 2" in w and "không có nội dung" in w for w in result.warnings)
    assert "ocr_pages" not in result.document.metadata
