"""Thống kê bảng lớn để kèm trong kết quả ``convert`` (trường ``table_stats``).

Bảng nhiều hàng (sheet Excel, CSV) khó tóm tắt bằng cách đọc: Claude muốn đếm/cộng nên tự viết script
— bị hỏi quyền, và giá trị hiếm (vd 1 hợp đồng bị hủy giữa 1600 hàng) dễ bị bỏ sót. Thống kê tính sẵn
ở đây: cột số (tổng, min, max, trung bình), cột phân loại (đếm từng giá trị — giá trị hiếm hiện ở cuối),
tổng cột số theo từng nhóm phân loại. Số đọc lại từ chuỗi hiển thị của reader (``1,234,568``,
``12.34%`` → 12.34, ``1.5E+03``).

Dấu phân cách: giá trị Excel do reader định dạng luôn dùng ``.`` thập phân; CSV/bảng Word/PDF có thể
viết kiểu VN (``1.500.000``, ``12,5``). Khi không biết trước, dấu phân cách được xác định theo **cả
cột**; cột mà mọi giá trị đều đọc được theo cả hai cách (``1.500``) không bị đoán — báo cả hai kết quả.
Thống kê tính trên toàn bộ dữ liệu, kể cả hàng bị cắt khỏi markdown (``Table.omitted_rows``).
"""

from __future__ import annotations

import re
from collections import Counter

from lazydoc_core.model import Document, Table

MIN_DATA_ROWS = 50
MAX_CATEGORIES = 30  # cột có ≤ ngần này giá trị khác nhau (và lặp lại nhiều) → cột phân loại
MAX_GROUPS = 12  # cột phân loại dùng để tính tổng theo nhóm
MAX_GROUP_VALUE_COLUMNS = 3
MAX_TABLES = 10
NUMERIC_SHARE = 0.9  # tỉ lệ ô (khác rỗng) phải là số để coi là cột số
_EXAMPLES = 3

# Dấu ``.`` thập phân, ``,`` phân cách nghìn (giá trị Excel do reader định dạng): 1,234,568.5
_DOT_DECIMAL_RE = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
# Dấu ``,`` thập phân, ``.`` phân cách nghìn (kiểu VN/châu Âu): 1.234.568,5
_COMMA_DECIMAL_RE = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?")
_SCIENTIFIC_RE = re.compile(r"-?\d+(\.\d+)?E[+-]\d+", re.I)

AMBIGUOUS_NOTE = (
    "Không rõ dấu phân cách: '.'/',' có thể là phân cách nghìn hoặc dấu thập phân — chọn cách đọc theo "
    "ngữ cảnh (vd tiền VND thường dùng '.' phân cách nghìn)"
)


def parse_number(text: str, decimal_separator: str = ".") -> float | None:
    """Số từ chuỗi hiển thị trong ô; None nếu không phải số.

    Args:
        text: Chuỗi ô (vd ``1,234,568``, ``-12.5``, ``12.34%``, ``1.5E+03``; kiểu VN ``1.500.000``).
        decimal_separator: Dấu thập phân — ``.`` (``1,234.5``) hoặc ``,`` (``1.234,5``).

    Returns:
        Giá trị số (phần trăm giữ con số hiển thị: ``12.34%`` → 12.34), hoặc None.
    """
    value = text.strip()
    if value.endswith("%"):
        value = value[:-1].strip()
    if decimal_separator == ",":
        if _COMMA_DECIMAL_RE.fullmatch(value):
            return float(value.replace(".", "").replace(",", "."))
        return None
    if _SCIENTIFIC_RE.fullmatch(value):
        return float(value)
    if _DOT_DECIMAL_RE.fullmatch(value):
        return float(value.replace(",", ""))
    return None


def _is_numeric(numbers: list[float | None], filled: int) -> bool:
    return filled > 0 and sum(n is not None for n in numbers) >= NUMERIC_SHARE * filled


def _column_numbers(
    cells: list[str], filled: int, decimal_separator: str | None,
) -> tuple[list[float | None] | None, dict[str, list[float | None]] | None]:
    """Đọc số của một cột.

    Returns:
        (số theo từng ô nếu là cột số, None nếu không) và — khi không biết trước dấu phân cách mà cả
        hai cách đọc đều hợp lệ nhưng cho kết quả khác nhau — dict hai cách đọc để báo cả hai.
    """
    def read(separator: str) -> list[float | None]:
        return [parse_number(cell, separator) if cell else None for cell in cells]

    if decimal_separator is not None:
        numbers = read(decimal_separator)
        return (numbers if _is_numeric(numbers, filled) else None), None
    dot, comma = read("."), read(",")
    dot_ok, comma_ok = _is_numeric(dot, filled), _is_numeric(comma, filled)
    if dot_ok and (not comma_ok or dot == comma):
        return dot, None
    if comma_ok and not dot_ok:
        return comma, None
    if dot_ok and comma_ok:
        grouping = _grouping_separator(cells)
        if grouping == ",":
            return dot, None
        if grouping == ".":
            return comma, None
        return None, {"as_dot_decimal": dot, "as_comma_decimal": comma}
    return None, None


def _grouping_separator(cells: list[str]) -> str | None:
    """Phân xử cột mơ hồ nhờ các số **không** có dấu phân cách trong cùng cột.

    Cột chỉ dùng một loại dấu (``.`` hoặc ``,``) và có cả số trơn: số trơn đều < 1000 → dấu đó là phân
    cách nghìn (số ≥ 1000 luôn được nhóm: ``990``, ``1,000``); có số trơn ≥ 1000 → dấu đó là dấu thập
    phân. Không có số trơn hoặc dùng lẫn hai loại dấu → None (không đoán).
    """
    filled = [cell.strip().rstrip("%").strip().lstrip("-") for cell in cells if cell.strip()]
    separators = {ch for cell in filled for ch in cell if ch in ".,"}
    plain = [cell for cell in filled if cell.isdigit()]
    if len(separators) != 1 or not plain:
        return None
    separator = separators.pop()
    if all(len(cell.lstrip("0") or "0") <= 3 for cell in plain):
        return separator
    return "," if separator == "." else "."


def _number_summary(numbers: list[float | None]) -> dict[str, int | float]:
    parsed = [n for n in numbers if n is not None]
    return {
        "sum": _clean(sum(parsed)),
        "min": _clean(min(parsed)),
        "max": _clean(max(parsed)),
        "mean": _clean(sum(parsed) / len(parsed)),
    }


def _clean(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 4)


def _grid(table: Table) -> tuple[list[str], list[list[str]]]:
    """Tên cột + hàng dữ liệu (ô gộp được điền giá trị như khi render markdown)."""
    width = max((len(row) for row in table.rows), default=0)
    rows = [list(row) + [""] * (width - len(row)) for row in table.rows]
    for merge in table.merges:
        if merge.min_row >= len(rows) or merge.min_col >= width:
            continue
        value = rows[merge.min_row][merge.min_col]
        for r in range(merge.min_row, min(merge.max_row, len(rows) - 1) + 1):
            for c in range(merge.min_col, min(merge.max_col, width - 1) + 1):
                rows[r][c] = value
    if table.has_header and rows:
        names, data = rows[0], rows[1:]
    else:
        names, data = list(table.column_labels or []), rows
    # Hàng bị cắt khỏi markdown vẫn là dữ liệu thật — thống kê phải phủ cả chúng
    data = data + [(list(row) + [""] * width)[:width] for row in table.omitted_rows]
    names = (names + [""] * width)[:width]
    names = [name.strip() or f"Cột {i + 1}" for i, name in enumerate(names)]
    seen: Counter[str] = Counter()
    unique = []
    for name in names:
        seen[name] += 1
        unique.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return unique, data


def _is_index(values: list[float]) -> bool:
    """Cột số thứ tự (1, 2, 3...) — tổng theo nhóm của cột này vô nghĩa."""
    return len(values) > 1 and all(b - a == 1 for a, b in zip(values, values[1:]))


def profile_table(table: Table) -> dict[str, object] | None:
    """Thống kê một bảng; None nếu bảng nhỏ hơn ``MIN_DATA_ROWS`` hàng dữ liệu.

    Args:
        table: Bảng trong mô hình tài liệu.

    Returns:
        Dict ``rows``, ``columns`` (mỗi cột: ``name``, ``type`` = number/category/text, ``count``,
        ``empty`` và số liệu theo loại), ``group_sums`` (tổng cột số theo từng giá trị cột phân loại).
    """
    names, data = _grid(table)
    if len(data) < MIN_DATA_ROWS:
        return None
    columns: list[dict[str, object]] = []
    numeric: dict[int, list[float | None]] = {}
    categories: dict[int, list[str]] = {}
    for index, name in enumerate(names):
        cells = [row[index].strip() for row in data]
        filled = [cell for cell in cells if cell]
        if not filled:
            continue
        column: dict[str, object] = {"name": name, "count": len(filled), "empty": len(cells) - len(filled)}
        numbers, readings = _column_numbers(cells, len(filled), table.decimal_separator)
        counts = Counter(filled)
        if numbers is not None:
            column.update({"type": "number", **_number_summary(numbers)})
            if not _is_index([n for n in numbers if n is not None]):
                numeric[index] = numbers
        elif readings is not None:
            # Không đoán dấu phân cách — đoán sai lệch 1000 lần; báo cả hai cách đọc, không tính theo nhóm
            column.update({
                "type": "number_ambiguous",
                "note": AMBIGUOUS_NOTE,
                **{key: _number_summary(values) for key, values in readings.items()},
            })
        elif len(counts) <= MAX_CATEGORIES and len(counts) <= len(filled) / 2:
            column.update({"type": "category", "counts": [[value, n] for value, n in counts.most_common()]})
            if len(counts) <= MAX_GROUPS:
                categories[index] = cells
        else:
            column.update({
                "type": "text",
                "distinct": len(counts),
                "examples": list(dict.fromkeys(filled))[:_EXAMPLES],
            })
        columns.append(column)

    group_sums = []
    for cat_index, cells in categories.items():
        for num_index in list(numeric)[:MAX_GROUP_VALUE_COLUMNS]:
            sums: dict[str, float] = {}
            for key, number in zip(cells, numeric[num_index]):
                if key and number is not None:
                    sums[key] = sums.get(key, 0.0) + number
            group_sums.append({
                "by": names[cat_index],
                "column": names[num_index],
                "sums": [[key, _clean(total)] for key, total in sorted(sums.items(), key=lambda kv: -kv[1])],
            })
    profile: dict[str, object] = {"rows": len(data)}
    if table.omitted_rows:
        profile["rows_in_markdown"] = len(data) - len(table.omitted_rows)
    profile["columns"] = columns
    if group_sums:
        profile["group_sums"] = group_sums
    return profile


def document_table_stats(document: Document) -> list[dict[str, object]]:
    """Thống kê mọi bảng lớn trong tài liệu (tối đa ``MAX_TABLES`` bảng), kèm tên sheet/phần chứa bảng.

    Args:
        document: Tài liệu đã đọc.

    Returns:
        Danh sách thống kê; rỗng nếu không có bảng lớn.
    """
    result: list[dict[str, object]] = []
    for section in document.sections:
        tables = [block for block in section.blocks if isinstance(block, Table)]
        for number, table in enumerate(tables, start=1):
            profile = profile_table(table)
            if profile is None:
                continue
            entry: dict[str, object] = {"section": section.title}
            if len(tables) > 1:
                entry["table"] = number
            if table.title:
                entry["title"] = table.title
            entry.update(profile)
            result.append(entry)
            if len(result) == MAX_TABLES:
                return result
    return result
