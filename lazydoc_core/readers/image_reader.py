"""Đọc file ảnh (.png, .jpg, .tif...) — mỗi ảnh (hoặc mỗi trang TIFF) là một trang cần Claude đọc.

Định dạng Claude đọc trực tiếp (PNG, JPEG, GIF, WebP) và không quá lớn thì giữ nguyên file gốc; còn
lại (BMP, TIFF, ảnh quá lớn) chuyển thành PNG, thu cạnh dài về ``OCR_IMAGE_LONG_EDGE``.
"""

from __future__ import annotations

import io
from pathlib import Path

from lazydoc_core.model import Document, Section
from lazydoc_core.readers.base import OCR_IMAGE_LONG_EDGE, AssetStore, ReadOptions, ReadResult
from lazydoc_core.readers.ocr import STATUS_DONE, STATUS_PENDING, ocr_page_blocks, ocr_warnings

_CLAUDE_READABLE = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "WEBP": ".webp"}
_REASON = "file ảnh"


class ImageReader:
    """Reader cho file ảnh."""

    extensions = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff")

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc file ảnh thành tài liệu gồm các trang cần Claude đọc.

        Args:
            path: Đường dẫn file ảnh.
            assets: Nơi ghi ảnh (bản gốc hoặc bản đã chuyển PNG).
            options: ``ocr_texts`` — chữ Claude đã chép theo từng trang.
        """
        from PIL import Image as PILImage, ImageSequence  # import trễ: chỉ có trong venv của skill

        options = options or ReadOptions()
        blocks = []
        ocr_pages: list[dict[str, object]] = []
        with PILImage.open(path) as image:
            image_format = image.format or ""
            width, height = image.size
            frames = list(ImageSequence.Iterator(image)) if image_format == "TIFF" else [image]
            for number, frame in enumerate(frames, start=1):
                link = self._store(path, frame, image_format, len(frames), assets)
                text = options.ocr_texts.get(number)
                ocr_pages.append({
                    "page": number,
                    "reason": _REASON,
                    "image": link,
                    "status": STATUS_DONE if text and text.strip() else STATUS_PENDING,
                })
                blocks.extend(ocr_page_blocks(number, _REASON, link, text))

        document = Document(
            title=path.name,
            source_name=path.name,
            source_format=path.suffix.lower().lstrip("."),
            sections=[Section(blocks=blocks)],
            metadata={"pages": len(ocr_pages), "width": width, "height": height, "ocr_pages": ocr_pages},
        )
        return ReadResult(document, ocr_warnings(ocr_pages))

    @staticmethod
    def _store(path: Path, frame, image_format: str, frame_count: int, assets: AssetStore) -> str:
        """Ghi ảnh vào assets: giữ file gốc nếu Claude đọc được và không quá lớn, ngược lại chuyển PNG."""
        if image_format in _CLAUDE_READABLE and frame_count == 1 and max(frame.size) <= OCR_IMAGE_LONG_EDGE:
            return assets.add(path.read_bytes(), _CLAUDE_READABLE[image_format], key=str(path), stem="page")
        converted = frame.convert("RGBA" if frame.mode in ("RGBA", "LA", "P") else "RGB")
        converted.thumbnail((OCR_IMAGE_LONG_EDGE, OCR_IMAGE_LONG_EDGE))
        buffer = io.BytesIO()
        converted.save(buffer, "PNG")
        return assets.add(buffer.getvalue(), ".png", stem="page")
