"""Định dạng giá trị ô bảng tính thành chuỗi hiển thị (xấp xỉ cách Excel hiển thị).

Chỉ xử lý các định dạng phổ biến: phần trăm, số thập phân cố định, phân cách hàng nghìn, khoa học,
ngày/giờ. Ký hiệu tiền tệ, màu, điều kiện trong format code bị bỏ qua — giá trị số vẫn đúng.
"""

from __future__ import annotations

import datetime as dt
import re

# Phần trong format code không ảnh hưởng tới con số: chuỗi "...", [màu/điều kiện], \x, _x, *x
_FORMAT_NOISE_RE = re.compile(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.')
_DECIMALS_RE = re.compile(r"0\.(0+)")


def format_value(value: object, number_format: str | None = None) -> str:
    """Chuỗi hiển thị của một giá trị ô.

    Args:
        value: Giá trị ô (str, int, float, bool, datetime, date, time, timedelta).
        number_format: Format code Excel của ô (vd ``0.00%``, ``#,##0``); None = General.

    Returns:
        Chuỗi hiển thị; ``""`` với ô rỗng.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0, 0):
            return value.date().isoformat()
        if value.date() in (dt.date(1899, 12, 30), dt.date(1899, 12, 31), dt.date(1900, 1, 1)):
            return value.time().isoformat(timespec="seconds")
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, (int, float)):
        return _format_number(float(value) if isinstance(value, float) else value, number_format)
    return str(value)


def _format_number(value: int | float, number_format: str | None) -> str:
    section = (number_format or "General").split(";")[0]
    clean = _FORMAT_NOISE_RE.sub("", section)
    decimals_match = _DECIMALS_RE.search(clean)
    decimals = len(decimals_match.group(1)) if decimals_match else 0
    thousands = "#,##" in clean or "0,0" in clean

    if "%" in clean:
        return f"{value * 100:.{decimals}f}%"
    if re.search(r"E[+-]", clean, re.I):
        return f"{value:.{decimals}E}"
    if "0" in clean or "#" in clean:
        return f"{value:,.{decimals}f}" if thousands else f"{value:.{decimals}f}"
    # General
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.10g}"
    return str(value)
