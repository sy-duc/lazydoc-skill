"""Test đọc số liệu biểu đồ từ XML DrawingML chart."""

from __future__ import annotations

from lazydoc_core.model import ChartSeries
from lazydoc_core.readers.charts import parse_chart

NS = (
    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)


def _chart(plot: str, title: str = "") -> bytes:
    title_xml = (
        f"<c:title><c:tx><c:rich><a:p><a:r><a:t>{title}</a:t></a:r></a:p></c:rich></c:tx></c:title>"
        if title else ""
    )
    return f"<c:chartSpace {NS}><c:chart>{title_xml}<c:plotArea>{plot}</c:plotArea></c:chart></c:chartSpace>".encode()


def _str_cache(values: list[str], ref: str = "S!$A$1") -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(values))
    return f'<c:strRef><c:f>{ref}</c:f><c:strCache><c:ptCount val="{len(values)}"/>{pts}</c:strCache></c:strRef>'


def _num_cache(values: list[str], fmt: str = "General") -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(values))
    return (f"<c:numRef><c:f>S!$B$1</c:f><c:numCache><c:formatCode>{fmt}</c:formatCode>"
            f'<c:ptCount val="{len(values)}"/>{pts}</c:numCache></c:numRef>')


def _ser(name: str, cats: list[str], vals: list[str], fmt: str = "General") -> str:
    return (f"<c:ser><c:tx>{_str_cache([name])}</c:tx><c:cat>{_str_cache(cats)}</c:cat>"
            f"<c:val>{_num_cache(vals, fmt)}</c:val></c:ser>")


def _axis(tag: str, position: str, title: str) -> str:
    return (f'<c:{tag}><c:axPos val="{position}"/><c:title><c:tx><c:rich><a:p><a:r><a:t>{title}</a:t>'
            f"</a:r></a:p></c:rich></c:tx></c:title></c:{tag}>")


def test_column_chart_with_titles_axes_and_series() -> None:
    plot = (
        '<c:barChart><c:barDir val="col"/>'
        + _ser("2025", ["Q1", "Q2"], ["10", "12.5"])
        + _ser("2026", ["Q1", "Q2"], ["11", "13"])
        + "</c:barChart>"
        + _axis("catAx", "b", "Quý") + _axis("valAx", "l", "Tỷ đồng")
    )
    chart, warnings = parse_chart(_chart(plot, "Doanh thu"))
    assert warnings == []
    assert chart.chart_type == "column"
    assert chart.title == "Doanh thu"
    assert chart.categories == ["Q1", "Q2"]
    assert chart.series == [ChartSeries("2025", ["10", "12.5"]), ChartSeries("2026", ["11", "13"])]
    assert (chart.x_title, chart.y_title) == ("Quý", "Tỷ đồng")


def test_horizontal_bar_axes_follow_position() -> None:
    plot = ('<c:barChart><c:barDir val="bar"/>' + _ser("s", ["a"], ["1"]) + "</c:barChart>"
            + _axis("catAx", "l", "Hạng mục") + _axis("valAx", "b", "Giá trị"))
    chart, _ = parse_chart(_chart(plot))
    assert chart.chart_type == "bar"
    assert (chart.x_title, chart.y_title) == ("Giá trị", "Hạng mục")


def test_combo_chart_and_percent_format() -> None:
    plot = (
        '<c:barChart><c:barDir val="col"/>' + _ser("Doanh thu", ["T1", "T2"], ["100", "120"]) + "</c:barChart>"
        + "<c:lineChart>" + _ser("Tăng trưởng", ["T1", "T2"], ["0.05", "0.2"], fmt="0%") + "</c:lineChart>"
    )
    chart, _ = parse_chart(_chart(plot))
    assert chart.chart_type == "column+line"
    assert [s.values for s in chart.series] == [["100", "120"], ["5%", "20%"]]


def test_pie_and_direct_series_name() -> None:
    plot = ('<c:pieChart><c:ser><c:tx><c:v>Thị phần</c:v></c:tx><c:cat>' + _str_cache(["A", "B"])
            + "</c:cat><c:val>" + _num_cache(["60", "40"]) + "</c:val></c:ser></c:pieChart>")
    chart, _ = parse_chart(_chart(plot))
    assert chart.chart_type == "pie"
    assert chart.series == [ChartSeries("Thị phần", ["60", "40"])]


def test_scatter_uses_x_and_y_values() -> None:
    plot = ('<c:scatterChart><c:ser><c:xVal>' + _num_cache(["1", "2"]) + "</c:xVal><c:yVal>"
            + _num_cache(["3.5", "7"]) + "</c:yVal></c:ser></c:scatterChart>")
    chart, _ = parse_chart(_chart(plot))
    assert chart.chart_type == "scatter"
    assert chart.categories == ["1", "2"]
    assert chart.series == [ChartSeries("Series 1", ["3.5", "7"])]


def test_sparse_points_keep_positions() -> None:
    cache = ('<c:numRef><c:numCache><c:ptCount val="3"/><c:pt idx="0"><c:v>1</c:v></c:pt>'
             '<c:pt idx="2"><c:v>3</c:v></c:pt></c:numCache></c:numRef>')
    chart, _ = parse_chart(_chart(f"<c:lineChart><c:ser><c:val>{cache}</c:val></c:ser></c:lineChart>"))
    assert chart.series[0].values == ["1", "", "3"]


def test_multi_level_categories() -> None:
    cat = ('<c:cat><c:multiLvlStrRef><c:multiLvlStrCache><c:ptCount val="2"/>'
           '<c:lvl><c:pt idx="0"><c:v>Q1</c:v></c:pt><c:pt idx="1"><c:v>Q2</c:v></c:pt></c:lvl>'
           '<c:lvl><c:pt idx="0"><c:v>2026</c:v></c:pt></c:lvl>'
           "</c:multiLvlStrCache></c:multiLvlStrRef></c:cat>")
    chart, _ = parse_chart(_chart(f"<c:barChart><c:ser>{cat}<c:val>{_num_cache(['1', '2'])}</c:val></c:ser></c:barChart>"))
    assert chart.categories == ["2026 / Q1", "Q2"]


def test_missing_cache_uses_resolver_or_warns() -> None:
    plot = ("<c:lineChart><c:ser><c:cat><c:strRef><c:f>'Doanh thu'!$A$2:$A$3</c:f></c:strRef></c:cat>"
            "<c:val><c:numRef><c:f>'Doanh thu'!$B$2:$B$3</c:f></c:numRef></c:val></c:ser></c:lineChart>")
    lookup = {"'Doanh thu'!$A$2:$A$3": ["T1", "T2"], "'Doanh thu'!$B$2:$B$3": ["5", "6"]}
    chart, warnings = parse_chart(_chart(plot), resolver=lookup.get)
    assert warnings == []
    assert chart.categories == ["T1", "T2"] and chart.series[0].values == ["5", "6"]

    chart, warnings = parse_chart(_chart(plot))
    assert chart.series[0].values == []
    assert warnings and "không lưu sẵn số liệu" in warnings[0]


def test_invalid_structure() -> None:
    chart, warnings = parse_chart(f"<c:chartSpace {NS}/>".encode())
    assert chart is None and warnings
