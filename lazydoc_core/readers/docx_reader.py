"""Đọc file Word (.docx, .doc) thành ``model.Document``, giữ đúng thứ tự nội dung.

Duyệt trực tiếp XML (``w:body``) thay vì API cấp cao của python-docx, để không bỏ sót những
phần mà ``paragraph.runs`` / ``doc.paragraphs`` không trả về: chữ trong hyperlink, field, tracked
changes, content control, bảng lồng, textbox.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from lazydoc_core.content_filter import is_decorative_line
from lazydoc_core.model import (
    Block,
    CellRange,
    Comment,
    Document,
    Footnotes,
    Heading,
    Image,
    ListItem,
    Paragraph,
    Section,
    ShapeText,
    Table,
    TextRun,
)
from lazydoc_core.readers.base import AssetStore, ReadOptions, ReadResult
from lazydoc_core.readers.libreoffice import converted_copy
from lazydoc_core.readers.charts import parse_chart
from lazydoc_core.readers.layout import reading_order as _reading_order
from lazydoc_core.readers.omml import omml_to_text
from lazydoc_core.readers.smartart import parse_smartart

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}


def _q(prefix: str, tag: str) -> str:
    """Tên thẻ đầy đủ dạng ``{namespace}tag``."""
    return f"{{{NS[prefix]}}}{tag}"


W_P, W_TBL, W_TR, W_TC, W_R, W_T = (_q("w", t) for t in ("p", "tbl", "tr", "tc", "r", "t"))
W_SDT, W_SDT_CONTENT = _q("w", "sdt"), _q("w", "sdtContent")
W_VAL = _q("w", "val")
R_ID, R_EMBED = _q("r", "id"), _q("r", "embed")

# Phần tử chỉ bọc run, cần đi sâu vào trong
_INLINE_WRAPPERS = {
    _q("w", t) for t in ("ins", "smartTag", "customXml", "fldSimple", "dir", "bdo", "moveTo")
}
# Nội dung bị xóa (tracked changes) — bỏ qua
_INLINE_SKIP = {_q("w", t) for t in ("del", "moveFrom")}

_TOC_GALLERY = "Table of Contents"
_LIST_STYLE_LEVEL_RE = re.compile(r"^list (?:bullet|number|continue) (\d)$", re.I)
_HEADING_STYLE_RE = re.compile(r"^heading (\d)$", re.I)
_FALSE_VALUES = {"0", "false", "off", "none"}
_NON_ORDERED_FORMATS = {"bullet", "none"}
_UNRENDERABLE_IMAGE_EXTS = {".emf", ".wmf"}
_LEVEL_REF_RE = re.compile(r"%([1-9])")
_ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
          (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
# Ký hiệu font Symbol/Wingdings (``w:sym``) hay gặp trong biểu mẫu → ký tự Unicode tương ứng
_SYMBOL_CHARS = {
    ("wingdings", 0xA8): "☐", ("wingdings", 0x6F): "☐", ("wingdings", 0x71): "☐",
    ("wingdings", 0xFE): "☑", ("wingdings", 0xFD): "☒", ("wingdings", 0xFC): "✓", ("wingdings", 0xFB): "✗",
    ("wingdings", 0x9F): "•", ("wingdings", 0xA7): "▪", ("wingdings", 0xD8): "➢", ("wingdings", 0xE0): "→",
    ("wingdings 2", 0xA3): "☐", ("wingdings 2", 0x2A): "☐", ("wingdings 2", 0x52): "☑",
    ("wingdings 2", 0x53): "☒", ("wingdings 2", 0x54): "☒", ("wingdings 2", 0x50): "✓", ("wingdings 2", 0x4F): "✗",
    ("symbol", 0xB7): "•", ("symbol", 0xD6): "√", ("symbol", 0xAE): "→", ("symbol", 0xDE): "⇒",
}


@dataclass
class _Style:
    """Thuộc tính đã giải quyết kế thừa (``basedOn``) của một style Word."""

    name: str = ""
    heading_level: int | None = None
    num_id: str | None = None
    num_level: int | None = None
    bold: bool | None = None
    italic: bool | None = None


@dataclass
class _Inline:
    """Nội dung inline của một đoạn: các run chữ + khối nổi (ảnh, textbox) gặp bên trong.

    Chữ trong shape được gom riêng (``shapes``) rồi gộp thành **một** ``ShapeText`` sắp theo vị trí
    trên trang — Word lưu shape theo thứ tự vẽ, không theo thứ tự đọc.
    """

    runs: list[TextRun] = field(default_factory=list)
    floating: list[Block] = field(default_factory=list)
    # (y, x, thứ tự gặp, các dòng chữ); y/x = None nếu shape không có tọa độ (inline, VML)
    shapes: list[tuple[int | None, int | None, int, list[str]]] = field(default_factory=list)
    shape_slot: int | None = None

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)

    def add_shape(self, texts: list[str], position: tuple[int, int] | None) -> None:
        if self.shape_slot is None:
            self.shape_slot = len(self.floating)
        y, x = position if position else (None, None)
        self.shapes.append((y, x, len(self.shapes), texts))

    def floating_blocks(self) -> list[Block]:
        """Khối nổi theo thứ tự, với chữ shape đã gộp và sắp xếp chèn vào vị trí shape đầu tiên."""
        if not self.shapes:
            return list(self.floating)
        texts = [line for *_, lines in _reading_order(self.shapes) for line in lines]
        blocks = list(self.floating)
        blocks.insert(self.shape_slot or 0, ShapeText(texts))
        return blocks


@dataclass
class _NumLevel:
    """Định nghĩa một cấp đánh số (``w:lvl``)."""

    fmt: str = "decimal"
    text: str = ""
    start: int = 1


@dataclass
class _NumInstance:
    """Một danh sách (``w:num``): trỏ tới ``w:abstractNum`` + các cấp bị ghi đè số bắt đầu."""

    abstract_id: str
    start_overrides: dict[int, int] = field(default_factory=dict)
    level_overrides: dict[int, _NumLevel] = field(default_factory=dict)


def _format_number(value: int, fmt: str) -> str:
    """Số thứ tự theo định dạng Word (``decimal``, ``lowerLetter``, ``upperRoman``...)."""
    if fmt in ("lowerLetter", "upperLetter") and value > 0:
        # Word lặp chữ sau z: y, z, aa, bb...
        letter = chr(ord("a") + (value - 1) % 26) * ((value - 1) // 26 + 1)
        return letter.upper() if fmt == "upperLetter" else letter
    if fmt in ("lowerRoman", "upperRoman") and 0 < value < 4000:
        roman, rest = "", value
        for number, symbol in _ROMAN:
            while rest >= number:
                roman, rest = roman + symbol, rest - number
        return roman.upper() if fmt == "upperRoman" else roman
    if fmt == "decimalZero":
        return f"{value:02d}"
    return str(value)  # decimal và các định dạng khác (ordinal, chữ Nhật...) → số thường


class _Numbering:
    """Tính nhãn số thứ tự thật của đoạn có đánh số (``numbering.xml``), theo thứ tự trong tài liệu.

    Bộ đếm gắn với ``abstractNum``: các ``w:num`` dùng chung một ``abstractNum`` đánh số tiếp nhau
    (như Word), trừ khi ``w:num`` có ``startOverride`` (danh sách "bắt đầu lại từ 1"). Gặp một cấp thì
    các cấp sâu hơn bắt đầu lại.
    """

    def __init__(self, abstracts: dict[str, dict[int, _NumLevel]], nums: dict[str, _NumInstance]) -> None:
        self._abstracts = abstracts
        self._nums = nums
        self._counters: dict[str, dict[int, int]] = {}
        self._started: set[str] = set()

    def levels(self, num_id: str) -> dict[int, _NumLevel] | None:
        num = self._nums.get(num_id)
        if num is None:
            return None
        return {**self._abstracts.get(num.abstract_id, {}), **num.level_overrides}

    def next_label(self, num_id: str, level: int) -> tuple[str | None, bool] | None:
        """Tăng bộ đếm cho một đoạn đánh số; trả về (nhãn, có thứ tự), None nếu không rõ định nghĩa."""
        num = self._nums.get(num_id)
        levels = self.levels(num_id)
        if num is None or levels is None:
            return None
        counters = self._counters.setdefault(num.abstract_id, {})
        if num_id not in self._started:
            self._started.add(num_id)
            for override_level, start in num.start_overrides.items():
                counters[override_level] = start - 1
                for deeper in [lv for lv in counters if lv > override_level]:
                    del counters[deeper]
        definition = levels.get(level, _NumLevel())
        counters[level] = counters.get(level, definition.start - 1) + 1
        for deeper in [lv for lv in counters if lv > level]:
            del counters[deeper]
        if definition.fmt == "bullet":
            return None, False

        def value(match: re.Match[str]) -> str:
            ref = int(match.group(1)) - 1
            ref_def = levels.get(ref, _NumLevel())
            if ref_def.fmt == "none":
                return ""
            return _format_number(counters.get(ref, ref_def.start), ref_def.fmt)

        label = " ".join(_LEVEL_REF_RE.sub(value, definition.text).split())
        return label or None, definition.fmt not in _NON_ORDERED_FORMATS


def _on(element: etree._Element | None) -> bool | None:
    """Giá trị của thuộc tính bật/tắt kiểu ``<w:b/>``, ``<w:b w:val="0"/>``; None nếu không có."""
    if element is None:
        return None
    return element.get(W_VAL, "true").lower() not in _FALSE_VALUES


class DocxReader:
    """Reader cho file Word."""

    extensions = (".docx", ".doc")

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc file Word; ``.doc`` được chuyển sang ``.docx`` bằng LibreOffice trước.

        Args:
            path: Đường dẫn file.
            assets: Nơi ghi ảnh xuất ra.
            options: Không dùng với Word (giữ cho đồng nhất giao diện reader).

        Returns:
            ReadResult gồm tài liệu và cảnh báo.
        """
        if path.suffix.lower() == ".doc":
            with converted_copy(path, "docx") as docx_path:
                result = _DocxParser(docx_path, assets).parse()
        else:
            result = _DocxParser(path, assets).parse()
        result.document.title = path.name
        result.document.source_name = path.name
        result.document.source_format = path.suffix.lower().lstrip(".")
        return result


class _DocxParser:
    """Trạng thái đọc một file .docx (styles, numbering, quan hệ, cảnh báo)."""

    def __init__(self, path: Path, assets: AssetStore) -> None:
        import docx  # import trễ: chỉ có trong venv của skill

        self._path = path
        self._assets = assets
        self._warnings: dict[str, int] = {}
        self._used_notes: list[tuple[str, str]] = []
        self._tables = 0
        self._doc = docx.Document(str(path))
        self._part = self._doc.part
        self._styles = self._load_styles()
        self._default_style = next(
            (s for s in self._styles.values() if s.name.lower() == "normal"), _Style()
        )
        self._numbering = self._load_numbering()
        self._footnotes = self._load_notes("footnotes", "footnote")
        self._endnotes = self._load_notes("endnotes", "endnote")

    # --- Kết quả ---

    def parse(self) -> ReadResult:
        body = self._doc.element.body
        changes = sum(1 for tag in (*_INLINE_SKIP, _q("w", "ins"), _q("w", "moveTo")) for _ in body.iter(tag))
        if changes:
            # Chữ chèn được lấy, chữ xóa bị bỏ = bản "chấp nhận hết" — người dùng có thể chưa đồng ý
            self._warn(
                f"Tài liệu còn {changes} thay đổi chưa chấp nhận (tracked changes) — nội dung lấy theo bản "
                "chấp nhận hết: giữ phần chèn, bỏ phần xóa"
            )
        blocks = self._body_blocks(body)
        sections = [Section(blocks=blocks)]
        if self._used_notes:
            sections.append(Section(blocks=[Footnotes(self._used_notes)]))
        metadata: dict[str, object] = {"tables": self._tables, "images": self._assets.count}
        pages = self._app_pages()
        if pages:
            metadata = {"pages": pages, **metadata}
        title = (self._doc.core_properties.title or "").strip()
        if title:
            metadata["doc_title"] = title
        document = Document(
            title=self._path.name,
            source_name=self._path.name,
            source_format="docx",
            sections=sections,
            metadata=metadata,
        )
        warnings = [f"{message} (x{count})" if count > 1 else message
                    for message, count in self._warnings.items()]
        return ReadResult(document, warnings)

    def _warn(self, message: str) -> None:
        self._warnings[message] = self._warnings.get(message, 0) + 1

    def _app_pages(self) -> int | None:
        """Số trang Word lưu trong docProps/app.xml ở lần lưu gần nhất (nếu có)."""
        try:
            with zipfile.ZipFile(self._path) as zf:
                root = etree.fromstring(zf.read("docProps/app.xml"))
        except (KeyError, zipfile.BadZipFile, etree.XMLSyntaxError, OSError):
            return None
        for element in root:
            if etree.QName(element).localname == "Pages" and (element.text or "").isdigit():
                return int(element.text)
        return None

    # --- Styles, numbering, notes ---

    def _load_styles(self) -> dict[str, _Style]:
        raw: dict[str, tuple[etree._Element, str | None]] = {}
        for style in self._doc.styles.element.findall(_q("w", "style")):
            style_id = style.get(_q("w", "styleId"))
            if style_id:
                based_on = style.find(_q("w", "basedOn"))
                raw[style_id] = (style, based_on.get(W_VAL) if based_on is not None else None)

        resolved: dict[str, _Style] = {}

        def resolve(style_id: str, depth: int = 0) -> _Style:
            if style_id in resolved:
                return resolved[style_id]
            if style_id not in raw or depth > 20:
                return _Style()
            element, parent_id = raw[style_id]
            parent = resolve(parent_id, depth + 1) if parent_id else _Style()
            name_el = element.find(_q("w", "name"))
            name = name_el.get(W_VAL, "") if name_el is not None else ""
            style = _Style(
                name=name,
                heading_level=parent.heading_level,
                num_id=parent.num_id,
                num_level=parent.num_level,
                bold=parent.bold,
                italic=parent.italic,
            )
            ppr = element.find(_q("w", "pPr"))
            if ppr is not None:
                outline = ppr.find(_q("w", "outlineLvl"))
                if outline is not None and outline.get(W_VAL, "").isdigit():
                    value = int(outline.get(W_VAL))
                    style.heading_level = value + 1 if value < 9 else None
                num_id, num_level = self._num_pr(ppr.find(_q("w", "numPr")))
                if num_id is not None:
                    style.num_id, style.num_level = num_id, num_level
            heading_match = _HEADING_STYLE_RE.match(name)
            if heading_match:
                style.heading_level = int(heading_match.group(1))
            elif name.lower() == "title":
                style.heading_level = 1
            rpr = element.find(_q("w", "rPr"))
            if rpr is not None:
                bold = _on(rpr.find(_q("w", "b")))
                italic = _on(rpr.find(_q("w", "i")))
                style.bold = bold if bold is not None else style.bold
                style.italic = italic if italic is not None else style.italic
            resolved[style_id] = style
            return style

        for style_id in raw:
            resolve(style_id)
        return resolved

    @staticmethod
    def _num_pr(num_pr: etree._Element | None) -> tuple[str | None, int | None]:
        if num_pr is None:
            return None, None
        num_id_el = num_pr.find(_q("w", "numId"))
        ilvl_el = num_pr.find(_q("w", "ilvl"))
        num_id = num_id_el.get(W_VAL) if num_id_el is not None else None
        level = ilvl_el.get(W_VAL) if ilvl_el is not None else None
        return num_id, int(level) if level and level.isdigit() else None

    def _load_numbering(self) -> _Numbering:
        """Đọc ``numbering.xml``: định nghĩa từng cấp (định dạng, mẫu nhãn ``%1.%2``, số bắt đầu)."""
        try:
            numbering = self._part.numbering_part.element
        except (KeyError, NotImplementedError):
            return _Numbering({}, {})
        abstracts: dict[str, dict[int, _NumLevel]] = {}
        style_links: dict[str, str] = {}
        for abstract_num in numbering.findall(_q("w", "abstractNum")):
            abstract_id = abstract_num.get(_q("w", "abstractNumId"), "")
            abstracts[abstract_id] = self._num_levels(abstract_num)
            link = abstract_num.find(_q("w", "numStyleLink"))
            if link is not None:
                style_links[abstract_id] = link.get(W_VAL, "")
        nums: dict[str, _NumInstance] = {}
        for num in numbering.findall(_q("w", "num")):
            abstract_ref = num.find(_q("w", "abstractNumId"))
            if abstract_ref is None:
                continue
            instance = _NumInstance(abstract_ref.get(W_VAL, ""))
            for override in num.findall(_q("w", "lvlOverride")):
                ilvl = override.get(_q("w", "ilvl"), "")
                if not ilvl.isdigit():
                    continue
                start = override.find(_q("w", "startOverride"))
                if start is not None and start.get(W_VAL, "").isdigit():
                    instance.start_overrides[int(ilvl)] = int(start.get(W_VAL))
                instance.level_overrides.update(self._num_levels(override))
            nums[num.get(_q("w", "numId"), "")] = instance
        # abstractNum chỉ trỏ tới list style (numStyleLink) → dùng định nghĩa của num mà style đó gắn
        for abstract_id, style_id in style_links.items():
            linked_num = nums.get(self._styles.get(style_id, _Style()).num_id or "")
            if linked_num is not None and linked_num.abstract_id != abstract_id:
                abstracts[abstract_id] = abstracts.get(linked_num.abstract_id, {})
        return _Numbering(abstracts, nums)

    @staticmethod
    def _num_levels(parent: etree._Element) -> dict[int, _NumLevel]:
        levels: dict[int, _NumLevel] = {}
        for lvl in parent.findall(_q("w", "lvl")):
            ilvl = lvl.get(_q("w", "ilvl"), "0")
            if not ilvl.isdigit():
                continue
            fmt = lvl.find(_q("w", "numFmt"))
            text = lvl.find(_q("w", "lvlText"))
            start = lvl.find(_q("w", "start"))
            levels[int(ilvl)] = _NumLevel(
                fmt=fmt.get(W_VAL, "decimal") if fmt is not None else "decimal",
                text=text.get(W_VAL, "") if text is not None else "",
                start=int(start.get(W_VAL)) if start is not None and start.get(W_VAL, "").isdigit() else 1,
            )
        return levels

    def _num_label(self, style: _Style, ppr: etree._Element | None) -> tuple[int, str | None, bool] | None:
        """Đoạn có đánh số → (cấp, nhãn số thứ tự, có thứ tự); None nếu đoạn không đánh số.

        Mỗi lần gọi tăng bộ đếm — gọi đúng một lần cho mỗi đoạn, theo thứ tự trong tài liệu.
        """
        num_id, num_level = style.num_id, style.num_level
        if ppr is not None:
            direct_id, direct_level = self._num_pr(ppr.find(_q("w", "numPr")))
            if direct_id is not None:
                num_id = direct_id
                num_level = direct_level if direct_level is not None else num_level
        if not num_id or num_id == "0":
            return None
        # Thiếu ilvl → Word dùng cấp 0 của định nghĩa đánh số; cấp thụt lề hiển thị thì suy từ tên style
        # ("List Bullet 2" → cấp 1)
        level = num_level
        if level is None:
            match = _LIST_STYLE_LEVEL_RE.match(style.name)
            level = int(match.group(1)) - 1 if match else 0
        numbered = self._numbering.next_label(num_id, num_level or 0)
        if numbered is None:
            return level, None, False
        label, ordered = numbered
        return level, label, ordered

    def _load_notes(self, reltype_suffix: str, tag: str) -> dict[str, str]:
        """Đọc footnotes/endnotes part: id → nội dung chữ."""
        notes: dict[str, str] = {}
        for rel in self._part.rels.values():
            if rel.is_external or not rel.reltype.endswith("/" + reltype_suffix):
                continue
            root = etree.fromstring(rel.target_part.blob)
            for note in root.findall(_q("w", tag)):
                if note.get(_q("w", "type")) in ("separator", "continuationSeparator", "continuationNotice"):
                    continue
                # Chỉ lấy chữ (không đi qua _inline để không xuất ảnh mồ côi từ chú thích)
                texts = ["".join(t.text or "" for t in p.iter(W_T)).strip() for p in note.iter(W_P)]
                notes[note.get(_q("w", "id"), "")] = " ".join(t for t in texts if t)
        return notes

    # --- Thân văn bản ---

    def _body_blocks(self, container: etree._Element) -> list[Block]:
        blocks: list[Block] = []
        for child in container:
            if child.tag == W_P:
                blocks.extend(self._paragraph_blocks(child))
            elif child.tag == W_TBL:
                blocks.extend(self._table_blocks(child))
            elif child.tag == W_SDT:
                if self._is_toc_sdt(child):
                    continue
                content = child.find(W_SDT_CONTENT)
                if content is not None:
                    blocks.extend(self._body_blocks(content))
            elif child.tag == _q("w", "customXml"):
                blocks.extend(self._body_blocks(child))
        return blocks

    @staticmethod
    def _is_toc_sdt(sdt: etree._Element) -> bool:
        """Content control mục lục tự động — trùng với heading nên bỏ qua."""
        gallery = sdt.find(f"{_q('w', 'sdtPr')}/{_q('w', 'docPartObj')}/{_q('w', 'docPartGallery')}")
        return gallery is not None and gallery.get(W_VAL) == _TOC_GALLERY

    def _paragraph_style(self, p: etree._Element) -> tuple[_Style, etree._Element | None]:
        ppr = p.find(_q("w", "pPr"))
        if ppr is not None:
            p_style = ppr.find(_q("w", "pStyle"))
            if p_style is not None:
                return self._styles.get(p_style.get(W_VAL, ""), self._default_style), ppr
        return self._default_style, ppr

    def _paragraph_blocks(self, p: etree._Element) -> list[Block]:
        style, ppr = self._paragraph_style(p)
        if style.name.lower().startswith("toc "):
            return []
        inline = self._inline(p, style)
        # Đoạn đánh số rỗng vẫn chiếm một số thứ tự trong Word → luôn tăng bộ đếm
        numbered = self._num_label(style, ppr)
        blocks: list[Block] = []
        text = inline.text
        if text.strip() and not is_decorative_line(text):
            heading_level = style.heading_level
            if ppr is not None:
                outline = ppr.find(_q("w", "outlineLvl"))
                if outline is not None and outline.get(W_VAL, "").isdigit():
                    value = int(outline.get(W_VAL))
                    heading_level = value + 1 if value < 9 else None
            if heading_level:
                label = numbered[1] if numbered else None
                blocks.append(Heading(" ".join(f"{label or ''} {text}".split()), heading_level))
            elif numbered is not None:
                level, label, ordered = numbered
                blocks.append(ListItem(inline.runs, level=level, ordered=ordered, label=label if ordered else None))
            else:
                blocks.append(Paragraph(inline.runs))
        blocks.extend(inline.floating_blocks())
        return blocks

    # --- Inline ---

    def _inline(self, p: etree._Element, style: _Style | None = None) -> _Inline:
        if style is None:
            style, _ = self._paragraph_style(p)
        inline = _Inline()
        self._collect(p, inline, style, link=None)
        return inline

    def _collect(self, element: etree._Element, inline: _Inline, style: _Style, link: str | None) -> None:
        for child in element:
            tag = child.tag
            if tag == W_R:
                self._run(child, inline, style, link)
            elif tag == _q("w", "hyperlink"):
                self._collect(child, inline, style, self._hyperlink_url(child) or link)
            elif tag in _INLINE_WRAPPERS:
                self._collect(child, inline, style, link)
            elif tag == W_SDT:
                content = child.find(W_SDT_CONTENT)
                if content is not None:
                    self._collect(content, inline, style, link)
            elif tag in (_q("m", "oMath"), _q("m", "oMathPara")):
                math_text = omml_to_text(child)
                if math_text.strip():
                    inline.runs.append(TextRun(math_text))
                    self._warn("Công thức toán được chuyển sang dạng chữ tuyến tính (vd (a+b)/c, √x, x^2)")
            # _INLINE_SKIP (nội dung đã xóa), bookmark, proofErr, pPr... → bỏ qua

    def _hyperlink_url(self, hyperlink: etree._Element) -> str | None:
        rel_id = hyperlink.get(R_ID)
        if not rel_id:
            return None
        rel = self._part.rels.get(rel_id)
        return rel.target_ref if rel is not None and rel.is_external else None

    def _run(self, run: etree._Element, inline: _Inline, style: _Style, link: str | None) -> None:
        bold, italic = self._run_format(run, style)
        for child in run:
            tag = child.tag
            text = None
            if tag == W_T:
                text = child.text or ""
            elif tag in (_q("w", "tab"), _q("w", "ptab")):
                text = "\t"
            elif tag == _q("w", "br"):
                # Ngắt trang/cột không mang nghĩa trong markdown
                text = "\n" if child.get(_q("w", "type"), "textWrapping") == "textWrapping" else None
            elif tag == _q("w", "cr"):
                text = "\n"
            elif tag == _q("w", "noBreakHyphen"):
                text = "-"
            elif tag == _q("w", "sym"):
                text = self._symbol(child)
            elif tag in (_q("w", "footnoteReference"), _q("w", "endnoteReference")):
                text = self._note_marker(child, is_footnote=tag == _q("w", "footnoteReference"))
            elif tag in (_q("w", "drawing"), _q("w", "pict"), _q("w", "object")):
                if tag == _q("w", "object"):
                    self._warn("Có đối tượng nhúng (OLE) — chỉ lấy được ảnh xem trước")
                self._graphic(child, inline)
            elif tag == _q("mc", "AlternateContent"):
                self._alternate_content(child, inline)
            if text:
                inline.runs.append(TextRun(text, bold=bold, italic=italic, link=link))

    def _symbol(self, sym: etree._Element) -> str | None:
        """Ký hiệu font Symbol/Wingdings (``w:sym``, vd ô đánh dấu ☐/☑ trong biểu mẫu) → ký tự Unicode."""
        font = (sym.get(_q("w", "font")) or "").strip().lower()
        try:
            code = int(sym.get(_q("w", "char"), ""), 16)
        except ValueError:
            return None
        # Mã ký hiệu thường nằm ở vùng riêng F0xx (= F000 + mã trong font)
        char = _SYMBOL_CHARS.get((font, code - 0xF000 if code >= 0xF000 else code))
        if char is None:
            self._warn("Có ký hiệu font Symbol/Wingdings không chuyển được sang chữ — đã bỏ qua")
        return char

    def _run_format(self, run: etree._Element, style: _Style) -> tuple[bool, bool]:
        """Đậm/nghiêng của run: định dạng trực tiếp > character style > paragraph style."""
        rpr = run.find(_q("w", "rPr"))
        bold = italic = None
        char_style = _Style()
        if rpr is not None:
            bold = _on(rpr.find(_q("w", "b")))
            italic = _on(rpr.find(_q("w", "i")))
            r_style = rpr.find(_q("w", "rStyle"))
            if r_style is not None:
                char_style = self._styles.get(r_style.get(W_VAL, ""), _Style())
        for fallback in (char_style, style):
            bold = fallback.bold if bold is None else bold
            italic = fallback.italic if italic is None else italic
        return bool(bold), bool(italic)

    def _note_marker(self, reference: etree._Element, is_footnote: bool) -> str:
        note_id = reference.get(_q("w", "id"), "")
        notes = self._footnotes if is_footnote else self._endnotes
        marker_id = note_id if is_footnote else f"n{note_id}"
        if note_id in notes and all(existing != marker_id for existing, _ in self._used_notes):
            self._used_notes.append((marker_id, notes[note_id]))
        return f"[^{marker_id}]"

    def _alternate_content(self, alternate: etree._Element, inline: _Inline) -> None:
        """Chỉ đọc **một** nhánh (Choice nếu có, không thì Fallback) — tránh lấy trùng textbox/ảnh."""
        branch = alternate.find(_q("mc", "Choice"))
        if branch is None or len(branch) == 0:
            branch = alternate.find(_q("mc", "Fallback"))
        if branch is None:
            return
        for child in branch:
            if child.tag in (_q("w", "drawing"), _q("w", "pict"), _q("w", "object")):
                self._graphic(child, inline)
            elif child.tag == W_R:
                self._run(child, inline, _Style(), None)

    # --- Ảnh, textbox, biểu đồ ---

    def _graphic(self, element: etree._Element, inline: _Inline) -> None:
        """Xử lý drawing/VML: xuất ảnh, lấy chữ textbox, đánh dấu biểu đồ/SmartArt."""
        alt = ""
        doc_pr = element.find(f".//{_q('wp', 'docPr')}")
        if doc_pr is not None:
            alt = (doc_pr.get("descr") or doc_pr.get("title") or "").strip()

        for blip in element.iter(_q("a", "blip")):
            if blip.get(R_EMBED):
                self._export_image(blip.get(R_EMBED), alt, inline)
            elif blip.get(_q("r", "link")):
                self._warn("Bỏ qua ảnh liên kết tới file bên ngoài")
        for image_data in element.iter(_q("v", "imagedata")):
            if image_data.get(R_ID):
                self._export_image(image_data.get(R_ID), alt or image_data.get(_q("o", "title"), ""), inline)

        txbx_contents = [c for tag in (_q("wps", "txbx"), _q("v", "textbox"))
                         for box in element.iter(tag)
                         for c in box.iter(_q("w", "txbxContent"))]
        texts = []
        for content in txbx_contents:
            for p in content.iter(W_P):
                text = self._inline(p).text.strip()
                if text:
                    texts.append(text)
        if texts:
            inline.add_shape(texts, self._anchor_position(element))

        for chart_ref in element.iter(_q("c", "chart")):
            blob = self._related_blob(chart_ref.get(R_ID))
            chart, chart_warnings = parse_chart(blob) if blob else (None, ["Không đọc được biểu đồ"])
            for message in chart_warnings:
                self._warn(message)
            inline.floating.append(chart or Comment("biểu đồ: không đọc được số liệu"))
        for rel_ids in element.iter(_q("dgm", "relIds")):
            blob = self._related_blob(rel_ids.get(_q("r", "dm")))
            nodes = parse_smartart(blob) if blob else []
            if nodes:
                inline.floating.append(
                    ShapeText([text for _, text in nodes], levels=[level for level, _ in nodes], label="SmartArt")
                )
            else:
                self._warn("Có SmartArt không đọc được chữ")

    def _related_blob(self, rel_id: str | None) -> bytes | None:
        """Nội dung part nội bộ theo id quan hệ của document part (None nếu không có/liên kết ngoài)."""
        rel = self._part.rels.get(rel_id) if rel_id else None
        if rel is None or rel.is_external:
            return None
        return rel.target_part.blob

    @staticmethod
    def _anchor_position(element: etree._Element) -> tuple[int, int] | None:
        """Tọa độ (y, x) EMU của shape nổi (``wp:anchor``); None nếu shape inline hoặc không rõ."""
        anchor = element.find(f".//{_q('wp', 'anchor')}")
        if anchor is None:
            return None
        offsets = []
        for axis in ("positionV", "positionH"):
            offset = anchor.find(f"{_q('wp', axis)}/{_q('wp', 'posOffset')}")
            text = (offset.text or "").strip() if offset is not None else ""
            if not text.lstrip("-").isdigit():
                return None
            offsets.append(int(text))
        return offsets[0], offsets[1]

    def _export_image(self, rel_id: str, alt: str, inline: _Inline) -> None:
        rel = self._part.rels.get(rel_id)
        if rel is None or rel.is_external:
            self._warn("Bỏ qua ảnh liên kết tới file bên ngoài")
            return
        target = rel.target_part
        ext = Path(str(target.partname)).suffix.lower() or ".bin"
        if ext in _UNRENDERABLE_IMAGE_EXTS:
            self._warn("Có ảnh EMF/WMF — đã xuất file nhưng trình xem markdown thường không hiển thị được")
        link = self._assets.add(target.blob, ext, key=str(target.partname))
        inline.floating.append(Image(link, alt))

    # --- Bảng ---

    def _table_blocks(self, tbl: etree._Element) -> list[Block]:
        self._tables += 1
        rows: list[list[str]] = []
        merges: list[CellRange] = []
        floating: list[Block] = []
        # Cột bắt đầu → [hàng đầu, cột, số cột gộp ngang, hàng cuối] của vùng gộp dọc đang mở
        open_vertical: dict[int, list[int]] = {}

        def close(col: int) -> None:
            start_row, start_col, span, end_row = open_vertical.pop(col)
            if end_row > start_row or span > 1:
                merges.append(CellRange(start_row, start_col, end_row, start_col + span - 1))

        for row_index, tr in enumerate(self._rows(tbl)):
            row: list[str] = []
            col = self._grid_skip(tr, "gridBefore")
            row.extend([""] * col)
            for tc in self._cells(tr):
                tc_pr = tc.find(_q("w", "tcPr"))
                span = 1
                v_merge = None
                if tc_pr is not None:
                    grid_span = tc_pr.find(_q("w", "gridSpan"))
                    if grid_span is not None and grid_span.get(W_VAL, "").isdigit():
                        span = max(int(grid_span.get(W_VAL)), 1)
                    v_merge = tc_pr.find(_q("w", "vMerge"))
                is_continue = v_merge is not None and v_merge.get(W_VAL, "continue") != "restart"
                if is_continue:
                    row.extend([""] * span)
                    if col in open_vertical:
                        open_vertical[col][3] = row_index
                else:
                    if col in open_vertical:
                        close(col)
                    text = self._cell_text(tc, floating)
                    row.extend([text] + [""] * (span - 1))
                    if v_merge is not None:
                        open_vertical[col] = [row_index, col, span, row_index]
                    elif span > 1:
                        merges.append(CellRange(row_index, col, row_index, col + span - 1))
                col += span
            rows.append(row)
        for col in list(open_vertical):
            close(col)
        return [Table(rows=rows, merges=merges), *floating]

    @staticmethod
    def _rows(tbl: etree._Element) -> list[etree._Element]:
        """Các hàng trực tiếp của bảng (không lấy hàng của bảng lồng), kể cả hàng trong content control."""
        rows = []
        for child in tbl:
            if child.tag == W_TR:
                rows.append(child)
            elif child.tag in (W_SDT, _q("w", "customXml")):
                content = child.find(W_SDT_CONTENT) if child.tag == W_SDT else child
                if content is not None:
                    rows.extend(c for c in content if c.tag == W_TR)
        return rows

    @staticmethod
    def _grid_skip(tr: etree._Element, tag: str) -> int:
        element = tr.find(f"{_q('w', 'trPr')}/{_q('w', tag)}")
        value = element.get(W_VAL, "0") if element is not None else "0"
        return int(value) if value.isdigit() else 0

    @staticmethod
    def _cells(tr: etree._Element) -> list[etree._Element]:
        """Các ô của hàng, kể cả ô nằm trong content control."""
        cells = []
        for child in tr:
            if child.tag == W_TC:
                cells.append(child)
            elif child.tag == W_SDT:
                content = child.find(W_SDT_CONTENT)
                if content is not None:
                    cells.extend(c for c in content if c.tag == W_TC)
        return cells

    def _cell_text(self, tc: etree._Element, floating: list[Block]) -> str:
        """Chữ trong ô: mỗi đoạn một dòng; bảng lồng được làm phẳng (mỗi hàng một dòng)."""
        lines: list[str] = []
        for child in tc:
            if child.tag == W_P:
                style, ppr = self._paragraph_style(child)
                inline = self._inline(child, style)
                numbered = self._num_label(style, ppr)
                floating.extend(inline.floating_blocks())
                if inline.text.strip():
                    label = numbered[1] if numbered else None
                    lines.append(f"{label} {inline.text.strip()}" if label else inline.text.strip())
            elif child.tag == W_TBL:
                nested = self._table_blocks(child)
                self._tables -= 1  # bảng lồng không tính là bảng riêng
                table = nested[0]
                floating.extend(nested[1:])
                if isinstance(table, Table):
                    # Ô gộp của bảng lồng chỉ có giá trị ở ô đầu → mỗi giá trị xuất hiện một lần
                    for nested_row in table.rows:
                        cells = [c.strip() for c in nested_row if c.strip()]
                        if cells:
                            lines.append(" · ".join(cells))
        return "\n".join(lines)
