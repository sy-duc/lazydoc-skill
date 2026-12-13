"""Test CsvReader: encoding, dấu phân cách, bảng tách bởi dòng trống."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

from lazydoc_core.model import Table
from lazydoc_core.readers import ReadOptions, get_reader
from lazydoc_core.readers.base import AssetStore, ReadResult
from lazydoc_core.readers.csv_reader import detect_delimiter
from lazydoc_core.text_encoding import decode_text


# Dấu thanh tiếng Việt (huyền, sắc, ngã, hỏi, nặng) — cp1258 lưu dạng ký tự dấu rời
_TONE_MARKS = {"̀", "́", "̃", "̉", "̣"}


def to_cp1258(text: str) -> bytes:
    """Encode như phần mềm Windows tiếng Việt: nguyên âm giữ dấu mũ/trăng/móc, dấu thanh tách rời."""
    out = []
    for ch in text:
        try:
            out.append(ch.encode("cp1258"))
        except UnicodeEncodeError:
            decomposed = unicodedata.normalize("NFD", ch)
            base = unicodedata.normalize("NFC", "".join(c for c in decomposed if c not in _TONE_MARKS))
            tones = "".join(c for c in decomposed if c in _TONE_MARKS)
            out.append((base + tones).encode("cp1258"))
    return b"".join(out)


def _read(path: Path, max_rows: int | None = 2000) -> ReadResult:
    return get_reader(path).read(path, AssetStore(path.parent / "a", "a"), ReadOptions(max_rows))


def _tables(result: ReadResult) -> list[Table]:
    return [b for b in result.document.sections[0].blocks if isinstance(b, Table)]


@pytest.mark.parametrize(
    ("text", "encoding", "expected"),
    [
        ("Tên,Số\nAn,1\n", "utf-8", "utf-8"),
        ("Tên,Số\nAn,1\n", "utf-8-sig", "utf-8-sig"),
        ("Tên,Số\nAn,1\n", "utf-16", "utf-16"),
        ("名前,売上\n田中,100\n", "cp932", "cp932"),
        ("Tên,Số lượng\nHà Nội,1\n", "cp1258", "cp1258"),
    ],
)
def test_decode_text(text: str, encoding: str, expected: str) -> None:
    raw = to_cp1258(text) if encoding == "cp1258" else text.encode(encoding)
    decoded, detected = decode_text(raw)
    assert detected == expected
    assert decoded.replace("\r\n", "\n") == text


def test_detect_delimiter() -> None:
    assert detect_delimiter("a;b;c\n1;2;3\n") == ";"
    assert detect_delimiter("a\tb\n1\t2\n") == "\t"
    assert detect_delimiter("chỉ một cột\n") == ","


def test_csv_semicolon_vietnamese_windows(tmp_path: Path) -> None:
    path = tmp_path / "dữ liệu.csv"
    path.write_bytes(to_cp1258("Tên;Số lượng\nHà Nội;12\nĐà Nẵng;7\n"))
    result = _read(path)
    table = _tables(result)[0]
    assert table.has_header
    assert table.rows == [["Tên", "Số lượng"], ["Hà Nội", "12"], ["Đà Nẵng", "7"]]
    assert result.document.metadata["delimiter"] == ";"
    assert any("cp1258" in w for w in result.warnings)


def test_tsv_and_quoted_newlines(tmp_path: Path) -> None:
    path = tmp_path / "a.tsv"
    path.write_text('Tên\tGhi chú\nAn\t"dòng 1\ndòng 2"\n', encoding="utf-8")
    table = _tables(_read(path))[0]
    assert table.rows[1] == ["An", "dòng 1\ndòng 2"]


def test_blank_lines_split_tables_and_truncation(tmp_path: Path) -> None:
    path = tmp_path / "b.csv"
    lines = ["Tên,Số"] + [f"a{i},{i}" for i in range(5)] + ["", "", "Tổng,10"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert len(_tables(_read(path))) == 2
    truncated = _read(path, max_rows=3)
    assert len(_tables(truncated)[0].rows) == 3
    assert truncated.document.metadata["truncated_rows"] == 4


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "rong.csv"
    path.write_bytes(b"")
    assert not _tables(_read(path))


def test_vietnamese_number_format_stats(tmp_path: Path) -> None:
    """Tái hiện: CSV kế toán VN ``1.500.000`` — thống kê cũ đọc ``1.500`` thành 1,5 (lệch 1000 lần)."""
    from lazydoc_core.markdown.table_stats import document_table_stats

    amounts = ["1.500.000", "250.000", "12.500", "800"]
    lines = ["Mã;Nhóm;Số tiền"] + [f"{i};{'X' if i % 2 else 'Y'};{amounts[i % 4]}" for i in range(60)]
    path = tmp_path / "vn.csv"
    path.write_text("\n".join(lines), encoding="utf-8")
    stats = document_table_stats(_read(path).document)
    column = next(c for c in stats[0]["columns"] if c["name"] == "Số tiền")
    assert column["type"] == "number"
    assert column["sum"] == (1_500_000 + 250_000 + 12_500 + 800) * 15
    # Markdown giữ nguyên chuỗi gốc
    assert _tables(_read(path))[0].rows[1][2] == "1.500.000"


def test_truncated_csv_stats_cover_all_rows(tmp_path: Path) -> None:
    from lazydoc_core.markdown.table_stats import document_table_stats

    path = tmp_path / "big.csv"
    path.write_text("Nhóm,Giá trị\n" + "".join(f"{'X' if i < 100 else 'Y'},10\n" for i in range(200)), encoding="utf-8")
    result = _read(path, max_rows=50)
    assert len(_tables(result)[0].rows) == 50
    stats = document_table_stats(result.document)[0]
    assert stats["rows"] == 200
    assert stats["rows_in_markdown"] == 49
    assert dict(stats["columns"][0]["counts"]) == {"X": 100, "Y": 100}
