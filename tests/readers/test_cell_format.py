"""Test định dạng giá trị ô."""

from __future__ import annotations

import datetime as dt

import pytest

from lazydoc_core.readers.cell_format import format_value


@pytest.mark.parametrize(
    ("value", "number_format", "expected"),
    [
        (None, None, ""),
        ("chữ", None, "chữ"),
        (True, None, "TRUE"),
        (12, None, "12"),
        (12.0, "General", "12"),
        (0.1 + 0.2, "General", "0.3"),
        (0.1234, "0.00%", "12.34%"),
        (0.5, "0%", "50%"),
        (1234567.891, "#,##0", "1,234,568"),
        (1234567.891, "#,##0.00", "1,234,567.89"),
        (3.14159, "0.00", "3.14"),
        (1234.5, '"₫"#,##0.0;[Red]-"₫"#,##0.0', "1,234.5"),
        (12345.678, "0.00E+00", "1.23E+04"),
        (dt.datetime(2026, 9, 27), "dd/mm/yyyy", "2026-09-27"),
        (dt.datetime(2026, 9, 27, 14, 30), "dd/mm/yyyy hh:mm", "2026-09-27 14:30"),
        (dt.datetime(1899, 12, 30, 8, 15), "hh:mm", "08:15:00"),
        (dt.time(9, 5), None, "09:05:00"),
        (dt.timedelta(hours=26), "[h]:mm", "1 day, 2:00:00"),
    ],
)
def test_format_value(value: object, number_format: str | None, expected: str) -> None:
    assert format_value(value, number_format) == expected
