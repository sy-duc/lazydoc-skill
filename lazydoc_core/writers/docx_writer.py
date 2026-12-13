"""Writer cho Word (.docx, .doc → .docx) — dịch từng đoạn, giữ định dạng xen giữa đoạn.

Sửa các lỗi của writer tool cũ (design mục 8.3):
- W1 gộp mọi run vào run đầu → mất đậm/nghiêng giữa đoạn: nay dùng **tag inline** ``⟦n⟧…⟦/n⟧``.
- W2/W3 ``Run.text = ...`` xóa ảnh inline, field, footnote reference: nay mọi phần tử không phải chữ là
  placeholder ``⟦xN⟧``, được **giữ nguyên** và đặt lại theo vị trí tag trong bản dịch.
- W4 bỏ sót chữ trong hyperlink: hyperlink là ``⟦aN⟧…⟦/aN⟧``, chữ bên trong được dịch.
- W5 bỏ sót bảng lồng: duyệt **mọi** ``w:p`` ở tầng XML (thân, header, footer, footnote, endnote,
  bảng lồng, textbox cả nhánh ``mc:Choice`` lẫn ``mc:Fallback``).

Kiểm tra bất biến sau khi ghi: số ảnh, field, hyperlink, footnote reference, công thức... ở file đích
phải bằng file gốc.
"""

from __future__ import annotations

import copy
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from lazydoc_core.readers.libreoffice import converted_copy
from lazydoc_core.translate import tags
from lazydoc_core.writers.base import FileWriter, TranslateFn
from lazydoc_core.writers.drawingml import translate_tree
from lazydoc_core.writers.package import edit_xml_parts

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "xml": "http://www.w3.org/XML/1998/namespace",
}


def _q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


W_P, W_R, W_T, W_RPR, W_PPR = (_q("w", t) for t in ("p", "r", "t", "rPr", "pPr"))
W_HYPERLINK = _q("w", "hyperlink")
W_SDT, W_SDT_CONTENT = _q("w", "sdt"), _q("w", "sdtContent")
W_FLDCHAR, W_INSTRTEXT = _q("w", "fldChar"), _q("w", "instrText")
XML_SPACE = _q("xml", "space")

# Phần tử chỉ bọc run → đi sâu vào trong (bản thân phần tử bọc không giữ lại khi dựng lại đoạn)
_WRAPPERS = {_q("w", t) for t in ("ins", "smartTag", "customXml", "moveTo", "dir", "bdo")}
# Mốc không phải nội dung: phần mở đặt đầu đoạn, phần đóng đặt cuối đoạn (bookmark ôm trọn đoạn)
_FIXED_START = {_q("w", t) for t in ("bookmarkStart", "commentRangeStart", "permStart", "moveFromRangeStart",
                                      "moveToRangeStart")}
_FIXED_END = {_q("w", t) for t in ("bookmarkEnd", "commentRangeEnd", "permEnd", "moveFromRangeEnd",
                                    "moveToRangeEnd")}
_DROP = {_q("w", "proofErr")}
# Phần tử bên trong run chuyển thành chữ
_RUN_TEXT = {W_T: None, _q("w", "tab"): "\t", _q("w", "cr"): "\n", _q("w", "noBreakHyphen"): "‑"}
_RUN_IGNORED = {W_RPR, _q("w", "lastRenderedPageBreak"), _q("w", "softHyphen")}
# Rút gọn rPr trước khi so sánh định dạng: bỏ các thuộc tính không ảnh hưởng hiển thị
_RPR_NOISE = {_q("w", "lang"), _q("w", "noProof"), _q("w", "rtl"), _q("w", "cs")}

# Field có kết quả là chữ lấy từ nơi khác (tham chiếu chéo, tiêu đề mục) — chỉ theo bản dịch khi cập nhật.
# Không gồm DOCPROPERTY (cập nhật sẽ nạp lại thuộc tính gốc chưa dịch), HYPERLINK (Word giữ chữ cũ).
_TEXT_REF_FIELD_RE = re.compile(r"^\s*(REF|STYLEREF)\b", re.I)
# Các phần tử đứng sau w:updateFields trong CT_Settings (thứ tự schema)
_AFTER_UPDATE_FIELDS = {
    "hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars", "rsids", "mathPr", "attachedSchema",
    "themeFontLang", "clrSchemeMapping", "doNotIncludeSubdocsInStats", "doNotAutoCompressPictures",
    "forceUpgrade", "captions", "readModeInkLockDown", "smartTagType", "schemaLibrary", "shapeDefaults",
    "doNotEmbedSmartTags", "decimalSymbol", "listSeparator",
}
_TARGET_PART_RE = re.compile(r"^/word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_SMARTART_PART_RE = re.compile(r"^/word/diagrams/(data|drawing)\d+\.xml$")
# Phần tử phải giữ nguyên số lượng sau khi dịch
_INVARIANT_TAGS = {
    "ảnh/hình (drawing)": _q("w", "drawing"),
    "hình VML (pict)": _q("w", "pict"),
    "đối tượng nhúng (object)": _q("w", "object"),
    "field (fldChar)": W_FLDCHAR,
    "field (fldSimple)": _q("w", "fldSimple"),
    "hyperlink": W_HYPERLINK,
    "footnote reference": _q("w", "footnoteReference"),
    "endnote reference": _q("w", "endnoteReference"),
    "công thức (oMath)": _q("m", "oMath"),
    "content control (sdt)": _q("w", "sdt"),
}


@dataclass
class _Text:
    text: str
    rpr: etree._Element | None
    link: tuple[int, ...]


@dataclass
class _Obj:
    """Phần tử không phải chữ. ``elements`` là các phần tử cấp run giữ nguyên; ``child`` là phần tử nằm
    trong một run có cả chữ → khi dựng lại bọc trong run mới cùng định dạng ``rpr``."""

    link: tuple[int, ...]
    elements: list[etree._Element] = field(default_factory=list)
    child: etree._Element | None = None
    rpr: etree._Element | None = None


@dataclass
class _Paragraph:
    """Nội dung đã phân tích của một đoạn.

    ``containers``: khối bọc chữ — hyperlink, content control (``w:sdt``) — theo thứ tự gặp; ``link`` của
    mỗi mảnh là đường đi qua các khối bọc lồng nhau (chỉ số trong ``containers``, ngoài → trong).
    """

    pieces: list[_Text | _Obj] = field(default_factory=list)
    containers: list[etree._Element] = field(default_factory=list)
    fixed_start: list[etree._Element] = field(default_factory=list)
    fixed_end: list[etree._Element] = field(default_factory=list)


def _rpr_key(rpr: etree._Element | None) -> str:
    if rpr is None:
        return ""
    cleaned = copy.deepcopy(rpr)
    for child in list(cleaned):
        if child.tag in _RPR_NOISE:
            cleaned.remove(child)
    for element in cleaned.iter():
        for attribute in list(element.attrib):
            if "rsid" in attribute or attribute == _q("w", "hint"):
                del element.attrib[attribute]
    return etree.tostring(cleaned, method="c14n").decode() if len(cleaned) else ""


def _field_role(run: etree._Element) -> str | None:
    """Vai trò của run trong field phức: ``begin``/``separate``/``end``/``instr``; None nếu không."""
    fld = run.find(W_FLDCHAR)
    if fld is not None:
        return fld.get(_q("w", "fldCharType"))
    if run.find(W_INSTRTEXT) is not None:
        return "instr"
    return None


class DocxWriter(FileWriter):
    """Writer cho Word."""

    extensions = (".docx", ".doc")

    def output_suffix(self, source: Path) -> str:
        return ".docx"

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        if source.suffix.lower() == ".doc":
            with converted_copy(source, "docx") as docx_path:
                self._write_docx(docx_path, output, translate_fn)
        else:
            self._write_docx(source, output, translate_fn)

    def _write_docx(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        import docx  # import trễ: chỉ có trong venv của skill

        document = docx.Document(str(source))
        package = document.part.package
        self._rebuilt = False
        self._has_text_ref_fields = False
        edit_xml_parts(package, _TARGET_PART_RE, lambda root: self._translate_root(root, translate_fn))
        # SmartArt: chữ nằm trong data model + bản vẽ cache (dịch cả hai để mở file thấy ngay chữ đã dịch)
        edit_xml_parts(package, _SMARTART_PART_RE, lambda root: translate_tree(root, translate_fn, self.warnings))
        if self._rebuilt and self._has_text_ref_fields:
            # Kết quả field tham chiếu ("Bảng 1", tiêu đề mục) là chữ gốc, chỉ đổi theo bản dịch khi cập
            # nhật field → bảo Word cập nhật khi mở file
            _enable_update_fields(document.settings.element)
            self.warnings.append(
                "Có tham chiếu chéo (field) — Word sẽ hỏi cập nhật field khi mở file: chọn Yes để tham chiếu "
                "hiển thị theo bản dịch"
            )
        document.save(str(output))

    def _translate_root(self, root: etree._Element, translate_fn: TranslateFn) -> None:
        instructions = [t.text or "" for t in root.iter(W_INSTRTEXT)]
        instructions += [f.get(_q("w", "instr"), "") for f in root.iter(_q("w", "fldSimple"))]
        self._has_text_ref_fields |= any(_TEXT_REF_FIELD_RE.match(text) for text in instructions)
        # Lấy danh sách trước: đoạn trong textbox nằm bên trong drawing của đoạn ngoài, vẫn giữ tham chiếu
        for paragraph in list(root.iter(W_P)):
            self._translate_paragraph(paragraph, translate_fn)

    # --- Phân tích đoạn ---

    def _analyze(self, paragraph: etree._Element) -> _Paragraph:
        result = _Paragraph()
        atoms: list[tuple[str, etree._Element, tuple[int, ...]]] = []
        self._flatten(paragraph, (), atoms, result)
        self._collapse_fields(atoms)
        for kind, element, link in atoms:
            if kind == "run":
                self._run_pieces(element, link, result.pieces)
            elif kind == "field":
                result.pieces.append(_Obj(link, elements=element))  # type: ignore[arg-type]
            else:
                result.pieces.append(_Obj(link, elements=[element]))
        return result

    def _flatten(
        self, container: etree._Element, link: tuple[int, ...],
        atoms: list[tuple[str, etree._Element, tuple[int, ...]]], result: _Paragraph,
    ) -> None:
        for child in container:
            tag = child.tag
            if tag == W_PPR or tag in _DROP or not isinstance(tag, str):
                continue
            if tag == W_R:
                atoms.append(("run", child, link))
            elif tag == W_HYPERLINK:
                result.containers.append(child)
                self._flatten(child, (*link, len(result.containers) - 1), atoms, result)
            elif tag == W_SDT and child.find(W_SDT_CONTENT) is not None:
                # Content control trong đoạn: chữ bên trong được dịch, thuộc tính ô (sdtPr) giữ nguyên
                result.containers.append(child)
                self._flatten(child.find(W_SDT_CONTENT), (*link, len(result.containers) - 1), atoms, result)
            elif tag in _WRAPPERS:
                self._flatten(child, link, atoms, result)
            elif tag in _FIXED_START:
                result.fixed_start.append(child)
            elif tag in _FIXED_END:
                result.fixed_end.append(child)
            else:
                # Công thức, content control, fldSimple, nội dung đã xóa (w:del)... → giữ nguyên
                atoms.append(("obj", child, link))

    @staticmethod
    def _collapse_fields(atoms: list[tuple[str, object, tuple[int, ...]]]) -> None:
        """Field nằm trọn trong đoạn (begin…end cùng cấp link) → một placeholder duy nhất, để người dịch
        không đảo thứ tự các phần của field. Run điều khiển của field kéo dài qua nhiều đoạn → placeholder
        riêng; chữ hiển thị của field đó vẫn được dịch."""
        index = 0
        while index < len(atoms):
            kind, element, link = atoms[index]
            role = _field_role(element) if kind == "run" else None  # type: ignore[arg-type]
            if role == "begin":
                depth, end = 0, None
                for j in range(index, len(atoms)):
                    k, el, lk = atoms[j]
                    r = _field_role(el) if k == "run" else None  # type: ignore[arg-type]
                    if lk != link:
                        break
                    depth += r == "begin"
                    depth -= r == "end"
                    if depth == 0:
                        end = j
                        break
                if end is not None:
                    elements = []
                    for k, el, _ in atoms[index:end + 1]:
                        elements.extend(el if k == "field" else [el])  # type: ignore[arg-type]
                    atoms[index:end + 1] = [("field", elements, link)]  # type: ignore[list-item]
            elif role is not None:
                atoms[index] = ("obj", element, link)
            index += 1

    @staticmethod
    def _run_pieces(run: etree._Element, link: tuple[int, ...], pieces: list[_Text | _Obj]) -> None:
        rpr = run.find(W_RPR)
        content = [c for c in run if isinstance(c.tag, str) and c.tag not in _RUN_IGNORED]
        if content and all(c.tag not in _RUN_TEXT and not _is_line_break(c) for c in content):
            pieces.append(_Obj(link, elements=[run]))  # run chỉ chứa phần tử không phải chữ
            return
        for child in content:
            if child.tag in _RUN_TEXT:
                text = (child.text or "") if child.tag == W_T else _RUN_TEXT[child.tag]
                if text:
                    pieces.append(_Text(text, rpr, link))
            elif _is_line_break(child):
                pieces.append(_Text("\n", rpr, link))
            else:
                pieces.append(_Obj(link, child=child, rpr=rpr))

    # --- Chuỗi có tag ---

    @staticmethod
    def _encode(info: _Paragraph) -> tuple[str, dict[str, etree._Element | None], dict[str, _Obj]]:
        """Chuỗi dịch có tag + bảng tra định dạng của từng span, phần tử của từng placeholder."""
        weights: Counter[str] = Counter()
        sample: dict[str, etree._Element | None] = {}
        for piece in info.pieces:
            if isinstance(piece, _Text) and piece.text.strip():
                key = _rpr_key(piece.rpr)
                weights[key] += len(piece.text)
                sample.setdefault(key, piece.rpr)
        base = weights.most_common(1)[0][0] if weights else ""
        span_formats: dict[str, etree._Element | None] = {"": sample.get(base)}
        objects: dict[str, _Obj] = {}
        out: list[str] = []
        open_span: str | None = None
        open_span_key: str | None = None
        current_link: tuple[int, ...] = ()
        span_count = obj_count = 0

        def close_span() -> None:
            nonlocal open_span, open_span_key
            if open_span is not None:
                out.append(f"⟦/{open_span}⟧")
                open_span = open_span_key = None

        def move_to(link: tuple[int, ...]) -> None:
            """Đóng các khối bọc không còn chứa mảnh kế tiếp, mở các khối bọc mới (ngoài → trong)."""
            nonlocal current_link
            common = 0
            while common < min(len(link), len(current_link)) and link[common] == current_link[common]:
                common += 1
            out.extend(f"⟦/a{index + 1}⟧" for index in reversed(current_link[common:]))
            out.extend(f"⟦a{index + 1}⟧" for index in link[common:])
            current_link = link

        for piece in info.pieces:
            if piece.link != current_link:
                close_span()
                move_to(piece.link)
            if isinstance(piece, _Obj):
                close_span()
                obj_count += 1
                objects[f"x{obj_count}"] = piece
                out.append(f"⟦x{obj_count}⟧")
                continue
            key = _rpr_key(piece.rpr)
            if not piece.text.strip() and open_span is not None:
                out.append(tags.escape_literal(piece.text))  # khoảng trắng giữa span: giữ trong span
                continue
            if key == base or not piece.text.strip():
                close_span()
                out.append(tags.escape_literal(piece.text))
                continue
            if key != open_span_key:
                close_span()
                span_count += 1
                open_span, open_span_key = str(span_count), key
                span_formats[open_span] = piece.rpr
                out.append(f"⟦{open_span}⟧")
            out.append(tags.escape_literal(piece.text))
        close_span()
        move_to(())
        return "".join(out), span_formats, objects

    # --- Dịch + dựng lại đoạn ---

    def _translate_paragraph(self, paragraph: etree._Element, translate_fn: TranslateFn) -> None:
        info = self._analyze(paragraph)
        if not any(isinstance(p, _Text) and p.text.strip() for p in info.pieces):
            return
        unit, span_formats, objects = self._encode(info)
        translated = translate_fn(unit)
        if translated == unit:
            return  # không đổi → giữ nguyên XML gốc
        problems = tags.validate(unit, translated)
        if problems:
            self.warnings.append("Giữ nguyên đoạn vì bản dịch sai tag: " + tags.strip_tags(unit)[:60])
            return
        self._rebuild(paragraph, info, translated, span_formats, objects)
        self._rebuilt = True

    def _rebuild(
        self,
        paragraph: etree._Element,
        info: _Paragraph,
        translated: str,
        span_formats: dict[str, etree._Element | None],
        objects: dict[str, _Obj],
    ) -> None:
        new_children: list[etree._Element] = []
        # Nơi đặt phần tử kế tiếp: danh sách con của đoạn, hoặc khối bọc (hyperlink, content control) đang mở
        containers: list[list[etree._Element] | etree._Element] = [new_children]
        format_stack: list[etree._Element | None] = [span_formats.get("")]

        def emit(element: etree._Element) -> None:
            containers[-1].append(element)

        for token in tags.tokenize(translated):
            if token.kind == "text":
                text = token.value.replace("〚", tags.TAG_OPEN).replace("〛", tags.TAG_CLOSE)
                for run in _text_runs(text, format_stack[-1]):
                    emit(run)
            elif token.kind == "open" and token.value.startswith("a"):
                shell, inner = _container_shell(info.containers[int(token.value[1:]) - 1])
                emit(shell)
                containers.append(inner)
            elif token.kind == "close" and token.value.startswith("a"):
                containers.pop()
            elif token.kind == "open":
                format_stack.append(span_formats.get(token.value))
            elif token.kind == "close":
                format_stack.pop()
            elif token.kind == "placeholder":
                obj = objects[token.value]
                if obj.child is not None:
                    run = etree.Element(W_R)
                    if obj.rpr is not None:
                        run.append(copy.deepcopy(obj.rpr))
                    run.append(obj.child)
                    emit(run)
                else:
                    for element in obj.elements:
                        emit(element)

        ppr = paragraph.find(W_PPR)
        for child in list(paragraph):
            paragraph.remove(child)
        for child in ([ppr] if ppr is not None else []) + info.fixed_start + new_children + info.fixed_end:
            paragraph.append(child)

    # --- Kiểm tra ---

    def verify(self, source: Path, output: Path) -> list[str]:
        """So số lượng phần tử không phải chữ giữa file gốc và file đích."""
        if source.suffix.lower() == ".doc":
            return []  # file gốc dạng nhị phân, không so được ở tầng XML
        before, after = _count_invariants(source), _count_invariants(output)
        return [
            f"Số {label} thay đổi: {before[label]} → {after[label]}"
            for label in _INVARIANT_TAGS if before[label] != after[label]
        ]


def _enable_update_fields(settings: etree._Element) -> None:
    """Bật ``w:updateFields`` trong settings.xml, đặt đúng vị trí theo thứ tự schema (Word kiểm tra thứ tự)."""
    existing = settings.find(_q("w", "updateFields"))
    if existing is None:
        existing = etree.Element(_q("w", "updateFields"))
        following = next(
            (child for child in settings if isinstance(child.tag, str)
             and etree.QName(child).localname in _AFTER_UPDATE_FIELDS),
            None,
        )
        if following is not None:
            following.addprevious(existing)
        else:
            settings.append(existing)
    existing.set(_q("w", "val"), "true")


def _container_shell(original: etree._Element) -> tuple[etree._Element, etree._Element]:
    """Bản sao rỗng của một khối bọc để chứa chữ đã dịch: (phần tử đặt vào đoạn, nơi đặt nội dung).

    Hyperlink: giữ thuộc tính (``r:id``, anchor). Content control: giữ ``sdtPr``/``sdtEndPr``, nội dung vào
    ``sdtContent`` mới; bỏ ``dataBinding`` — ô gắn với thuộc tính tài liệu (vd Title trang bìa) sẽ bị Word
    nạp lại giá trị gốc khi mở file, làm mất bản dịch.
    """
    shell = etree.Element(original.tag, attrib=dict(original.attrib), nsmap=original.nsmap)
    if original.tag != W_SDT:
        return shell, shell
    for child in original:
        if child.tag in (_q("w", "sdtPr"), _q("w", "sdtEndPr")):
            copied = copy.deepcopy(child)
            for binding in copied.findall(_q("w", "dataBinding")):
                copied.remove(binding)
            shell.append(copied)
    return shell, etree.SubElement(shell, W_SDT_CONTENT)


def _is_line_break(element: etree._Element) -> bool:
    """``w:br`` ngắt dòng thường (ngắt trang/cột là phần tử giữ nguyên, không phải chữ)."""
    return element.tag == _q("w", "br") and element.get(_q("w", "type"), "textWrapping") == "textWrapping"


def _text_runs(text: str, rpr: etree._Element | None) -> list[etree._Element]:
    """Tạo run cho một đoạn chữ: ``\\t`` → ``w:tab``, ``\\n`` → ``w:br``."""
    runs = []
    for segment in re.split(r"([\t\n])", text):
        if not segment:
            continue
        run = etree.Element(W_R)
        if rpr is not None:
            run.append(copy.deepcopy(rpr))
        if segment == "\t":
            etree.SubElement(run, _q("w", "tab"))
        elif segment == "\n":
            etree.SubElement(run, _q("w", "br"))
        else:
            text_element = etree.SubElement(run, W_T)
            text_element.text = segment
            if segment != segment.strip():
                text_element.set(XML_SPACE, "preserve")
        runs.append(run)
    return runs


def _count_invariants(path: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if not _TARGET_PART_RE.match("/" + name):
                continue
            root = etree.fromstring(zf.read(name), parser)
            for label, tag in _INVARIANT_TAGS.items():
                counts[label] += sum(1 for _ in root.iter(tag))
    return counts
