"""Đọc file CSV/TSV thành ``model.Document``: tự nhận diện encoding và dấu phân cách."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from lazydoc_core.model import Comment, Document, Section
from lazydoc_core.readers.base import AssetStore, ReadOptions, ReadResult
from lazydoc_core.readers.sheet_tables import Cell, build_tables
from lazydoc_core.text_encoding import decode_text

_DELIMITERS = ",;\t|"
_SNIFF_BYTES = 64 * 1024
_NUMBER_RE = re.compile(r"^[+-]?[\d.,\s]+%?$")


def detect_delimiter(sample: str, default: str = ",") -> str:
    """Đoán dấu phân cách từ đoạn đầu file; không đoán được thì dùng ``default``."""
    try:
        return csv.Sniffer().sniff(sample, delimiters=_DELIMITERS).delimiter
    except csv.Error:
        return default


class CsvReader:
    """Reader cho CSV/TSV."""

    extensions = (".csv", ".tsv")

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc CSV/TSV thành một bảng (hoặc nhiều bảng nếu có dòng trống ngăn cách).

        Args:
            path: Đường dẫn file.
            assets: Không dùng (CSV không có ảnh).
            options: Tùy chọn đọc (giới hạn số hàng).
        """
        options = options or ReadOptions()
        text, encoding = decode_text(path.read_bytes())
        delimiter = "\t" if path.suffix.lower() == ".tsv" else detect_delimiter(text[:_SNIFF_BYTES])
        cells: dict[tuple[int, int], Cell] = {}
        n_rows = 0
        for r, row in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), start=1):
            n_rows = r
            for c, value in enumerate(row, start=1):
                # Xuống dòng trong ô có ngoặc kép giữ nguyên \r\n của file Windows → chuẩn hóa về \n
                value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
                if value:
                    cells[(r, c)] = Cell(value, is_text=not _NUMBER_RE.match(value))
        tables, truncated = build_tables(cells, [], options.max_rows)

        warnings = []
        if truncated:
            warnings.append(
                f"Chỉ lấy {options.max_rows} hàng có dữ liệu đầu tiên, bỏ {truncated} hàng (đổi bằng --max-rows)"
            )
        if encoding in ("cp1258", "latin-1"):
            warnings.append(f"File không phải UTF-8, đã đọc theo bảng mã {encoding} — kiểm tra lại dấu tiếng Việt")
        metadata: dict[str, object] = {
            "rows": n_rows,
            "encoding": encoding,
            "delimiter": {"\t": "tab"}.get(delimiter, delimiter),
        }
        if truncated:
            metadata["truncated_rows"] = truncated
        blocks = [t.table for t in tables] or [Comment("file trống")]
        document = Document(
            title=path.name,
            source_name=path.name,
            source_format=path.suffix.lower().lstrip("."),
            sections=[Section(blocks=blocks)],
            metadata=metadata,
        )
        return ReadResult(document, warnings)
