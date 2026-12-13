"""Đọc file PowerPoint (.pptx, .ppt) thành ``model.Document`` — mỗi slide một section.

Phân loại chữ trên slide:
- Placeholder (tiêu đề, nội dung) và textbox → **nội dung**: đoạn văn hoặc bullet nhiều cấp.
- Shape hình học có chữ (hình chữ nhật, mũi tên...) → **sơ đồ**: gộp vào một khối "Hình khối" kèm
  quan hệ connector ``A → B``.
Các khối trên slide sắp theo vị trí đọc (trên→dưới, trái→phải); speaker notes nằm cuối slide.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from lazydoc_core.model import (
    Block,
    CellRange,
    Comment,
    Document,
    Image,
    ListItem,
    Notes,
    Paragraph,
    Section,
    ShapeText,
    Table,
    TextRun,
)
from lazydoc_core.readers.base import AssetStore, ReadOptions, ReadResult
from lazydoc_core.readers.charts import parse_chart
from lazydoc_core.readers.layout import reading_order
from lazydoc_core.readers.libreoffice import converted_copy
from lazydoc_core.readers.omml import omml_to_text
from lazydoc_core.readers.smartart import parse_smartart

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}


def _q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


_TITLE_TYPES = {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}
# Placeholder lặp lại từ master/layout, không phải nội dung riêng của slide
_SKIP_PLACEHOLDERS = {"FOOTER", "SLIDE_NUMBER", "DATE", "HEADER"}
# Placeholder nội dung mặc định có bullet (theo body style của master)
_BULLETED_PLACEHOLDERS = {"BODY", "OBJECT", "VERTICAL_BODY", "VERTICAL_OBJECT"}
_TRUE_VALUES = {"1", "true", "on"}


@dataclass
class _Slide:
    """Nội dung đang gom của một slide."""

    items: list[tuple[int | None, int | None, int, Block]] = field(default_factory=list)
    # (y, x, thứ tự, id shape, chữ) của shape hình học
    shapes: list[tuple[int | None, int | None, int, tuple[str, str]]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)

    def add(self, top: int | None, left: int | None, block: Block) -> None:
        self.items.append((top, left, len(self.items), block))


class PptxReader:
    """Reader cho file PowerPoint."""

    extensions = (".pptx", ".ppt")

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc file PowerPoint; ``.ppt`` được chuyển sang ``.pptx`` bằng LibreOffice trước.

        Args:
            path: Đường dẫn file.
            assets: Nơi ghi ảnh xuất ra.
            options: Không dùng với PowerPoint.
        """
        if path.suffix.lower() == ".ppt":
            with converted_copy(path, "pptx") as pptx_path:
                result = _PptxParser(pptx_path, assets).parse()
        else:
            result = _PptxParser(path, assets).parse()
        result.document.title = path.name
        result.document.source_name = path.name
        result.document.source_format = path.suffix.lower().lstrip(".")
        return result


class _PptxParser:
    def __init__(self, path: Path, assets: AssetStore) -> None:
        from pptx import Presentation  # import trễ: chỉ có trong venv của skill

        self._path = path
        self._assets = assets
        self._presentation = Presentation(str(path))
        self._warnings: dict[str, int] = {}

    def _warn(self, message: str) -> None:
        self._warnings[message] = self._warnings.get(message, 0) + 1

    def parse(self) -> ReadResult:
        sections: list[Section] = []
        hidden: list[int] = []
        for number, slide in enumerate(self._presentation.slides, start=1):
            is_hidden = slide._element.get("show") in ("0", "false")
            if is_hidden:
                hidden.append(number)
            sections.append(self._slide_section(number, slide, is_hidden))
        metadata: dict[str, object] = {"slides": len(sections), "images": self._assets.count}
        if hidden:
            metadata["hidden_slides"] = hidden
        document = Document(
            title=self._path.name,
            source_name=self._path.name,
            source_format="pptx",
            sections=sections,
            metadata=metadata,
        )
        warnings = [f"{m} (x{n})" if n > 1 else m for m, n in self._warnings.items()]
        return ReadResult(document, warnings)

    # --- Slide ---

    def _slide_section(self, number: int, slide, is_hidden: bool) -> Section:
        title = ""
        state = _Slide()
        for shape in slide.shapes:
            placeholder = _placeholder_type(shape)
            if placeholder in _TITLE_TYPES and not title and shape.has_text_frame:
                title = " ".join(shape.text_frame.text.split())
                continue
            self._shape(shape, slide, state, placeholder)

        blocks = [block for *_, block in reading_order(state.items)]
        shape_block = self._shape_block(state)
        if shape_block is not None:
            top, left, block = shape_block
            # Chèn khối sơ đồ vào đúng vị trí của shape đầu tiên theo thứ tự đọc
            ordered = reading_order(state.items + [(top, left, len(state.items), block)])
            blocks = [b for *_, b in ordered]
        notes = self._notes(slide)
        if notes:
            blocks.append(notes)

        heading = f"Slide {number}: {title}" if title else f"Slide {number}"
        if is_hidden:
            heading += " (ẩn)"
        return Section(title=heading, blocks=blocks or [Comment("slide không có nội dung")], kind="slide")

    def _shape(self, shape, slide, state: _Slide, placeholder: str | None) -> None:
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        if placeholder in _SKIP_PLACEHOLDERS:
            return
        element = shape._element
        top, left = shape.top, shape.left
        shape_type = shape.shape_type
        if shape_type == MSO_SHAPE_TYPE.GROUP:
            for child in shape.shapes:
                self._shape(child, slide, state, _placeholder_type(child))
            return
        if element.tag == _q("p", "cxnSp"):
            start = element.find(f".//{_q('a', 'stCxn')}")
            end = element.find(f".//{_q('a', 'endCxn')}")
            if start is not None and end is not None:
                state.links.append((start.get("id", ""), end.get("id", "")))
            return
        if element.tag == _q("p", "pic"):
            self._picture(shape, element, slide, state, top, left)
            return
        if element.tag == _q("p", "graphicFrame"):
            self._graphic_frame(element, slide, state, top, left)
            return
        if not shape.has_text_frame:
            return
        tx_body = element.find(f".//{_q('p', 'txBody')}")
        if tx_body is None:
            return
        is_text_box = element.find(f".//{_q('p', 'cNvSpPr')}[@txBox='1']") is not None
        if placeholder is None and not is_text_box:
            # Shape hình học có chữ → sơ đồ
            text = "\n".join(
                "".join(run.text for run in runs).strip()
                for _, _, runs in self._paragraphs(tx_body, slide)
                if "".join(run.text for run in runs).strip()
            )
            if text:
                c_nv_pr = element.find(f".//{_q('p', 'cNvPr')}")
                shape_id = c_nv_pr.get("id", "") if c_nv_pr is not None else ""
                state.shapes.append((top, left, len(state.shapes), (shape_id, text)))
            return
        bulleted_default = placeholder in _BULLETED_PLACEHOLDERS
        for level, bullet, runs in self._paragraphs(tx_body, slide):
            if not "".join(run.text for run in runs).strip():
                continue
            is_bullet = bullet in ("bullet", "number") or (bullet is None and bulleted_default)
            if is_bullet:
                state.add(top, left, ListItem(runs, level=level, ordered=bullet == "number"))
            else:
                state.add(top, left, Paragraph(runs))

    @staticmethod
    def _shape_block(state: _Slide) -> tuple[int | None, int | None, ShapeText] | None:
        if not state.shapes:
            return None
        ordered = reading_order(state.shapes)
        text_by_id = {shape_id: text for *_, (shape_id, text) in ordered}
        links = [(text_by_id[a], text_by_id[b]) for a, b in state.links if a in text_by_id and b in text_by_id]
        first = ordered[0]
        return first[0], first[1], ShapeText([text for *_, (_, text) in ordered], links)

    # --- Chữ ---

    def _paragraphs(self, tx_body: etree._Element, slide) -> list[tuple[int, str | None, list[TextRun]]]:
        """Các đoạn trong text body: (cấp, kiểu bullet tường minh hoặc None nếu kế thừa, các run)."""
        result = []
        for paragraph in tx_body.findall(_q("a", "p")):
            ppr = paragraph.find(_q("a", "pPr"))
            level = int(ppr.get("lvl", "0")) if ppr is not None and ppr.get("lvl", "0").isdigit() else 0
            bullet = None
            if ppr is not None:
                if ppr.find(_q("a", "buNone")) is not None:
                    bullet = "none"
                elif ppr.find(_q("a", "buAutoNum")) is not None:
                    bullet = "number"
                elif ppr.find(_q("a", "buChar")) is not None or ppr.find(_q("a", "buBlip")) is not None:
                    bullet = "bullet"
            result.append((level, bullet, self._runs(paragraph, slide)))
        return result

    def _runs(self, paragraph: etree._Element, slide) -> list[TextRun]:
        runs: list[TextRun] = []
        for child in paragraph:
            tag = child.tag
            if tag in (_q("a", "r"), _q("a", "fld")):
                rpr = child.find(_q("a", "rPr"))
                bold = italic = False
                link = None
                if rpr is not None:
                    bold = rpr.get("b", "0").lower() in _TRUE_VALUES
                    italic = rpr.get("i", "0").lower() in _TRUE_VALUES
                    click = rpr.find(_q("a", "hlinkClick"))
                    if click is not None:
                        link = self._external_url(slide, click.get(_q("r", "id")))
                text = child.findtext(_q("a", "t"), default="")
                if text:
                    runs.append(TextRun(text, bold=bold, italic=italic, link=link))
            elif tag == _q("a", "br"):
                runs.append(TextRun("\n"))
            elif tag == _q("mc", "AlternateContent"):
                math = child.find(f".//{_q('m', 'oMath')}")
                if math is not None:
                    runs.append(TextRun(omml_to_text(math)))
                    self._warn("Công thức toán được chuyển sang dạng chữ tuyến tính (vd (a+b)/c, √x, x^2)")
        return runs

    @staticmethod
    def _external_url(slide, rel_id: str | None) -> str | None:
        rel = slide.part.rels.get(rel_id) if rel_id else None
        return rel.target_ref if rel is not None and rel.is_external else None

    # --- Ảnh, bảng, biểu đồ, SmartArt ---

    def _related_blob(self, slide, rel_id: str | None) -> tuple[bytes, str] | None:
        rel = slide.part.rels.get(rel_id) if rel_id else None
        if rel is None or rel.is_external:
            return None
        return rel.target_part.blob, str(rel.target_part.partname)

    def _picture(self, shape, element, slide, state: _Slide, top, left) -> None:
        nv_pr = element.find(f".//{_q('p', 'nvPr')}")
        if nv_pr is not None and any(
            etree.QName(child).localname in ("videoFile", "audioFile", "quickTimeFile")
            for child in nv_pr.iter()
        ):
            state.add(top, left, Comment(f"media: {shape.name}"))
            self._warn("Có video/âm thanh trên slide — chỉ ghi nhận vị trí, không trích xuất nội dung")
            return
        blip = element.find(f".//{_q('a', 'blip')}")
        related = self._related_blob(slide, blip.get(_q("r", "embed")) if blip is not None else None)
        if related is None:
            self._warn("Bỏ qua ảnh liên kết tới file bên ngoài")
            return
        blob, partname = related
        c_nv_pr = element.find(f".//{_q('p', 'cNvPr')}")
        alt = (c_nv_pr.get("descr") or "").strip() if c_nv_pr is not None else ""
        link = self._assets.add(blob, Path(partname).suffix.lower() or ".bin", key=partname)
        state.add(top, left, Image(link, alt))

    def _graphic_frame(self, element, slide, state: _Slide, top, left) -> None:
        table = element.find(f".//{_q('a', 'tbl')}")
        if table is not None:
            state.add(top, left, self._table(table, slide))
            return
        chart_ref = element.find(f".//{_q('c', 'chart')}")
        if chart_ref is not None:
            related = self._related_blob(slide, chart_ref.get(_q("r", "id")))
            chart, warnings = parse_chart(related[0]) if related else (None, ["Không đọc được biểu đồ"])
            for message in warnings:
                self._warn(message)
            state.add(top, left, chart or Comment("biểu đồ: không đọc được số liệu"))
            return
        smartart_ref = element.find(f".//{_q('dgm', 'relIds')}")
        if smartart_ref is not None:
            related = self._related_blob(slide, smartart_ref.get(_q("r", "dm")))
            nodes = parse_smartart(related[0]) if related else []
            if nodes:
                state.add(top, left, ShapeText(
                    [text for _, text in nodes], levels=[level for level, _ in nodes], label="SmartArt",
                ))
            else:
                self._warn("Có SmartArt không đọc được chữ")
            return
        if element.find(f".//{_q('p', 'oleObj')}") is not None:
            state.add(top, left, Comment("đối tượng nhúng (OLE)"))
            self._warn("Có đối tượng nhúng (OLE) trên slide — không trích xuất nội dung")

    def _table(self, table: etree._Element, slide) -> Table:
        rows: list[list[str]] = []
        merges: list[CellRange] = []
        for r, tr in enumerate(table.findall(_q("a", "tr"))):
            row = []
            for c, tc in enumerate(tr.findall(_q("a", "tc"))):
                is_continuation = tc.get("hMerge") in ("1", "true") or tc.get("vMerge") in ("1", "true")
                text = ""
                if not is_continuation:
                    tx_body = tc.find(_q("a", "txBody"))
                    if tx_body is not None:
                        lines = ["".join(run.text for run in runs).strip() for _, _, runs in self._paragraphs(tx_body, slide)]
                        text = "\n".join(line for line in lines if line)
                    col_span = int(tc.get("gridSpan", "1"))
                    row_span = int(tc.get("rowSpan", "1"))
                    if col_span > 1 or row_span > 1:
                        merges.append(CellRange(r, c, r + row_span - 1, c + col_span - 1))
                row.append(text)
            rows.append(row)
        tbl_pr = table.find(_q("a", "tblPr"))
        has_header = tbl_pr is not None and tbl_pr.get("firstRow") in ("1", "true")
        return Table(rows=rows, merges=merges, has_header=has_header or len(rows) == 1)

    # --- Notes ---

    def _notes(self, slide) -> Notes | None:
        if not slide.has_notes_slide:
            return None
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            return None
        paragraphs = [
            Paragraph(runs) for _, _, runs in self._paragraphs(frame._txBody, slide.notes_slide)
            if "".join(run.text for run in runs).strip()
        ]
        return Notes(paragraphs) if paragraphs else None


def _placeholder_type(shape) -> str | None:
    """Tên loại placeholder (vd ``TITLE``, ``BODY``); None nếu không phải placeholder."""
    if not shape.is_placeholder:
        return None
    try:
        return shape.placeholder_format.type.name
    except (AttributeError, ValueError):
        return "OBJECT"
