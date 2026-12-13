"""Bộ ghi file dịch: file gốc + hàm dịch → file đích giữ nguyên định dạng."""

from __future__ import annotations

import importlib
from pathlib import Path

from lazydoc_core.readers.base import UnsupportedFormatError
from lazydoc_core.writers.base import FileWriter, TranslateFn

# Extension → (module, class) — import trễ để lệnh không cần định dạng đó khỏi nạp thư viện nặng
_REGISTRY: dict[str, tuple[str, str]] = {
    ".txt": ("lazydoc_core.writers.text_writers", "TextWriter"),
    ".md": ("lazydoc_core.writers.text_writers", "MarkdownWriter"),
    ".markdown": ("lazydoc_core.writers.text_writers", "MarkdownWriter"),
    ".csv": ("lazydoc_core.writers.text_writers", "CsvWriter"),
    ".tsv": ("lazydoc_core.writers.text_writers", "CsvWriter"),
    ".docx": ("lazydoc_core.writers.docx_writer", "DocxWriter"),
    ".doc": ("lazydoc_core.writers.docx_writer", "DocxWriter"),
    ".pptx": ("lazydoc_core.writers.pptx_writer", "PptxWriter"),
    ".ppt": ("lazydoc_core.writers.pptx_writer", "PptxWriter"),
    ".xlsx": ("lazydoc_core.writers.xlsx_writer", "XlsxWriter"),
    ".xlsm": ("lazydoc_core.writers.xlsx_writer", "XlsxWriter"),
    ".xls": ("lazydoc_core.writers.xlsx_writer", "XlsxWriter"),
}

# Có trong lộ trình dịch nhưng chưa làm
PLANNED_EXTENSIONS = (".pdf",)
# Chỉ đọc được bằng ảnh → không dịch (quyết định: dịch nội dung ảnh không có ý nghĩa)
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff")


def supported_extensions() -> tuple[str, ...]:
    """Các extension hiện dịch được."""
    return tuple(_REGISTRY)


def get_writer(path: Path) -> FileWriter:
    """Lấy writer phù hợp theo extension.

    Raises:
        UnsupportedFormatError: Định dạng chưa hỗ trợ dịch hoặc không dịch được.
    """
    ext = path.suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        raise UnsupportedFormatError("File ảnh không dịch được (chỉ đọc được bằng ảnh).")
    if ext not in _REGISTRY:
        if ext in PLANNED_EXTENSIONS:
            raise UnsupportedFormatError(f"Dịch định dạng {ext} chưa được hỗ trợ ở phiên bản này.")
        raise UnsupportedFormatError(f"Không hỗ trợ dịch định dạng '{ext or path.name}'.")
    module_name, class_name = _REGISTRY[ext]
    return getattr(importlib.import_module(module_name), class_name)()


__all__ = ["FileWriter", "TranslateFn", "get_writer", "supported_extensions"]
