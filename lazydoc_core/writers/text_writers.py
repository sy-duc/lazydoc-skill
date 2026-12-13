"""Writer cho file văn bản: .txt, .md, .csv/.tsv.

Sửa so với tool cũ:
- Đọc file bằng ``decode_text`` (UTF-8/BOM, UTF-16, Shift-JIS, cp1258) thay vì rơi về latin-1 — latin-1
  làm hỏng tiếng Việt cp1258 và tiếng Nhật.
- CSV: parse cả file (không ``splitlines`` trước) để ô nhiều dòng trong ngoặc kép không bị cắt đôi.
- Markdown: không dịch front matter, code block, cú pháp bảng/heading/danh sách — chỉ dịch phần chữ.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from lazydoc_core.fileio import atomic_write_bytes
from lazydoc_core.readers.csv_reader import detect_delimiter
from lazydoc_core.text_encoding import decode_text
from lazydoc_core.writers.base import FileWriter, TranslateFn

_PARAGRAPH_SPLIT_RE = re.compile(r"(\n[ \t]*\n)")


def _read_text(path: Path) -> tuple[str, str, str]:
    """(nội dung đã chuẩn hóa xuống dòng ``\\n``, encoding gốc, kiểu xuống dòng gốc)."""
    text, encoding = decode_text(path.read_bytes())
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), encoding, newline


def _write_text(path: Path, text: str, newline: str, bom: bool = False) -> None:
    """Ghi UTF-8 (bản dịch có thể chứa ký tự mà encoding gốc không biểu diễn được)."""
    data = text.replace("\n", newline).encode("utf-8")
    atomic_write_bytes(path, (b"\xef\xbb\xbf" if bom else b"") + data)


class TextWriter(FileWriter):
    """File .txt: mỗi đoạn (ngăn cách bởi dòng trống) là một đơn vị dịch."""

    extensions = (".txt",)

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        text, _, newline = _read_text(source)
        parts = _PARAGRAPH_SPLIT_RE.split(text)
        translated = [
            part if index % 2 == 1 or not part.strip() else translate_fn(part)
            for index, part in enumerate(parts)
        ]
        _write_text(output, "".join(translated), newline)


class CsvWriter(FileWriter):
    """File .csv/.tsv: mỗi ô có chữ là một đơn vị dịch; giữ dấu phân cách và cấu trúc hàng/cột."""

    extensions = (".csv", ".tsv")

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        text, encoding, newline = _read_text(source)
        delimiter = "\t" if source.suffix.lower() == ".tsv" else detect_delimiter(text[:65536])
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        translated = [[translate_fn(cell) if cell.strip() else cell for cell in row] for row in rows]
        buffer = io.StringIO(newline="")
        csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(translated)
        # Excel chỉ nhận đúng UTF-8 khi có BOM → thêm BOM nếu file gốc không phải UTF-8 thuần
        _write_text(output, buffer.getvalue(), newline, bom=encoding != "utf-8")


# --- Markdown ---

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HEADING_RE = re.compile(r"^(\s{0,3}#{1,6}\s+)(.*?)(\s+#+\s*)?$")
_LIST_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)(.*)$")
_QUOTE_RE = re.compile(r"^(\s*(?:>\s?)+)(.*)$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
# Dòng không có chữ cần dịch: chỉ ảnh, comment HTML, đường kẻ ngang
_SKIP_LINE_RE = re.compile(r"^\s*(!\[[^\]]*\]\([^)]*\)|<!--.*-->|(?:[-*_]\s*){3,})\s*$")


class MarkdownWriter(FileWriter):
    """File .md: dịch chữ, giữ nguyên cú pháp markdown.

    Đơn vị dịch: đoạn văn (các dòng liền nhau), nội dung heading, nội dung mục danh sách/trích dẫn,
    từng ô bảng. Không dịch: front matter YAML, code block, dòng chỉ có ảnh/comment/đường kẻ.
    """

    extensions = (".md", ".markdown")

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        text, _, newline = _read_text(source)
        lines = text.split("\n")
        out: list[str] = []
        index = 0
        if lines and lines[0].strip() == "---":
            end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
            if end is not None:
                out.extend(lines[: end + 1])
                index = end + 1
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                out.extend(translate_fn("\n".join(paragraph)).split("\n"))
                paragraph.clear()

        while index < len(lines):
            line = lines[index]
            fence = _FENCE_RE.match(line)
            if fence:
                flush()
                marker = fence.group(1)
                out.append(line)
                index += 1
                while index < len(lines):
                    out.append(lines[index])
                    index += 1
                    if lines[index - 1].strip().startswith(marker):
                        break
                continue
            if not line.strip() or _SKIP_LINE_RE.match(line):
                flush()
                out.append(line)
            elif line.lstrip().startswith("|"):
                flush()
                out.append(line if _TABLE_SEPARATOR_RE.match(line) else _translate_table_row(line, translate_fn))
            elif heading := _HEADING_RE.match(line):
                flush()
                out.append(heading.group(1) + translate_fn(heading.group(2)) + (heading.group(3) or ""))
            elif (item := _LIST_RE.match(line)) or (item := _QUOTE_RE.match(line)):
                flush()
                content = item.group(2)
                out.append(item.group(1) + (translate_fn(content) if content.strip() else content))
            else:
                paragraph.append(line)
            index += 1
        flush()
        _write_text(output, "\n".join(out), newline)


def _translate_table_row(line: str, translate_fn: TranslateFn) -> str:
    """Dịch từng ô của một dòng bảng markdown (tách theo ``|`` không bị escape)."""
    cells = re.split(r"(?<!\\)\|", line)
    return "|".join(
        cell if i in (0, len(cells) - 1) or not cell.strip()
        else cell[: len(cell) - len(cell.lstrip())] + translate_fn(cell.strip()) + cell[len(cell.rstrip()):]
        for i, cell in enumerate(cells)
    )
