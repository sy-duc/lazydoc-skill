"""Test DocxWriter — mỗi lỗi W1–W5 của writer tool cũ có một test tái hiện."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")

from lxml import etree  # noqa: E402

from lazydoc_core.translate import job  # noqa: E402
from lazydoc_core.translate.collect import Collector, Lookup  # noqa: E402
from lazydoc_core.writers.docx_writer import NS, DocxWriter  # noqa: E402
from tests.readers.docx_factory import build_rich_docx  # noqa: E402

WORD_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "word" / "sample-generated.docx"
_TAG_OR_TEXT = re.compile(r"(⟦/?[a-z]?\d+⟧)|([^⟦⟧]+)")
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def upper_keep_tags(text: str) -> str:
    """Bản dịch giả: in hoa chữ, giữ nguyên tag."""
    return _TAG_OR_TEXT.sub(lambda m: m.group(1) or m.group(2).upper(), text)


def translate_file(source: Path, fake=upper_keep_tags) -> dict:
    """Chạy đủ luồng prepare → (giả lập Claude) → apply."""
    prepared = job.prepare(source, "en")
    for pending in prepared["pending"]:
        units = json.loads(Path(pending["src"]).read_text(encoding="utf-8"))["units"]
        Path(pending["tgt"]).write_text(
            json.dumps({u["id"]: fake(u["src"]) for u in units}, ensure_ascii=False), encoding="utf-8",
        )
    return job.apply(Path(prepared["work_dir"]))


def _xml(path: Path, part: str = "word/document.xml") -> etree._Element:
    with zipfile.ZipFile(path) as zf:
        return etree.fromstring(zf.read(part))


def _paragraph(root: etree._Element, startswith: str) -> etree._Element:
    for p in root.iter(f"{{{NS['w']}}}p"):
        text = "".join(t.text or "" for t in p.iter(f"{{{NS['w']}}}t"))
        if text.startswith(startswith):
            return p
    raise AssertionError(f"Không thấy đoạn bắt đầu bằng {startswith!r}")


def _w(tag: str) -> str:
    return f"{{{NS['w']}}}{tag}"


@pytest.fixture()
def translated(tmp_path: Path) -> tuple[Path, Path, dict]:
    source = build_rich_docx(tmp_path / "rich.docx")
    result = translate_file(source)
    return source, Path(result["output"]), result


def test_output_name_and_invariants(translated) -> None:
    source, output, result = translated
    assert output.name == "rich.en.docx"
    assert result["missing_units"] == 0 and result["warnings"] == []
    assert DocxWriter().verify(source, output) == []


def test_w1_inline_formatting_kept(translated) -> None:
    _, output, _ = translated
    paragraph = _paragraph(_xml(output), "DOANH THU")
    runs = {"".join(t.text for t in r.iter(_w("t"))): r for r in paragraph.iter(_w("r"))}
    assert runs["TĂNG MẠNH"].find(f"{_w('rPr')}/{_w('b')}") is not None
    assert runs["ỔN ĐỊNH"].find(f"{_w('rPr')}/{_w('i')}") is not None
    assert runs["DOANH THU "].find(f"{_w('rPr')}/{_w('b')}") is None


def test_w2_inline_image_not_deleted(translated) -> None:
    _, output, _ = translated
    paragraph = _paragraph(_xml(output), "HÌNH 1")
    assert len(list(paragraph.iter(_w("drawing")))) == 1
    texts = "".join(t.text for t in paragraph.iter(_w("t")))
    assert texts == "HÌNH 1:  BIỂU ĐỒ MINH HỌA"


def test_w3_field_and_footnote_reference_kept(translated) -> None:
    _, output, _ = translated
    root = _xml(output)
    field = _paragraph(root, "TRANG HIỆN TẠI")
    assert [f.get(_w("fldCharType")) for f in field.iter(_w("fldChar"))] == ["begin", "separate", "end"]
    assert "PAGE" in "".join(t.text for t in field.iter(_w("instrText")))
    footnote_ref = _paragraph(root, "DOANH THU").find(f".//{_w('footnoteReference')}")
    assert footnote_ref is not None and footnote_ref.get(_w("id")) == "1"


def test_w4_hyperlink_text_translated_in_place(translated) -> None:
    _, output, _ = translated
    paragraph = _paragraph(_xml(output), "DOANH THU")
    link = paragraph.find(_w("hyperlink"))
    assert link is not None and link.get(f"{{{R_NS}}}id")  # vẫn trỏ tới đúng quan hệ URL
    assert "".join(t.text for t in link.iter(_w("t"))) == "TRANG CHỦ"
    # Thứ tự: "...XEM " → link → " ĐỂ BIẾT THÊM"
    sequence = []
    for child in paragraph:
        if child.tag == _w("hyperlink"):
            sequence.append("<link>")
        else:
            sequence.append("".join(t.text or "" for t in child.iter(_w("t"))))
    joined = "".join(sequence)
    assert "XEM <link> ĐỂ BIẾT THÊM" in joined


def test_w5_nested_table_textbox_footnote_translated(translated) -> None:
    _, output, _ = translated
    body_text = "".join(t.text or "" for t in _xml(output).iter(_w("t")))
    assert "LỒNG A" in body_text and "LỒNG B" in body_text
    assert body_text.count("KẾ HOẠCH") == 2  # textbox: cả nhánh Choice lẫn Fallback
    footnotes = "".join(t.text or "" for t in _xml(output, "word/footnotes.xml").iter(_w("t")))
    assert "SỐ LIỆU CHƯA KIỂM TOÁN." in footnotes


def test_masked_numbers_and_toc_dots_untouched(translated) -> None:
    _, output, _ = translated
    body_text = "".join(t.text or "" for t in _xml(output).iter(_w("t")))
    assert "----------" in body_text and "100" in body_text


def test_placeholder_can_move_with_grammar(tmp_path: Path) -> None:
    source = build_rich_docx(tmp_path / "rich.docx")

    def move_image_first(text: str) -> str:
        if text.startswith("Hình 1:"):
            return "⟦x1⟧ Figure 1: illustrative chart"
        return text

    output = Path(translate_file(source, move_image_first)["output"])
    paragraph = next(
        p for p in _xml(output).iter(_w("p")) if "Figure 1" in "".join(t.text or "" for t in p.iter(_w("t")))
    )
    first_content = [c for c in paragraph if c.tag != _w("pPr")][0]
    assert first_content.find(f".//{_w('drawing')}") is not None


def test_unchanged_paragraph_keeps_original_xml(tmp_path: Path) -> None:
    source = build_rich_docx(tmp_path / "rich.docx")
    out = tmp_path / "same.docx"
    DocxWriter().write_translated(source, out, Collector())
    original, rewritten = _xml(source), _xml(out)
    body = f"{{{NS['w']}}}body"
    assert etree.tostring(original.find(body), method="c14n") == etree.tostring(rewritten.find(body), method="c14n")


def test_broken_tags_keep_paragraph_and_warn(tmp_path: Path) -> None:
    source = build_rich_docx(tmp_path / "rich.docx")
    collector = Collector()
    DocxWriter().write_translated(source, tmp_path / "c.docx", collector)
    unit = next(t for t in collector.texts if t.startswith("Hình 1:"))
    writer = DocxWriter()
    out = tmp_path / "broken.docx"
    writer.write_translated(source, out, Lookup({unit: "Figure 1 without image tag"}))
    assert writer.warnings and "Hình 1" in writer.warnings[0]
    assert len(list(_paragraph(_xml(out), "Hình 1").iter(_w("drawing")))) == 1
    assert writer.verify(source, out) == []


def test_verify_detects_lost_elements(tmp_path: Path) -> None:
    source = build_rich_docx(tmp_path / "rich.docx")
    plain = tmp_path / "plain.docx"
    docx.Document().save(plain)
    problems = DocxWriter().verify(source, plain)
    assert any("drawing" in p for p in problems) and any("hyperlink" in p for p in problems)


def test_real_word_file_round_trip(tmp_path: Path) -> None:
    if not WORD_SAMPLE.exists():
        pytest.skip("Chưa có file Word mẫu")
    source = tmp_path / WORD_SAMPLE.name
    source.write_bytes(WORD_SAMPLE.read_bytes())
    result = translate_file(source)
    output = Path(result["output"])
    assert result["warnings"] == []
    assert DocxWriter().verify(source, output) == []
    texts = "".join(t.text or "" for t in _xml(output).iter(_w("t")))
    assert "TEST 1" in texts and "LINK" in texts
    header = "".join(t.text or "" for t in _xml(output, "word/header1.xml").iter(_w("t")))
    assert "HEADER" in header


# --- Content control (ô nhập liệu) nằm trong đoạn ---
# Tái hiện: chữ trong w:sdt inline bị coi là một placeholder → không được dịch, không nằm trong danh sách
# "chưa dịch". Template công ty, biểu mẫu, trang bìa dùng loại này rất nhiều.


def _sdt(inner: str, binding: bool = False) -> etree._Element:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    data_binding = '<w:dataBinding w:xpath="/ns0:coreProperties[1]/ns1:title[1]" w:storeItemID="{X}"/>' if binding else ""
    return parse_xml(
        f'<w:sdt {nsdecls("w")} xmlns:r="{R_NS}"><w:sdtPr><w:alias w:val="KH"/>{data_binding}</w:sdtPr>'
        f"<w:sdtContent>{inner}</w:sdtContent></w:sdt>"
    )


def test_inline_content_control_text_translated(tmp_path: Path) -> None:
    d = docx.Document()
    p = d.add_paragraph("Tên khách hàng: ")
    p._p.append(_sdt("<w:r><w:t>Công ty Ánh Dương</w:t></w:r>"))
    p.add_run(" (bên mua)")
    source = tmp_path / "cc.docx"
    d.save(source)

    result = translate_file(source)
    root = _xml(Path(result["output"]))
    sdt = next(root.iter(_w("sdt")))
    assert sdt.find(f"{_w('sdtPr')}/{_w('alias')}").get(_w("val")) == "KH"  # thuộc tính ô giữ nguyên
    assert "".join(t.text for t in sdt.iter(_w("t"))) == "CÔNG TY ÁNH DƯƠNG"
    paragraph_text = "".join(t.text or "" for t in root.iter(_w("t")))
    assert paragraph_text == "TÊN KHÁCH HÀNG: CÔNG TY ÁNH DƯƠNG (BÊN MUA)"
    assert DocxWriter().verify(source, Path(result["output"])) == []


def test_hyperlink_inside_content_control(tmp_path: Path) -> None:
    d = docx.Document()
    rel_id = d.part.relate_to("https://example.com", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    p = d.add_paragraph("Xem ")
    p._p.append(_sdt(f'<w:r><w:t xml:space="preserve">trang </w:t></w:r><w:hyperlink r:id="{rel_id}"><w:r><w:t>hướng dẫn</w:t></w:r></w:hyperlink>'))
    source = tmp_path / "link.docx"
    d.save(source)

    output = Path(translate_file(source)["output"])
    sdt = next(_xml(output).iter(_w("sdt")))
    link = sdt.find(f".//{_w('hyperlink')}")
    assert link is not None and link.get(f"{{{R_NS}}}id") == rel_id
    assert "".join(t.text for t in link.iter(_w("t"))) == "HƯỚNG DẪN"
    assert DocxWriter().verify(source, output) == []


def test_bound_content_control_unbound_after_translation(tmp_path: Path) -> None:
    """Ô gắn với thuộc tính tài liệu (vd Title trang bìa): Word nạp lại giá trị gốc khi mở → bỏ liên kết."""
    d = docx.Document()
    d.add_paragraph()._p.append(_sdt("<w:r><w:t>Báo cáo thường niên</w:t></w:r>", binding=True))
    source = tmp_path / "bound.docx"
    d.save(source)
    sdt = next(_xml(Path(translate_file(source)["output"])).iter(_w("sdt")))
    assert sdt.find(f".//{_w('dataBinding')}") is None
    assert "".join(t.text for t in sdt.iter(_w("t"))) == "BÁO CÁO THƯỜNG NIÊN"


# --- Field tham chiếu: kết quả là chữ cũ cho tới khi cập nhật field ---


def _add_ref_field(paragraph, shown: str) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    for xml in ('<w:r {ns}><w:fldChar w:fldCharType="begin"/></w:r>',
                '<w:r {ns}><w:instrText xml:space="preserve"> REF _Ref1 \h </w:instrText></w:r>',
                '<w:r {ns}><w:fldChar w:fldCharType="separate"/></w:r>',
                f'<w:r {{ns}}><w:t>{shown}</w:t></w:r>',
                '<w:r {ns}><w:fldChar w:fldCharType="end"/></w:r>'):
        paragraph._p.append(parse_xml(xml.format(ns=nsdecls("w"))))


def test_reference_fields_updated_on_open(tmp_path: Path) -> None:
    d = docx.Document()
    p = d.add_paragraph("Xem ")
    _add_ref_field(p, "Bảng 1")
    source = tmp_path / "ref.docx"
    d.save(source)
    settings = _xml(Path(translate_file(source)["output"]), "word/settings.xml")
    update = settings.find(_w("updateFields"))
    assert update is not None and update.get(_w("val")) == "true"
    # Đúng thứ tự schema: đứng trước compat / rsids
    names = [etree.QName(c).localname for c in settings]
    assert names.index("updateFields") < names.index("compat")


def test_no_update_fields_without_reference_fields(tmp_path: Path) -> None:
    d = docx.Document()
    d.add_paragraph("Văn bản thường.")
    source = tmp_path / "plain.docx"
    d.save(source)
    settings = _xml(Path(translate_file(source)["output"]), "word/settings.xml")
    assert settings.find(_w("updateFields")) is None
