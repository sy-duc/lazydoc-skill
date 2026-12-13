"""Bộ đọc định dạng: file gốc → ``model.Document``."""

from __future__ import annotations

from pathlib import Path

from lazydoc_core.readers.base import (
    DEFAULT_MAX_ROWS,
    AssetStore,
    MissingToolError,
    PasswordRequiredError,
    ReadOptions,
    ReadResult,
    Reader,
    UnsupportedFormatError,
)

# Extension → (module, class) — import trễ để lệnh không cần định dạng đó khỏi nạp thư viện nặng
_REGISTRY: dict[str, tuple[str, str]] = {
    ".docx": ("lazydoc_core.readers.docx_reader", "DocxReader"),
    ".doc": ("lazydoc_core.readers.docx_reader", "DocxReader"),
    ".xlsx": ("lazydoc_core.readers.xlsx_reader", "XlsxReader"),
    ".xlsm": ("lazydoc_core.readers.xlsx_reader", "XlsxReader"),
    ".xls": ("lazydoc_core.readers.xlsx_reader", "XlsxReader"),
    ".csv": ("lazydoc_core.readers.csv_reader", "CsvReader"),
    ".tsv": ("lazydoc_core.readers.csv_reader", "CsvReader"),
    ".pptx": ("lazydoc_core.readers.pptx_reader", "PptxReader"),
    ".ppt": ("lazydoc_core.readers.pptx_reader", "PptxReader"),
    ".pdf": ("lazydoc_core.readers.pdf_reader", "PdfReader"),
    **{
        ext: ("lazydoc_core.readers.image_reader", "ImageReader")
        for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff")
    },
}

# Định dạng có trong lộ trình nhưng chưa làm — để báo "chưa hỗ trợ" thay vì "không nhận ra"
PLANNED_EXTENSIONS = (".txt", ".md")


def supported_extensions() -> tuple[str, ...]:
    """Các extension hiện đọc được."""
    return tuple(_REGISTRY)


def get_reader(path: Path) -> Reader:
    """Lấy reader phù hợp theo extension.

    Raises:
        UnsupportedFormatError: Định dạng chưa hỗ trợ.
    """
    ext = path.suffix.lower()
    if ext not in _REGISTRY:
        if ext in PLANNED_EXTENSIONS:
            raise UnsupportedFormatError(f"Định dạng {ext} chưa được hỗ trợ ở phiên bản này.")
        raise UnsupportedFormatError(f"Không hỗ trợ định dạng '{ext or path.name}'.")
    import importlib

    module_name, class_name = _REGISTRY[ext]
    return getattr(importlib.import_module(module_name), class_name)()


__all__ = [
    "DEFAULT_MAX_ROWS",
    "AssetStore",
    "MissingToolError",
    "PLANNED_EXTENSIONS",
    "PasswordRequiredError",
    "ReadOptions",
    "ReadResult",
    "Reader",
    "UnsupportedFormatError",
    "get_reader",
    "supported_extensions",
]
