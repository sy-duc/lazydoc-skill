"""Helper log an toàn — không để lộ nội dung tài liệu, đường dẫn đầy đủ hay bí mật.

Port từ tool LazyDoc cũ (src/core/logging_config.py), chỉ giữ phần helper.
"""

from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(api[_-]?key|token|secret|password|mật khẩu)(\s*[=:]\s*)[^\s,;]+", re.I),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I), r"\1[REDACTED]"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}", re.I), "[REDACTED]"),
)

_MAX_ERROR_LENGTH = 500


def sanitize_error(error: object) -> str:
    """Rút gọn thông báo lỗi và che các giá trị nhạy cảm (key, token, mật khẩu).

    Args:
        error: Exception hoặc đối tượng bất kỳ.

    Returns:
        Chuỗi một dòng, tối đa 500 ký tự, đã che giá trị nhạy cảm.
    """
    message = str(error)
    for pattern, replacement in _SENSITIVE_PATTERNS:
        message = pattern.sub(replacement, message)
    message = message.replace("\n", " ").replace("\r", " ").strip()
    return message[:_MAX_ERROR_LENGTH]


def safe_file_label(path: Path | str | None) -> str:
    """Nhãn mô tả file dùng trong log, không lộ đường dẫn hay tên file.

    Dùng hash ngắn của đường dẫn để đối chiếu các sự kiện cùng một file.

    Args:
        path: Đường dẫn file.

    Returns:
        Chuỗi dạng ``file_id=ab12cd34, ext=.docx, size=1.2MB``.
    """
    if path is None:
        return "file=unknown"

    p = Path(path)
    ext = p.suffix.lower() or "<none>"
    try:
        size = p.stat().st_size if p.exists() else None
    except OSError:
        size = None

    digest_source = str(p.resolve(strict=False)).encode("utf-8", errors="ignore")
    file_id = sha256(digest_source).hexdigest()[:8]
    if size is None:
        return f"file_id={file_id}, ext={ext}"
    return f"file_id={file_id}, ext={ext}, size={format_size(size)}"


def format_size(size_bytes: int) -> str:
    """Định dạng dung lượng dễ đọc (B / KB / MB)."""
    if size_bytes < 1024:
        return f"{size_bytes}B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f}KB"
    return f"{size_bytes / (1024 * 1024):.1f}MB"
