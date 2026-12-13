"""Tag inline trong chuỗi cần dịch — giữ định dạng xen giữa đoạn và phần tử không phải chữ.

Cú pháp (design mục 8.3):
- ``⟦1⟧…⟦/1⟧``: nhóm chữ có định dạng khác định dạng nền (đậm, nghiêng...).
- ``⟦a1⟧…⟦/a1⟧``: hyperlink.
- ``⟦x1⟧``: phần tử không phải chữ (ảnh, field, footnote reference) — đứng một mình, không có tag đóng.

Người dịch được đổi **vị trí** tag theo ngữ pháp đích nhưng phải giữ đủ, mỗi tag đúng một lần, lồng hợp
lệ. Ký tự ``⟦ ⟧`` có sẵn trong văn bản gốc được thay bằng ``〚 〛`` để không nhầm với tag.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TAG_OPEN = "⟦"
TAG_CLOSE = "⟧"
_LITERAL_OPEN = "〚"
_LITERAL_CLOSE = "〛"
TAG_RE = re.compile(r"⟦(/?)([a-z]?\d+)⟧")
PLACEHOLDER_PREFIX = "x"


@dataclass(frozen=True)
class Token:
    """Một phần của chuỗi có tag.

    Attributes:
        kind: ``text``, ``open``, ``close`` hoặc ``placeholder``.
        value: Chữ (với ``text``) hoặc id tag.
    """

    kind: str
    value: str


def escape_literal(text: str) -> str:
    """Thay ký tự ``⟦ ⟧`` sẵn có trong văn bản để không bị hiểu là tag."""
    return text.replace(TAG_OPEN, _LITERAL_OPEN).replace(TAG_CLOSE, _LITERAL_CLOSE)


def tokenize(text: str) -> list[Token]:
    """Tách chuỗi có tag thành các token theo thứ tự."""
    tokens: list[Token] = []
    position = 0
    for match in TAG_RE.finditer(text):
        if match.start() > position:
            tokens.append(Token("text", text[position:match.start()]))
        closing, tag_id = match.group(1), match.group(2)
        if tag_id.startswith(PLACEHOLDER_PREFIX):
            tokens.append(Token("placeholder", tag_id))
        else:
            tokens.append(Token("close" if closing else "open", tag_id))
        position = match.end()
    if position < len(text):
        tokens.append(Token("text", text[position:]))
    return tokens


def strip_tags(text: str) -> str:
    """Bỏ mọi tag, giữ chữ (dùng cho so khớp glossary, kiểm tra chuỗi không cần dịch)."""
    return TAG_RE.sub("", text)


def tag_signature(text: str) -> list[str]:
    """Danh sách tag đã sắp xếp (vd ``['/1', '1', 'x1']``) — hai chuỗi hợp lệ nhau phải cùng chữ ký."""
    return sorted(f"{m.group(1)}{m.group(2)}" for m in TAG_RE.finditer(text))


def validate(source: str, translated: str) -> list[str]:
    """Kiểm tra bản dịch giữ đúng tag của chuỗi gốc.

    Args:
        source: Chuỗi gốc (có tag).
        translated: Bản dịch.

    Returns:
        Danh sách lỗi (rỗng nếu hợp lệ).
    """
    errors: list[str] = []
    expected, actual = tag_signature(source), tag_signature(translated)
    if expected != actual:
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        detail = []
        if missing:
            detail.append("thiếu " + ", ".join(f"⟦{t}⟧" for t in missing))
        if extra:
            detail.append("thừa " + ", ".join(f"⟦{t}⟧" for t in extra))
        if not detail:
            detail.append("số lần xuất hiện tag khác bản gốc")
        errors.append("Tag không khớp: " + "; ".join(detail))
        return errors
    stack: list[str] = []
    for token in tokenize(translated):
        if token.kind == "open":
            stack.append(token.value)
        elif token.kind == "close":
            if not stack or stack[-1] != token.value:
                errors.append(f"Tag ⟦/{token.value}⟧ đóng sai thứ tự")
                return errors
            stack.pop()
    if stack:
        errors.append("Tag chưa đóng: " + ", ".join(f"⟦{t}⟧" for t in stack))
    # Tab / ngắt dòng là định dạng thật (căn cột biểu mẫu, dòng ký tên, ô nhiều dòng) — phải giữ đủ số lượng
    for char, label in (("\t", "tab (\\t)"), ("\n", "ngắt dòng (\\n)")):
        expected_count, actual_count = source.count(char), translated.count(char)
        if expected_count != actual_count:
            errors.append(f"Số {label} khác bản gốc: cần {expected_count}, bản dịch có {actual_count}")
    return errors
