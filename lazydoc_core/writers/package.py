"""Duyệt và sửa các part XML trong gói Office đã mở bằng python-docx / python-pptx."""

from __future__ import annotations

import re
from collections.abc import Callable

from lxml import etree

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


def edit_xml_parts(package, pattern: re.Pattern[str], edit: Callable[[etree._Element], None]) -> None:
    """Gọi ``edit(root)`` cho mọi part có tên khớp ``pattern``.

    Part có lớp XML trong thư viện (``_element``) được sửa trực tiếp; part chỉ có bytes (vd footnotes,
    SmartArt) được parse, sửa, rồi ghi lại vào ``_blob`` để thư viện lưu khi save.
    """
    for part in package.iter_parts():
        if not pattern.match(str(part.partname)):
            continue
        element = getattr(part, "_element", None)
        if element is not None:
            edit(element)
            continue
        root = etree.fromstring(part.blob, _PARSER)
        edit(root)
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def count_tags(zip_path, part_pattern: re.Pattern[str], labels: dict[str, str]) -> dict[str, int]:
    """Đếm phần tử theo tag trong các part khớp ``part_pattern`` (dùng cho kiểm tra bất biến)."""
    import zipfile
    from collections import Counter

    counts: Counter[str] = Counter()
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if part_pattern.match("/" + name):
                root = etree.fromstring(zf.read(name), _PARSER)
                for label, tag in labels.items():
                    counts[label] += sum(1 for _ in root.iter(tag))
    return {label: counts[label] for label in labels}
