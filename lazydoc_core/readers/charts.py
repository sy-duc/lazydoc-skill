"""Đọc số liệu biểu đồ Office (DrawingML chart — dùng chung cho Word, Excel, PowerPoint).

Số liệu lấy từ **cache** mà Office lưu kèm biểu đồ (``c:strCache``, ``c:numCache``). Biểu đồ do code
sinh (vd openpyxl) thường chỉ có tham chiếu ô (``c:f``) mà không có cache → dùng ``resolver`` để lấy
giá trị từ ô (chỉ làm được khi dữ liệu nằm cùng file, như Excel).
"""

from __future__ import annotations

from collections.abc import Callable

from lxml import etree

from lazydoc_core.model import ChartData, ChartSeries
from lazydoc_core.readers.cell_format import format_value
from lazydoc_core.readers.ooxml import q

# Tên phần tử loại biểu đồ trong plotArea → tên ngắn
_CHART_TYPES = {
    "barChart": "bar", "bar3DChart": "bar",
    "lineChart": "line", "line3DChart": "line",
    "pieChart": "pie", "pie3DChart": "pie", "ofPieChart": "pie",
    "doughnutChart": "doughnut",
    "areaChart": "area", "area3DChart": "area",
    "scatterChart": "scatter", "bubbleChart": "bubble",
    "radarChart": "radar", "stockChart": "stock",
    "surfaceChart": "surface", "surface3DChart": "surface",
}
_HORIZONTAL_AXIS_POSITIONS = {"b", "t"}

# Nhận tham chiếu ô (vd "Sheet1!$B$2:$B$5") → danh sách giá trị hiển thị, None nếu không lấy được
RefResolver = Callable[[str], "list[str] | None"]


def _texts(element: etree._Element | None) -> str:
    """Nối chữ rich text (``a:t``) hoặc chuỗi cache (``c:v``) bên trong phần tử."""
    if element is None:
        return ""
    rich = [t.text or "" for t in element.iter(q("a", "t"))]
    if rich:
        return "".join(rich).strip()
    return " ".join((v.text or "").strip() for v in element.iter(q("c", "v"))).strip()


def _cache_points(cache: etree._Element) -> list[str]:
    """Giá trị theo ``idx`` của một cache (điểm thiếu → chuỗi rỗng)."""
    count_el = cache.find(q("c", "ptCount"))
    format_el = cache.find(q("c", "formatCode"))
    number_format = format_el.text if format_el is not None else None
    points: dict[int, str] = {}
    for pt in cache.findall(q("c", "pt")):
        idx = int(pt.get("idx", "0"))
        raw = pt.findtext(q("c", "v"), default="")
        if cache.tag in (q("c", "numCache"), q("c", "numLit")):
            try:
                raw = format_value(float(raw), pt.get("formatCode") or number_format)
            except ValueError:
                pass
        points[idx] = raw
    count = int(count_el.get("val", "0")) if count_el is not None else 0
    size = max(count, max(points, default=-1) + 1)
    return [points.get(i, "") for i in range(size)]


def _data(element: etree._Element | None, resolver: RefResolver | None) -> tuple[list[str], bool]:
    """Giá trị của một nguồn dữ liệu (cat/val/xVal/yVal/tx).

    Returns:
        (danh sách giá trị, có dữ liệu hay không).
    """
    if element is None:
        return [], True
    direct = element.find(q("c", "v"))
    if direct is not None:
        return [direct.text or ""], True
    multi = element.find(f"{q('c', 'multiLvlStrRef')}/{q('c', 'multiLvlStrCache')}")
    if multi is not None:
        # Danh mục nhiều cấp: lvl đầu là cấp trong cùng → ghép "ngoài / trong"
        levels = [_cache_points(lvl) for lvl in multi.findall(q("c", "lvl"))]
        size = max((len(lv) for lv in levels), default=0)
        combined = []
        for i in range(size):
            parts = [lv[i] for lv in reversed(levels) if i < len(lv) and lv[i]]
            combined.append(" / ".join(parts))
        return combined, True
    for tag in ("strCache", "numCache"):
        cache = element.find(f".//{q('c', tag)}")
        if cache is not None:
            return _cache_points(cache), True
    for tag in ("strLit", "numLit"):
        literal = element.find(q("c", tag))
        if literal is not None:
            return _cache_points(literal), True
    formula = element.findtext(f".//{q('c', 'f')}")
    if formula and resolver is not None:
        values = resolver(formula)
        if values is not None:
            return values, True
    return [], formula is None


def _axis_titles(plot_area: etree._Element) -> tuple[str, str]:
    """(tiêu đề trục ngang, tiêu đề trục dọc) theo vị trí trục trên biểu đồ."""
    x_title = y_title = ""
    for axis in plot_area:
        if etree.QName(axis).localname not in ("catAx", "valAx", "dateAx", "serAx"):
            continue
        title = _texts(axis.find(q("c", "title")))
        if not title:
            continue
        position = axis.find(q("c", "axPos"))
        if position is not None and position.get("val") in _HORIZONTAL_AXIS_POSITIONS:
            x_title = x_title or title
        else:
            y_title = y_title or title
    return x_title, y_title


def parse_chart(xml: bytes, resolver: RefResolver | None = None) -> tuple[ChartData | None, list[str]]:
    """Đọc biểu đồ từ nội dung part ``chartN.xml``.

    Args:
        xml: Nội dung XML của part biểu đồ.
        resolver: Hàm lấy giá trị ô theo tham chiếu khi biểu đồ không có cache.

    Returns:
        (ChartData hoặc None nếu không đọc được, danh sách cảnh báo).
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(xml, parser)
    chart = root.find(q("c", "chart"))
    plot_area = chart.find(q("c", "plotArea")) if chart is not None else None
    if plot_area is None:
        return None, ["Không đọc được cấu trúc biểu đồ"]

    types: list[str] = []
    series: list[ChartSeries] = []
    categories: list[str] = []
    missing_data = False
    for group in plot_area:
        name = _CHART_TYPES.get(etree.QName(group).localname)
        if name is None:
            continue
        if name == "bar":
            direction = group.find(q("c", "barDir"))
            name = "column" if direction is None or direction.get("val") == "col" else "bar"
        if name not in types:
            types.append(name)
        for ser in group.findall(q("c", "ser")):
            label, _ = _data(ser.find(q("c", "tx")), resolver)
            cats, cats_ok = _data(ser.find(q("c", "cat")) if ser.find(q("c", "cat")) is not None
                                  else ser.find(q("c", "xVal")), resolver)
            values, values_ok = _data(ser.find(q("c", "val")) if ser.find(q("c", "val")) is not None
                                      else ser.find(q("c", "yVal")), resolver)
            missing_data = missing_data or not (cats_ok and values_ok)
            if cats and not categories:
                categories = cats
            series.append(ChartSeries(" ".join(label).strip() or f"Series {len(series) + 1}", values))

    x_title, y_title = _axis_titles(plot_area)
    data = ChartData(
        chart_type="+".join(types) or "unknown",
        title=_texts(chart.find(q("c", "title"))),
        categories=categories,
        series=series,
        x_title=x_title,
        y_title=y_title,
    )
    warnings = ["Có biểu đồ không lưu sẵn số liệu trong file — chỉ lấy được tiêu đề/tên series"] if missing_data else []
    return data, warnings
