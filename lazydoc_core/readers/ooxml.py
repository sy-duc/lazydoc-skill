"""Helper đọc gói OOXML (xlsx/pptx/docx là file zip): part, quan hệ (rels), chữ DrawingML."""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass

from lxml import etree

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
}


def q(prefix: str, tag: str) -> str:
    """Tên thẻ đầy đủ ``{namespace}tag``."""
    return f"{{{NS[prefix]}}}{tag}"


@dataclass
class Relationship:
    """Một quan hệ trong file ``_rels``.

    Attributes:
        rel_type: Loại quan hệ (URI), vd ``.../relationships/drawing``.
        target: Đường dẫn part đích trong zip (đã chuẩn hóa), hoặc URL nếu là liên kết ngoài.
        external: Liên kết ra ngoài gói.
    """

    rel_type: str
    target: str
    external: bool = False

    def is_type(self, suffix: str) -> bool:
        """Loại quan hệ kết thúc bằng ``/suffix`` (vd ``drawing``, ``image``, ``chart``)."""
        return self.rel_type.endswith("/" + suffix)


class Package:
    """Truy cập các part của một file OOXML đang mở."""

    def __init__(self, zf: zipfile.ZipFile) -> None:
        self._zf = zf
        self._names = set(zf.namelist())

    def has(self, part: str) -> bool:
        return part in self._names

    def read(self, part: str) -> bytes:
        return self._zf.read(part)

    def xml(self, part: str) -> etree._Element:
        """Parse part XML (an toàn: không resolve entity ngoài)."""
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        return etree.fromstring(self._zf.read(part), parser)

    def rels(self, part: str) -> dict[str, Relationship]:
        """Quan hệ của một part: id → Relationship (rỗng nếu part không có file rels)."""
        directory, name = posixpath.split(part)
        rels_part = posixpath.join(directory, "_rels", f"{name}.rels")
        if rels_part not in self._names:
            return {}
        result: dict[str, Relationship] = {}
        for rel in self.xml(rels_part).findall(q("rel", "Relationship")):
            target = rel.get("Target", "")
            external = rel.get("TargetMode") == "External"
            if not external:
                target = (
                    target.lstrip("/") if target.startswith("/")
                    else posixpath.normpath(posixpath.join(directory, target))
                )
            result[rel.get("Id", "")] = Relationship(rel.get("Type", ""), target, external)
        return result


def paragraph_texts(element: etree._Element) -> list[str]:
    """Các đoạn chữ DrawingML (``a:p``) bên trong phần tử, mỗi đoạn một chuỗi (bỏ đoạn rỗng)."""
    texts = []
    for paragraph in element.iter(q("a", "p")):
        parts = []
        for node in paragraph.iter(q("a", "t"), q("a", "br")):
            parts.append("\n" if node.tag == q("a", "br") else (node.text or ""))
        text = "".join(parts).strip()
        if text:
            texts.append(text)
    return texts
