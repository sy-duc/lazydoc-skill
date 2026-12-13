"""Test các helper port từ tool cũ: content_filter, errors, logging_utils."""

from __future__ import annotations

import errno
from pathlib import Path

from lazydoc_core.content_filter import filter_excel_table, filter_text_lines
from lazydoc_core.errors import FILE_ACCESS_ERROR_MESSAGE, format_file_error
from lazydoc_core.logging_utils import format_size, safe_file_label, sanitize_error

# --- content_filter ---


def test_filter_excel_table_drops_empty_rows_and_columns() -> None:
    rows = [["a", "", "b"], ["", " ", ""], ["c", "", "d"]]
    assert filter_excel_table(rows) == [["a", "b"], ["c", "d"]]


def test_filter_excel_table_ragged_rows() -> None:
    assert filter_excel_table([["a", ""], ["b"]]) == [["a"], ["b"]]


def test_filter_excel_table_all_empty() -> None:
    assert filter_excel_table([["", " "]]) == []


def test_filter_text_lines() -> None:
    lines = ["Tiêu đề", "-----", "  12  ", "", "Nội dung 2026", "= = ="]
    assert filter_text_lines(lines) == ["Tiêu đề", "Nội dung 2026"]


# --- errors (port test cũ) ---


def test_format_permission_error() -> None:
    assert format_file_error(PermissionError("Permission denied")) == FILE_ACCESS_ERROR_MESSAGE


def test_format_eacces_os_error() -> None:
    assert format_file_error(OSError(errno.EACCES, "Access denied")) == FILE_ACCESS_ERROR_MESSAGE


def test_format_windows_sharing_violation() -> None:
    error = OSError("locked")
    error.winerror = 32  # type: ignore[attr-defined]
    assert format_file_error(error) == FILE_ACCESS_ERROR_MESSAGE


def test_format_other_error_keeps_original_message() -> None:
    assert format_file_error(ValueError("File lỗi")) == "File lỗi"


# --- logging_utils ---


def test_sanitize_error_redacts_secrets() -> None:
    message = sanitize_error("password=abc123 token: xyz Bearer aaa.bbb sk-1234567890abc mật khẩu=123")
    for secret in ("abc123", "xyz", "aaa.bbb", "sk-1234567890abc", "=123"):
        assert secret not in message
    assert message.count("[REDACTED]") == 5


def test_sanitize_error_single_line_and_truncated() -> None:
    message = sanitize_error("dòng 1\ndòng 2" + "x" * 1000)
    assert "\n" not in message
    assert len(message) == 500


def test_safe_file_label_hides_name(tmp_path: Path) -> None:
    file = tmp_path / "hợp đồng mật.docx"
    file.write_bytes(b"x" * 2048)
    label = safe_file_label(file)
    assert "hợp đồng" not in label
    assert label.endswith("ext=.docx, size=2.0KB")


def test_safe_file_label_missing_and_none(tmp_path: Path) -> None:
    assert safe_file_label(None) == "file=unknown"
    assert safe_file_label(tmp_path / "x.pdf").endswith("ext=.pdf")


def test_format_size() -> None:
    assert format_size(10) == "10B"
    assert format_size(1536) == "1.5KB"
    assert format_size(3 * 1024 * 1024) == "3.0MB"
