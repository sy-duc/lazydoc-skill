"""Đọc chữ SmartArt theo đúng cấp cha–con từ data model (``diagrams/dataN.xml``).

Data model gồm các điểm ``dgm:pt`` (nút nội dung, hoặc điểm phụ: ``doc`` gốc, ``parTrans``/
``sibTrans`` chuyển tiếp, ``pres`` trình bày) và các kết nối ``dgm:cxn``. Kết nối không khai báo
``type`` là quan hệ cha→con (``parOf``), thứ tự con theo ``srcOrd``.
"""

from __future__ import annotations

from lxml import etree

from lazydoc_core.readers.ooxml import q

_CONTENT_TYPES = {"node", "asst"}
_MAX_DEPTH = 20


def parse_smartart(xml: bytes) -> list[tuple[int, str]]:
    """Các nút chữ của SmartArt theo thứ tự đọc.

    Args:
        xml: Nội dung part data model.

    Returns:
        Danh sách (cấp lồng bắt đầu từ 0, chữ của nút).
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(xml, parser)
    points: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for pt in root.iter(q("dgm", "pt")):
        model_id = pt.get("modelId", "")
        pt_type = pt.get("type", "node")
        text_el = pt.find(q("dgm", "t"))
        texts = []
        if text_el is not None:
            for paragraph in text_el.iter(q("a", "p")):
                line = "".join(t.text or "" for t in paragraph.iter(q("a", "t"))).strip()
                if line:
                    texts.append(line)
        points[model_id] = (pt_type, " / ".join(texts))
        order.append(model_id)

    children: dict[str, list[tuple[int, str]]] = {}
    for cxn in root.iter(q("dgm", "cxn")):
        if cxn.get("type", "parOf") != "parOf":
            continue
        src_order = cxn.get("srcOrd", "0")
        children.setdefault(cxn.get("srcId", ""), []).append(
            (int(src_order) if src_order.isdigit() else 0, cxn.get("destId", ""))
        )

    roots = [pid for pid in order if points[pid][0] == "doc"]
    if not roots:
        # Không có cây → liệt kê phẳng theo thứ tự xuất hiện
        return [(0, text) for pid in order if points[pid][0] in _CONTENT_TYPES and (text := points[pid][1])]

    result: list[tuple[int, str]] = []
    visited: set[str] = set()

    def walk(node_id: str, depth: int) -> None:
        if node_id in visited or depth > _MAX_DEPTH:
            return
        visited.add(node_id)
        for _, child_id in sorted(children.get(node_id, [])):
            child_type, text = points.get(child_id, ("", ""))
            if child_type not in _CONTENT_TYPES:
                continue
            if text:
                result.append((depth, text))
            walk(child_id, depth + 1 if text else depth)

    for root_id in roots:
        walk(root_id, 0)
    return result
