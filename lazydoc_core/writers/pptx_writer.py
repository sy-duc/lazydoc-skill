"""Writer cho PowerPoint (.pptx, .ppt → .pptx) — dịch chữ trên slide, giữ định dạng.

Dịch: shape, nhóm shape, textbox, bảng, speaker notes, SmartArt (data model + bản vẽ cache). Không
dịch: slide layout/master (chữ mẫu "Click to add title"), biểu đồ (spec 4.3 của tool cũ).
Từng đoạn ``a:p`` dịch bằng ``drawingml.translate_paragraph`` (tag inline, sửa lỗi P1 ngắt dòng).
"""

from __future__ import annotations

import re
from pathlib import Path

from lazydoc_core.readers.libreoffice import converted_copy
from lazydoc_core.writers.base import FileWriter, TranslateFn
from lazydoc_core.writers.drawingml import A_NS, translate_tree
from lazydoc_core.writers.package import count_tags, edit_xml_parts

_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_TARGET_PART_RE = re.compile(r"^/ppt/(slides/slide\d+|notesSlides/notesSlide\d+|diagrams/(data|drawing)\d+)\.xml$")
# Phần tử phải giữ nguyên số lượng sau khi dịch
_INVARIANT_TAGS = {
    "ảnh": f"{{{_P_NS}}}pic",
    "khung đồ họa (bảng/biểu đồ/SmartArt)": f"{{{_P_NS}}}graphicFrame",
    "shape": f"{{{_P_NS}}}sp",
    "connector": f"{{{_P_NS}}}cxnSp",
    "field (số slide, ngày)": f"{{{A_NS}}}fld",
    "hyperlink": f"{{{A_NS}}}hlinkClick",
}


class PptxWriter(FileWriter):
    """Writer cho PowerPoint."""

    extensions = (".pptx", ".ppt")

    def output_suffix(self, source: Path) -> str:
        return ".pptx"

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        if source.suffix.lower() == ".ppt":
            with converted_copy(source, "pptx") as pptx_path:
                self._write_pptx(pptx_path, output, translate_fn)
        else:
            self._write_pptx(source, output, translate_fn)

    def _write_pptx(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        from pptx import Presentation  # import trễ: chỉ có trong venv của skill

        presentation = Presentation(str(source))
        edit_xml_parts(
            presentation.part.package,
            _TARGET_PART_RE,
            lambda root: translate_tree(root, translate_fn, self.warnings),
        )
        presentation.save(str(output))

    def verify(self, source: Path, output: Path) -> list[str]:
        """So số lượng ảnh, khung đồ họa, shape, field, link giữa file gốc và file đích."""
        if source.suffix.lower() == ".ppt":
            return []
        before = count_tags(source, _TARGET_PART_RE, _INVARIANT_TAGS)
        after = count_tags(output, _TARGET_PART_RE, _INVARIANT_TAGS)
        return [f"Số {label} thay đổi: {before[label]} → {after[label]}" for label in _INVARIANT_TAGS
                if before[label] != after[label]]
