"""Test tag inline và nhận diện chuỗi không cần dịch."""

from __future__ import annotations

import pytest

from lazydoc_core.translate.mask import should_translate
from lazydoc_core.translate.tags import escape_literal, strip_tags, tokenize, validate


def test_tokenize_spans_links_placeholders() -> None:
    tokens = [(t.kind, t.value) for t in tokenize("A ⟦1⟧đậm⟦/1⟧ ⟦a1⟧link⟦/a1⟧ ⟦x1⟧")]
    assert tokens == [
        ("text", "A "), ("open", "1"), ("text", "đậm"), ("close", "1"), ("text", " "),
        ("open", "a1"), ("text", "link"), ("close", "a1"), ("text", " "), ("placeholder", "x1"),
    ]


def test_strip_and_escape() -> None:
    assert strip_tags("Doanh thu ⟦1⟧tăng⟦/1⟧ ⟦x1⟧") == "Doanh thu tăng "
    assert escape_literal("mảng ⟦0⟧") == "mảng 〚0〛"


@pytest.mark.parametrize(
    ("translated", "ok"),
    [
        ("Revenue ⟦1⟧grew⟦/1⟧ this quarter ⟦x1⟧", True),
        ("⟦x1⟧ Revenue this quarter ⟦1⟧grew⟦/1⟧", True),  # đổi vị trí tag: hợp lệ
        ("Revenue grew this quarter ⟦x1⟧", False),  # thiếu tag
        ("Revenue ⟦1⟧grew⟦/1⟧ ⟦x1⟧ ⟦x1⟧", False),  # tag lặp
        ("Revenue ⟦/1⟧grew⟦1⟧ ⟦x1⟧", False),  # đóng trước mở
        ("Revenue ⟦1⟧grew⟦/1⟧ ⟦x2⟧", False),  # tag lạ
    ],
)
def test_validate(translated: str, ok: bool) -> None:
    source = "Doanh thu ⟦1⟧tăng⟦/1⟧ trong quý ⟦x1⟧"
    assert (validate(source, translated) == []) is ok


def test_validate_nested_order() -> None:
    source = "⟦a1⟧xem ⟦1⟧đây⟦/1⟧⟦/a1⟧"
    assert validate(source, "⟦a1⟧see ⟦1⟧here⟦/1⟧⟦/a1⟧") == []
    assert validate(source, "⟦a1⟧see ⟦1⟧here⟦/a1⟧⟦/1⟧") != []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Doanh thu", True),
        ("売上高", True),
        ("Q1", False),  # in hoa + số → coi là mã, giữ nguyên (Q1 thường giữ nguyên khi dịch)
        ("   ", False),
        ("1,234,568", False),
        ("12.34%", False),
        ("2026-09-27", False),
        ("=SUM(A1:A3)", False),
        ("https://example.com/a", False),
        ("www.example.com", False),
        ("nguyen.a@example.com", False),
        ("C:\\Users\\a\\file.docx", False),
        ("INV-2024-001", False),
        ("ABC123", False),
        ("⟦x1⟧", False),
        ("Xem https://example.com để biết thêm", True),
        ("ID", True),  # không có số → vẫn dịch (có thể là chữ viết tắt cần giữ, để người dịch quyết)
    ],
)
def test_should_translate(text: str, expected: bool) -> None:
    assert should_translate(text) is expected


def test_validate_requires_same_tabs_and_line_breaks() -> None:
    """Tái hiện: bản dịch bỏ tab ("Họ tên:\tNguyễn Văn A") vẫn được chấp nhận → mất căn cột biểu mẫu,
    dòng ký tên."""
    source = "Họ tên:\tNguyễn Văn A\tChức vụ:\tGiám đốc"
    assert validate(source, "Full name:\tNguyen Van A\tPosition:\tDirector") == []
    tab_errors = validate(source, "Full name: Nguyen Van A Position: Director")
    assert tab_errors and "tab" in tab_errors[0]
    line_errors = validate("Dòng 1\nDòng 2", "Line 1 Line 2")
    assert line_errors and "ngắt dòng" in line_errors[0]
