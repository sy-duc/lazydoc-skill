"""Test tiện ích file: sanitize tên, tránh trùng, ghi atomic."""

from __future__ import annotations

from pathlib import Path

import pytest

from lazydoc_core.fileio import (
    atomic_output,
    atomic_write_text,
    sanitize_filename,
    unique_path,
)


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        # Các ca port từ test của tool cũ (fallback đổi từ "translated" sang tham số)
        ("thử nghiệm\n    ⟦2⟧ về các kỹ năng của claude", "thử nghiệm ⟦2⟧ về các kỹ năng của claude"),
        ("report\t2026", "report 2026"),
        ("report. ", "report"),
        ("CON", "document_CON"),
        ("nul.txt", "document_nul.txt"),
        ('<>:"/\\|?*', "document"),
    ],
)
def test_sanitize_filename(raw_name: str, expected: str) -> None:
    assert sanitize_filename(raw_name) == expected


def test_sanitize_filename_custom_fallback() -> None:
    assert sanitize_filename("", fallback="translated") == "translated"


def test_sanitize_filename_limits_length() -> None:
    assert len(sanitize_filename("a" * 300)) == 180


def test_unique_path(tmp_path: Path) -> None:
    target = tmp_path / "báo cáo.md"
    assert unique_path(target) == target
    target.write_text("x", encoding="utf-8")
    (tmp_path / "báo cáo (1).md").write_text("x", encoding="utf-8")
    assert unique_path(target) == tmp_path / "báo cáo (2).md"


def test_atomic_write_text_utf8_lf(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "a.md"
    atomic_write_text(target, "dòng 1\ndòng 2\n")
    assert target.read_bytes() == "dòng 1\ndòng 2\n".encode("utf-8")
    assert list(target.parent.iterdir()) == [target]


def test_atomic_output_keeps_suffix_and_replaces(tmp_path: Path) -> None:
    target = tmp_path / "out.docx"
    target.write_text("cũ", encoding="utf-8")
    with atomic_output(target) as tmp:
        assert tmp.parent == tmp_path and tmp.suffix == ".docx"
        tmp.write_text("mới", encoding="utf-8")
        assert target.read_text(encoding="utf-8") == "cũ"
    assert target.read_text(encoding="utf-8") == "mới"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_output_failure_leaves_target_untouched(tmp_path: Path) -> None:
    target = tmp_path / "out.xlsx"
    target.write_text("gốc", encoding="utf-8")
    with pytest.raises(RuntimeError):
        with atomic_output(target) as tmp:
            tmp.write_text("dở dang", encoding="utf-8")
            raise RuntimeError("hỏng giữa chừng")
    assert target.read_text(encoding="utf-8") == "gốc"
    assert list(tmp_path.iterdir()) == [target]
