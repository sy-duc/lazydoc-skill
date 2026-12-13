"""Dịch đoạn DrawingML (``a:p``) — dùng chung cho PowerPoint, SmartArt (Word/PowerPoint/Excel), shape Excel.

Mỗi ``a:p`` là một đơn vị dịch có tag inline:
- Run có định dạng (``a:rPr``) khác định dạng nền → ``⟦n⟧…⟦/n⟧``. Hyperlink trong DrawingML nằm trong
  ``a:rPr`` (``a:hlinkClick``) nên được giữ cùng định dạng của run.
- Ngắt dòng ``a:br`` → ``\\n`` (sửa lỗi P1 của tool cũ: gộp run qua ngắt dòng làm dồn chữ lên trước).
- Field (số slide, ngày tháng), công thức, phần tử lạ → placeholder ``⟦xN⟧``, giữ nguyên.
Đoạn không đổi giữ nguyên XML gốc; bản dịch sai tag → giữ nguyên đoạn + cảnh báo.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from lxml import etree

from lazydoc_core.translate import tags

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _a(tag: str) -> str:
    return f"{{{A_NS}}}{tag}"


A_P, A_R, A_T, A_BR, A_RPR = _a("p"), _a("r"), _a("t"), _a("br"), _a("rPr")
A_PPR, A_END = _a("pPr"), _a("endParaRPr")
# Thuộc tính rPr không ảnh hưởng hiển thị → bỏ khi so sánh định dạng
_RPR_NOISE_ATTRS = {"lang", "altLang", "dirty", "err", "noProof", "smtClean", "smtId", "bmk"}


@dataclass
class _Text:
    text: str
    rpr: etree._Element | None


@dataclass
class _Obj:
    element: etree._Element


def _rpr_key(rpr: etree._Element | None) -> str:
    if rpr is None:
        return ""
    cleaned = copy.deepcopy(rpr)
    for attribute in list(cleaned.attrib):
        if attribute in _RPR_NOISE_ATTRS:
            del cleaned.attrib[attribute]
    if not len(cleaned) and not cleaned.attrib:
        return ""
    return etree.tostring(cleaned, method="c14n").decode()


def _pieces(paragraph: etree._Element) -> list[_Text | _Obj]:
    pieces: list[_Text | _Obj] = []
    for child in paragraph:
        if not isinstance(child.tag, str) or child.tag in (A_PPR, A_END):
            continue
        if child.tag == A_R:
            pieces.append(_Text(child.findtext(A_T) or "", child.find(A_RPR)))
        elif child.tag == A_BR:
            pieces.append(_Text("\n", child.find(A_RPR)))
        else:
            pieces.append(_Obj(child))  # a:fld, mc:AlternateContent (công thức)...
    return pieces


def _encode(pieces: list[_Text | _Obj]) -> tuple[str, dict[str, etree._Element | None], dict[str, etree._Element]]:
    weights: Counter[str] = Counter()
    sample: dict[str, etree._Element | None] = {}
    for piece in pieces:
        if isinstance(piece, _Text) and piece.text.strip():
            key = _rpr_key(piece.rpr)
            weights[key] += len(piece.text)
            sample.setdefault(key, piece.rpr)
    base = weights.most_common(1)[0][0] if weights else ""
    formats: dict[str, etree._Element | None] = {"": sample.get(base)}
    objects: dict[str, etree._Element] = {}
    out: list[str] = []
    open_span: str | None = None
    open_key: str | None = None

    def close_span() -> None:
        nonlocal open_span, open_key
        if open_span is not None:
            out.append(f"⟦/{open_span}⟧")
            open_span = open_key = None

    for piece in pieces:
        if isinstance(piece, _Obj):
            close_span()
            tag_id = f"x{len(objects) + 1}"
            objects[tag_id] = piece.element
            out.append(f"⟦{tag_id}⟧")
            continue
        text = tags.escape_literal(piece.text)
        key = _rpr_key(piece.rpr)
        if not piece.text.strip():
            out.append(text)  # khoảng trắng / ngắt dòng: không mở/đóng span vì nó
            continue
        if key == base:
            close_span()
            out.append(text)
            continue
        if key != open_key:
            close_span()
            open_span = str(len(formats))
            open_key = key
            formats[open_span] = piece.rpr
            out.append(f"⟦{open_span}⟧")
        out.append(text)
    close_span()
    return "".join(out), formats, objects


def _new_run(text: str, rpr: etree._Element | None) -> etree._Element:
    run = etree.Element(A_R)
    if rpr is not None:
        run.append(copy.deepcopy(rpr))
    etree.SubElement(run, A_T).text = text
    return run


def _new_break(rpr: etree._Element | None) -> etree._Element:
    line_break = etree.Element(A_BR)
    if rpr is not None:
        line_break.append(copy.deepcopy(rpr))
    return line_break


def translate_paragraph(
    paragraph: etree._Element, translate_fn: Callable[[str], str], warnings: list[str],
) -> None:
    """Dịch một ``a:p`` tại chỗ.

    Args:
        paragraph: Phần tử ``a:p``.
        translate_fn: Hàm dịch (thu thập hoặc tra bản dịch).
        warnings: Nơi ghi cảnh báo khi phải giữ nguyên đoạn.
    """
    pieces = _pieces(paragraph)
    if not any(isinstance(p, _Text) and p.text.strip() for p in pieces):
        return
    unit, formats, objects = _encode(pieces)
    translated = translate_fn(unit)
    if translated == unit:
        return
    if tags.validate(unit, translated):
        warnings.append("Giữ nguyên đoạn vì bản dịch sai tag: " + tags.strip_tags(unit)[:60])
        return

    new_children: list[etree._Element] = []
    stack: list[etree._Element | None] = [formats.get("")]
    for token in tags.tokenize(translated):
        if token.kind == "text":
            text = token.value.replace("〚", tags.TAG_OPEN).replace("〛", tags.TAG_CLOSE)
            lines = text.split("\n")
            for index, line in enumerate(lines):
                if line:
                    new_children.append(_new_run(line, stack[-1]))
                if index < len(lines) - 1:
                    new_children.append(_new_break(stack[-1]))
        elif token.kind == "open":
            stack.append(formats.get(token.value))
        elif token.kind == "close":
            stack.pop()
        else:
            new_children.append(objects[token.value])

    ppr = paragraph.find(A_PPR)
    end = paragraph.find(A_END)
    for child in list(paragraph):
        paragraph.remove(child)
    for child in ([ppr] if ppr is not None else []) + new_children + ([end] if end is not None else []):
        paragraph.append(child)


def translate_tree(root: etree._Element, translate_fn: Callable[[str], str], warnings: list[str]) -> None:
    """Dịch mọi ``a:p`` trong một cây XML (slide, notes, SmartArt, drawing Excel)."""
    for paragraph in list(root.iter(A_P)):
        translate_paragraph(paragraph, translate_fn, warnings)
