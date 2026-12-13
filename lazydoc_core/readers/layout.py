"""Sắp xếp phần tử theo thứ tự đọc dựa trên vị trí (dùng cho shape Word, shape/slide PowerPoint)."""

from __future__ import annotations

from typing import TypeVar

T = TypeVar("T")

# Hai phần tử lệch nhau theo chiều dọc ít hơn ngưỡng này (EMU, ~0.25 inch) coi như cùng một hàng
SAME_ROW_EMU = 228600


def reading_order(items: list[tuple[int | None, int | None, int, T]]) -> list[tuple[int | None, int | None, int, T]]:
    """Sắp trên→dưới, trái→phải; phần tử cùng hàng (lệch dọc < ngưỡng) sắp theo x.

    Phần tử không có tọa độ giữ thứ tự gặp và đứng sau cùng.

    Args:
        items: Danh sách (y, x, thứ tự gặp, dữ liệu).

    Returns:
        Danh sách đã sắp xếp.
    """
    positioned = sorted((s for s in items if s[0] is not None), key=lambda s: (s[0], s[1] or 0, s[2]))
    rows: list[list[tuple[int | None, int | None, int, T]]] = []
    for item in positioned:
        if rows and item[0] - rows[-1][0][0] < SAME_ROW_EMU:
            rows[-1].append(item)
        else:
            rows.append([item])
    ordered = [s for row in rows for s in sorted(row, key=lambda s: (s[1] or 0, s[2]))]
    return ordered + [s for s in items if s[0] is None]


# Khung chữ nhật (x0, y0, x1, y1) kèm dữ liệu
Box = tuple[float, float, float, float]

_MIN_COLUMN_ITEMS = 3


def find_gutter(boxes: list[Box], page_width: float) -> float | None:
    """Tìm đường phân cột dọc ở giữa trang: không khối nào cắt ngang và mỗi bên có đủ khối.

    Returns:
        Hoành độ đường phân cột, hoặc None nếu trang một cột.
    """
    center = page_width / 2
    candidates = sorted(
        (x for x in range(int(page_width * 0.3), int(page_width * 0.7), 4)), key=lambda x: abs(x - center)
    )
    for x in candidates:
        crossing = [b for b in boxes if b[0] < x < b[2]]
        left = [b for b in boxes if b[2] <= x]
        right = [b for b in boxes if b[0] >= x]
        if len(left) >= _MIN_COLUMN_ITEMS and len(right) >= _MIN_COLUMN_ITEMS and len(crossing) <= len(boxes) // 4:
            return float(x)
    return None


def column_order(items: list[tuple[Box, T]], page_width: float) -> list[T]:
    """Thứ tự đọc cho trang có thể nhiều cột (PDF).

    Trang hai cột: khối cắt ngang đường phân cột (tiêu đề, bảng rộng) chia trang thành các đoạn;
    trong mỗi đoạn đọc hết cột trái rồi tới cột phải. Trang một cột: trên→dưới, trái→phải.

    Args:
        items: Danh sách (khung, dữ liệu).
        page_width: Chiều rộng trang.

    Returns:
        Dữ liệu theo thứ tự đọc.
    """
    boxes = [box for box, _ in items]
    gutter = find_gutter(boxes, page_width)
    if gutter is None:
        ordered = sorted(items, key=lambda it: (round(it[0][1] / 3), it[0][0]))
        return [data for _, data in ordered]

    spanning = sorted((it for it in items if it[0][0] < gutter < it[0][2]), key=lambda it: it[0][1])
    columns = [it for it in items if not (it[0][0] < gutter < it[0][2])]
    result: list[T] = []
    previous_bottom = float("-inf")
    for stop in [*spanning, None]:
        top = stop[0][1] if stop is not None else float("inf")
        segment = [it for it in columns if previous_bottom <= it[0][1] < top]
        left = sorted((it for it in segment if it[0][2] <= gutter), key=lambda it: it[0][1])
        right = sorted((it for it in segment if it[0][2] > gutter), key=lambda it: it[0][1])
        result += [data for _, data in left + right]
        if stop is not None:
            result.append(stop[1])
            previous_bottom = stop[0][1]
    return result
