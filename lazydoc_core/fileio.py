"""Tiện ích file: ghi atomic, chuẩn hóa tên file, tránh trùng tên."""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# Windows dành riêng các device name, kể cả khi có phần mở rộng
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
# Chừa chỗ cho extension và hậu tố chống trùng " (n)"
_MAX_STEM_LENGTH = 180


def sanitize_filename(name: str, fallback: str = "document") -> str:
    """Chuẩn hóa tên file (không gồm extension) theo giới hạn phổ biến của Windows.

    Port từ ``TranslateWorker._sanitize_filename`` của tool cũ; tiền tố cho tên dành riêng
    và tên rỗng lấy từ ``fallback`` thay vì cố định "translated".

    Args:
        name: Tên cần chuẩn hóa.
        fallback: Tên dùng khi kết quả rỗng, và làm tiền tố cho tên dành riêng của Windows.

    Returns:
        Tên an toàn, tối đa 180 ký tự.
    """
    # Control characters (newline, tab...) → khoảng trắng, rồi bỏ ký tự Windows cấm
    sanitized = re.sub(r"[\x00-\x1f]", " ", name)
    sanitized = re.sub(r'[<>:"/\\|?*]', "", sanitized)
    sanitized = re.sub(r"\s+", " ", sanitized)
    sanitized = sanitized.strip().rstrip(". ")

    if sanitized.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        sanitized = f"{fallback}_{sanitized}"

    sanitized = sanitized[:_MAX_STEM_LENGTH].rstrip(". ")
    return sanitized or fallback


def unique_path(path: Path) -> Path:
    """Trả về ``path`` nếu chưa tồn tại, ngược lại thêm hậu tố `` (1)``, `` (2)``...

    Args:
        path: Đường dẫn mong muốn.

    Returns:
        Đường dẫn chưa tồn tại trên đĩa.
    """
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


@contextmanager
def atomic_output(path: Path) -> Iterator[Path]:
    """Cung cấp đường dẫn tạm cùng thư mục; thành công mới thay thế ``path``.

    Dùng cho thư viện tự ghi file theo đường dẫn (``Document.save(p)``...). File tạm giữ
    nguyên extension để thư viện nhận đúng định dạng. Lỗi giữa chừng → xóa file tạm,
    ``path`` không bị đụng tới.

    Args:
        path: Đường dẫn đích cuối cùng.

    Yields:
        Đường dẫn file tạm để ghi vào.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.stem}.{uuid.uuid4().hex[:8]}.tmp{path.suffix}")
    try:
        yield tmp_path
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Ghi bytes vào ``path`` theo kiểu atomic (temp cùng thư mục → ``os.replace``)."""
    with atomic_output(path) as tmp_path:
        tmp_path.write_bytes(data)


def atomic_write_text(path: Path, text: str) -> None:
    """Ghi text UTF-8, xuống dòng ``\\n``, theo kiểu atomic."""
    atomic_write_bytes(path, text.encode("utf-8"))
