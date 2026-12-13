"""Sinh file .docx mẫu cho test — phủ các trường hợp khó mà python-docx không có API trực tiếp.

Những phần python-docx không tạo được (hyperlink, field, textbox, footnote, tracked changes,
công thức, mục lục) được chèn bằng XML thô theo đúng cấu trúc Word tạo ra.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml
from docx.shared import Inches
from PIL import Image as PILImage

NSDECL = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
)


def png_bytes(color: str = "red", size: tuple[int, int] = (40, 20)) -> bytes:
    """Ảnh PNG nhỏ dùng làm dữ liệu mẫu."""
    buffer = io.BytesIO()
    PILImage.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def add_hyperlink(paragraph, text: str, url: str) -> None:
    rel_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    paragraph._p.append(parse_xml(
        f'<w:hyperlink {NSDECL} r:id="{rel_id}"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr>'
        f"<w:t>{text}</w:t></w:r></w:hyperlink>"
    ))


def add_field(paragraph, instruction: str, result: str) -> None:
    """Field phức (fldChar begin/separate/end) — như số trang, tham chiếu chéo."""
    for xml in (
        '<w:r {ns}><w:fldChar w:fldCharType="begin"/></w:r>',
        '<w:r {ns}><w:instrText xml:space="preserve"> {instr} </w:instrText></w:r>',
        '<w:r {ns}><w:fldChar w:fldCharType="separate"/></w:r>',
        "<w:r {ns}><w:t>{result}</w:t></w:r>",
        '<w:r {ns}><w:fldChar w:fldCharType="end"/></w:r>',
    ):
        paragraph._p.append(parse_xml(xml.format(ns=NSDECL, instr=instruction, result=result)))


def add_textbox(paragraph, lines: list[str]) -> None:
    """Textbox kiểu Word 2010+: nhánh mc:Choice (wps) + mc:Fallback (VML) cùng nội dung."""
    body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
    paragraph._p.append(parse_xml(
        f"<w:r {NSDECL}><mc:AlternateContent><mc:Choice Requires=\"wps\"><w:drawing>"
        '<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" '
        'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset>'
        '</wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset>'
        '</wp:positionV><wp:extent cx="1828800" cy="457200"/>'
        '<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
        '<wp:docPr id="100" name="Text Box 1"/><wp:cNvGraphicFramePr/><a:graphic><a:graphicData '
        'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp>'
        # cNvSpPr là phần tử bắt buộc theo schema — thiếu nó Word báo file lỗi
        '<wps:cNvSpPr txBox="1"/>'
        '<wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1828800" cy="457200"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
        f"<wps:txbx><w:txbxContent>{body}</w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>"
        '<mc:Fallback><w:pict><v:shape style="width:144pt;height:36pt">'
        f"<v:textbox><w:txbxContent>{body}</w:txbxContent></v:textbox></v:shape></w:pict>"
        "</mc:Fallback></mc:AlternateContent></w:r>"
    ))


def add_tracked_changes(paragraph, inserted: str, deleted: str) -> None:
    paragraph._p.append(parse_xml(
        f'<w:ins {NSDECL} w:id="1" w:author="test" w:date="2026-01-01T00:00:00Z">'
        f"<w:r><w:t>{inserted}</w:t></w:r></w:ins>"
    ))
    paragraph._p.append(parse_xml(
        f'<w:del {NSDECL} w:id="2" w:author="test" w:date="2026-01-01T00:00:00Z">'
        f"<w:r><w:delText>{deleted}</w:delText></w:r></w:del>"
    ))


def add_math(paragraph, text: str) -> None:
    paragraph._p.append(parse_xml(f"<m:oMath {NSDECL}><m:r><m:t>{text}</m:t></m:r></m:oMath>"))


def add_footnote_reference(paragraph, note_id: int) -> None:
    paragraph._p.append(parse_xml(
        f'<w:r {NSDECL}><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
        f'<w:footnoteReference w:id="{note_id}"/></w:r>'
    ))


def add_toc_sdt(document, entries: list[str]) -> None:
    """Mục lục tự động (content control docPartGallery = Table of Contents)."""
    paragraphs = "".join(f"<w:p><w:r><w:t>{e}</w:t></w:r></w:p>" for e in entries)
    sdt = parse_xml(
        f"<w:sdt {NSDECL}><w:sdtPr><w:docPartObj><w:docPartGallery w:val=\"Table of Contents\"/>"
        f"<w:docPartUnique/></w:docPartObj></w:sdtPr><w:sdtContent>{paragraphs}</w:sdtContent></w:sdt>"
    )
    body = document.element.body
    body.insert(0, sdt)


def add_footnotes_part(path: Path, notes: dict[int, str]) -> None:
    """Thêm word/footnotes.xml + quan hệ + content type vào file đã lưu (python-docx không tạo được)."""
    footnotes = "".join(
        f'<w:footnote w:id="{i}"><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:footnote>'
        for i, text in notes.items()
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:footnotes {NSDECL}>'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/>'
        "</w:r></w:p></w:footnote>"
        f"{footnotes}</w:footnotes>"
    )
    with zipfile.ZipFile(path) as zf:
        items = {name: zf.read(name) for name in zf.namelist()}
    rels = items["word/_rels/document.xml.rels"].decode("utf-8")
    rels = rels.replace(
        "</Relationships>",
        '<Relationship Id="rIdFootnotes" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" '
        'Target="footnotes.xml"/></Relationships>',
    )
    content_types = items["[Content_Types].xml"].decode("utf-8")
    content_types = content_types.replace(
        "</Types>",
        '<Override PartName="/word/footnotes.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/></Types>',
    )
    # Word khai báo các footnote separator trong settings.xml (như file Word thật). Schema quy định
    # thứ tự phần tử: footnotePr phải đứng ngay trước compat.
    settings = items["word/settings.xml"].decode("utf-8")
    if "<w:footnotePr>" not in settings and "<w:compat>" in settings:
        settings = settings.replace(
            "<w:compat>",
            '<w:footnotePr><w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr><w:compat>',
            1,
        )
    items["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    items["[Content_Types].xml"] = content_types.encode("utf-8")
    items["word/settings.xml"] = settings.encode("utf-8")
    items["word/footnotes.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items.items():
            zf.writestr(name, data)


def build_rich_docx(path: Path) -> Path:
    """File .docx phủ gần hết trường hợp reader cần xử lý. Trả về ``path``."""
    d = docx.Document()
    d.core_properties.title = "Báo cáo thử nghiệm"
    add_toc_sdt(d, ["Chương 1 ........ 1", "Chương 2 ........ 2"])

    d.add_heading("Báo cáo quý 3", level=0)
    d.add_heading("Chương 1: Tổng quan", level=1)

    p = d.add_paragraph("Doanh thu ")
    p.add_run("tăng mạnh").bold = True
    p.add_run(" và lợi nhuận ")
    p.add_run("ổn định").italic = True
    p.add_run(". Xem ")
    add_hyperlink(p, "trang chủ", "https://example.com/bao-cao")
    p.add_run(" để biết thêm")
    add_footnote_reference(p, 1)
    p.add_run(".")

    p = d.add_paragraph("Trang hiện tại: ")
    add_field(p, "PAGE", "5")

    p = d.add_paragraph("Nội dung ")
    add_tracked_changes(p, inserted="được thêm", deleted="bị xóa")

    p = d.add_paragraph("Công thức: ")
    add_math(p, "E=mc²")

    d.add_paragraph("----------")

    d.add_heading("Chương 2: Chi tiết", level=1)
    d.add_heading("2.1 Danh sách", level=2)
    d.add_paragraph("Bước một", style="List Number")
    d.add_paragraph("Ý phụ A", style="List Bullet 2")
    d.add_paragraph("Bước hai", style="List Number")
    d.add_paragraph("Gạch đầu dòng", style="List Bullet")

    p = d.add_paragraph("Hình 1: ")
    p.add_run().add_picture(io.BytesIO(png_bytes()), width=Inches(0.5))
    p.add_run(" biểu đồ minh họa")

    p = d.add_paragraph("Ghi chú kèm hình khối")
    add_textbox(p, ["Kế hoạch", "Thực hiện"])

    table = d.add_table(rows=4, cols=3)
    for r, row in enumerate([["Khu vực", "Q1", "Q2"], ["Miền Bắc", "10", "20"], ["", "30", "40"], ["Tổng", "", "100"]]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    table.cell(1, 0).merge(table.cell(2, 0))
    table.cell(3, 0).merge(table.cell(3, 1))
    nested = table.cell(0, 0).add_table(rows=1, cols=2)
    nested.cell(0, 0).text = "lồng A"
    nested.cell(0, 1).text = "lồng B"

    d.save(path)
    add_footnotes_part(path, {1: "Số liệu chưa kiểm toán."})
    return path


def document_xml(path: Path) -> str:
    """Nội dung word/document.xml (dùng khi debug test)."""
    with zipfile.ZipFile(path) as zf:
        return re.sub(r"\s+", " ", zf.read("word/document.xml").decode("utf-8"))
