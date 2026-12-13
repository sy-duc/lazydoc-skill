"""Test PptxWriter và dịch SmartArt — lỗi P1 của writer tool cũ có test tái hiện."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

pptx = pytest.importorskip("pptx")

from lxml import etree  # noqa: E402
from pptx.oxml import parse_xml  # noqa: E402
from pptx.util import Inches  # noqa: E402

from lazydoc_core.translate.collect import Collector, Lookup  # noqa: E402
from lazydoc_core.writers.drawingml import A_NS  # noqa: E402
from lazydoc_core.writers.pptx_writer import PptxWriter  # noqa: E402
from tests.readers.test_pptx_reader import build_presentation  # noqa: E402
from tests.writers.test_docx_writer import translate_file  # noqa: E402

PPTX_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "powerpoint" / "sample.pptx"
WORD_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "word" / "sample-generated.docx"


def _a(tag: str) -> str:
    return f"{{{A_NS}}}{tag}"


def _part(path: Path, name: str) -> etree._Element:
    with zipfile.ZipFile(path) as zf:
        return etree.fromstring(zf.read(name))


def _texts(root: etree._Element) -> list[str]:
    return [t.text or "" for t in root.iter(_a("t"))]


def _build_p1_case(path: Path) -> Path:
    """Đoạn "Dòng một <a:br/> **dòng hai**" + field số slide — đúng trường hợp tool cũ làm hỏng (P1)."""
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    frame = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text_frame
    paragraph = frame.paragraphs[0]
    first = paragraph.add_run()
    first.text = "Dòng một"
    paragraph._p.append(paragraph._p.makeelement(_a("br"), {}))
    second = paragraph.add_run()
    second.text = "dòng hai"
    second.font.bold = True
    numbered = frame.add_paragraph()
    numbered.add_run().text = "Trang "
    numbered._p.append(parse_xml(
        f'<a:fld xmlns:a="{A_NS}" id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum">'
        "<a:rPr lang=\"en-US\"/><a:t>1</a:t></a:fld>"
    ))
    prs.save(path)
    return path


def test_p1_line_break_and_bold_kept(tmp_path: Path) -> None:
    source = _build_p1_case(tmp_path / "p1.pptx")
    collector = Collector()
    PptxWriter().write_translated(source, tmp_path / "c.pptx", collector)
    assert "Dòng một\n⟦1⟧dòng hai⟦/1⟧" in collector.texts
    assert "Trang ⟦x1⟧" in collector.texts

    output = Path(translate_file(source)["output"])
    paragraph = next(p for p in _part(output, "ppt/slides/slide1.xml").iter(_a("p")) if _texts(p))
    children = [etree.QName(c).localname for c in paragraph]
    assert children[:3] == ["r", "br", "r"]  # chữ không bị dồn lên trước ngắt dòng
    runs = paragraph.findall(_a("r"))
    assert runs[0].findtext(_a("t")) == "DÒNG MỘT"
    assert runs[1].findtext(_a("t")) == "DÒNG HAI" and runs[1].find(_a("rPr")).get("b") == "1"
    field = _part(output, "ppt/slides/slide1.xml").find(f".//{_a('fld')}")
    assert field is not None and field.get("type") == "slidenum"


def test_presentation_round_trip(tmp_path: Path) -> None:
    source = build_presentation(tmp_path / "Thuyết trình.pptx")
    result = translate_file(source)
    output = Path(result["output"])
    assert output.name == "Thuyết trình.en.pptx"
    assert result["warnings"] == [] and result["missing_units"] == 0
    assert PptxWriter().verify(source, output) == []
    slide1 = _texts(_part(output, "ppt/slides/slide1.xml"))
    assert "KẾ HOẠCH Q3" in slide1 and "TĂNG DOANH THU" in slide1 and "XEM BÁO CÁO" in slide1
    notes = _texts(_part(output, "ppt/notesSlides/notesSlide1.xml"))
    assert "NHẤN MẠNH MIỀN BẮC." in notes
    slide2 = _texts(_part(output, "ppt/slides/slide2.xml"))
    assert "KHU VỰC" in slide2 and "GHI CHÚ BÊN PHẢI" in slide2
    assert "NHẬN YÊU CẦU" in _texts(_part(output, "ppt/slides/slide3.xml"))  # shape trong nhóm
    assert "PHỤ LỤC" in _texts(_part(output, "ppt/slides/slide4.xml"))  # slide ẩn vẫn dịch
    # Biểu đồ không dịch
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
        charts = [n for n in before.namelist() if n.startswith("ppt/charts/chart")]
        assert charts and all(before.read(n) == after.read(n) for n in charts)


def test_hyperlink_kept_in_run_properties(tmp_path: Path) -> None:
    source = build_presentation(tmp_path / "p.pptx")
    output = Path(translate_file(source)["output"])
    link_run = next(r for r in _part(output, "ppt/slides/slide1.xml").iter(_a("r"))
                    if r.findtext(_a("t")) == "XEM BÁO CÁO")
    assert link_run.find(f"{_a('rPr')}/{_a('hlinkClick')}") is not None


def test_broken_tags_keep_paragraph(tmp_path: Path) -> None:
    source = _build_p1_case(tmp_path / "p1.pptx")
    writer = PptxWriter()
    writer.write_translated(source, tmp_path / "o.pptx", Lookup({"Trang ⟦x1⟧": "Page without field"}))
    assert writer.warnings
    assert _part(tmp_path / "o.pptx", "ppt/slides/slide1.xml").find(f".//{_a('fld')}") is not None


def test_real_presentation_round_trip(tmp_path: Path) -> None:
    if not PPTX_SAMPLE.exists():
        pytest.skip("Chưa có file PowerPoint mẫu")
    source = tmp_path / PPTX_SAMPLE.name
    source.write_bytes(PPTX_SAMPLE.read_bytes())
    result = translate_file(source)
    output = Path(result["output"])
    assert PptxWriter().verify(source, output) == []
    all_text = " ".join(
        t for i in range(1, 5) for t in _texts(_part(output, f"ppt/slides/slide{i}.xml"))
    )
    for expected in ("COLUMN  1", "DATA 3.1", "STEP 1", "HIDE SLIDE"):
        assert expected in all_text


def test_smartart_in_word_translated_in_data_and_drawing(tmp_path: Path) -> None:
    if not WORD_SAMPLE.exists():
        pytest.skip("Chưa có file Word mẫu")
    source = tmp_path / WORD_SAMPLE.name
    source.write_bytes(WORD_SAMPLE.read_bytes())
    output = Path(translate_file(source)["output"])
    for part in ("word/diagrams/data1.xml", "word/diagrams/drawing1.xml"):
        texts = [t for t in _texts(_part(output, part)) if t.strip()]
        assert texts and all(t == t.upper() for t in texts)
        assert "STEP 3" in texts
