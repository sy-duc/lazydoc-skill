"""Nhận diện chuỗi **không cần dịch** — không gửi cho Claude, khi ghép giữ nguyên bản gốc.

Tiết kiệm usage và tránh AI "dịch" nhầm: số, ngày, mã định danh, URL, email, đường dẫn, công thức.
"""

from __future__ import annotations

import re

from lazydoc_core.translate.tags import strip_tags

_URL_RE = re.compile(r"^(https?://|ftp://|www\.)\S+$", re.I)
_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
_WINDOWS_PATH_RE = re.compile(r"^([A-Za-z]:\\|\\\\)\S*$")
_UNIX_PATH_RE = re.compile(r"^(/|~/|\./)[\w./-]*$")
# Mã định danh: chữ in hoa/số/ký hiệu nối, có ít nhất một chữ số, không có chữ thường (INV-2024-001, A1B2)
_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_\-./#:]*\d[A-Z0-9_\-./#:]*$")


def should_translate(text: str) -> bool:
    """Chuỗi có cần dịch không.

    Args:
        text: Chuỗi gốc (có thể chứa tag inline).

    Returns:
        False với chuỗi rỗng, không có chữ cái (số, ngày, phần trăm, ký hiệu), công thức, URL, email,
        đường dẫn, mã định danh; True với các chuỗi còn lại.
    """
    plain = strip_tags(text).strip()
    if not plain:
        return False
    if not any(ch.isalpha() for ch in plain):
        return False
    if plain.startswith("="):
        return False
    if " " not in plain and any(
        pattern.match(plain) for pattern in (_URL_RE, _EMAIL_RE, _WINDOWS_PATH_RE, _UNIX_PATH_RE, _CODE_RE)
    ):
        return False
    return True
