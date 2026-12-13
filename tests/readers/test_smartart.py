"""Test đọc chữ SmartArt theo cấp cha–con."""

from __future__ import annotations

from lazydoc_core.readers.smartart import parse_smartart

NS = (
    'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)


def _pt(model_id: str, text: str = "", pt_type: str | None = None) -> str:
    type_attr = f' type="{pt_type}"' if pt_type else ""
    body = f"<dgm:t><a:p><a:r><a:t>{text}</a:t></a:r></a:p></dgm:t>" if text else ""
    return f'<dgm:pt modelId="{model_id}"{type_attr}>{body}</dgm:pt>'


def _cxn(src: str, dest: str, order: int, cxn_type: str | None = None) -> str:
    type_attr = f' type="{cxn_type}"' if cxn_type else ""
    return f'<dgm:cxn modelId="c{src}{dest}"{type_attr} srcId="{src}" destId="{dest}" srcOrd="{order}" destOrd="0"/>'


def _model(points: str, connections: str) -> bytes:
    return (f"<dgm:dataModel {NS}><dgm:ptLst>{points}</dgm:ptLst>"
            f"<dgm:cxnLst>{connections}</dgm:cxnLst></dgm:dataModel>").encode()


def test_hierarchy_ordered_by_src_ord_and_skips_helper_points() -> None:
    points = (
        _pt("doc", pt_type="doc") + _pt("B", "Thực hiện") + _pt("A", "Kế hoạch")
        + _pt("A2", "Duyệt ngân sách") + _pt("A1", "Lập dự toán")
        + _pt("t1", "", "parTrans") + _pt("p1", "rác trình bày", "pres")
    )
    connections = (
        _cxn("doc", "B", 1) + _cxn("doc", "A", 0) + _cxn("A", "A2", 1) + _cxn("A", "A1", 0)
        + _cxn("A", "p1", 0, "presOf")
    )
    assert parse_smartart(_model(points, connections)) == [
        (0, "Kế hoạch"), (1, "Lập dự toán"), (1, "Duyệt ngân sách"), (0, "Thực hiện"),
    ]


def test_multi_paragraph_node_joined() -> None:
    point = ('<dgm:pt modelId="A"><dgm:t><a:p><a:r><a:t>Dòng 1</a:t></a:r></a:p>'
             "<a:p><a:r><a:t>Dòng 2</a:t></a:r></a:p></dgm:t></dgm:pt>")
    assert parse_smartart(_model(_pt("doc", pt_type="doc") + point, _cxn("doc", "A", 0))) == [(0, "Dòng 1 / Dòng 2")]


def test_flat_fallback_without_doc_point() -> None:
    assert parse_smartart(_model(_pt("A", "x") + _pt("B", "y"), "")) == [(0, "x"), (0, "y")]
