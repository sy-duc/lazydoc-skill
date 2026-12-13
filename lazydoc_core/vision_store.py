"""Lưu nội dung Claude đọc từ ảnh, cạnh file ``.md`` (thư mục ``<tên>.vision/``).

- ``page_007.md``: chữ Claude chép từ ảnh trang 7 (PDF scan / lỗi font, file ảnh).
- ``image_<tên ảnh>.md``: mô tả nội dung ảnh nhúng, vd ``image_image001.md`` cho ``image001.png``.
- ``vision.json``: danh sách việc (ảnh cần đọc → file cần ghi) và hash file gốc.

Kết quả chỉ dùng lại khi hash file gốc **khớp**; file gốc đổi thì bỏ hết để làm lại, tránh ghép nội
dung của phiên bản cũ vào tài liệu mới.

Mô tả ảnh nhúng gắn với **hash nội dung ảnh** (``sha256`` trong ``vision.json``), không với tên file:
tên ``image00N`` là số thứ tự xuất ảnh, có thể dời khi bản skill mới đổi cách đọc (vd một trang chuyển
sang đọc bằng ảnh) dù file gốc không đổi — ghép theo tên sẽ gắn mô tả vào nhầm ảnh mà không báo.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from lazydoc_core.fileio import atomic_write_text

MANIFEST_NAME = "vision.json"
_CHUNK = 1024 * 1024
_PAGE_PREFIX = "page_"
_IMAGE_PREFIX = "image_"


@dataclass
class VisionTexts:
    """Nội dung đã có trong thư mục vision.

    Attributes:
        pages: Số trang → chữ đã chép.
        images: SHA-256 nội dung ảnh → mô tả.
    """

    pages: dict[int, str] = field(default_factory=dict)
    images: dict[str, str] = field(default_factory=dict)


def vision_dir_for(md_path: Path) -> Path:
    """Thư mục vision của một file output: ``Báo cáo.pdf.md`` → ``Báo cáo.pdf.vision``."""
    return md_path.with_name(md_path.name.removesuffix(".md") + ".vision")


def page_path(vision_dir: Path, page: int) -> Path:
    """File chữ chép của một trang."""
    return vision_dir / f"{_PAGE_PREFIX}{page:03d}.md"


def image_path(vision_dir: Path, image_name: str) -> Path:
    """File mô tả của một ảnh (theo tên file ảnh trong assets)."""
    return vision_dir / f"{_IMAGE_PREFIX}{Path(image_name).stem}.md"


def file_sha256(path: Path) -> str:
    """SHA-256 của file (đọc theo khối, không nạp cả file vào bộ nhớ)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load(vision_dir: Path, source_hash: str) -> VisionTexts:
    """Nội dung đã có; thư mục của phiên bản file gốc khác bị xóa.

    Args:
        vision_dir: Thư mục vision.
        source_hash: SHA-256 hiện tại của file gốc.
    """
    texts = VisionTexts()
    if not vision_dir.is_dir():
        return texts
    try:
        manifest = json.loads((vision_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    if manifest.get("source_sha256") != source_hash:
        shutil.rmtree(vision_dir, ignore_errors=True)
        return texts
    # Manifest cũ không có hash ảnh → không biết mô tả thuộc ảnh nào → bỏ qua (Claude mô tả lại)
    image_hashes = {
        Path(str(e["image"])).stem: str(e["sha256"]) for e in manifest.get("images", []) if e.get("sha256")
    }
    for file in vision_dir.glob("*.md"):
        content = file.read_text(encoding="utf-8").strip()
        if not content:
            continue
        if file.stem.startswith(_PAGE_PREFIX) and file.stem.removeprefix(_PAGE_PREFIX).isdigit():
            texts.pages[int(file.stem.removeprefix(_PAGE_PREFIX))] = content
        elif file.stem.startswith(_IMAGE_PREFIX):
            stem = file.stem.removeprefix(_IMAGE_PREFIX)
            if stem in image_hashes:
                texts.images[image_hashes[stem]] = content
    return texts


def sync_image_descriptions(vision_dir: Path, descriptions: dict[str, str]) -> None:
    """Đặt file mô tả ảnh theo tên ảnh **hiện tại** và dọn file theo tên cũ.

    Args:
        vision_dir: Thư mục vision.
        descriptions: Tên file ảnh hiện tại (vd ``image001.png``) → mô tả đã có.
    """
    wanted = {image_path(vision_dir, name): text for name, text in descriptions.items()}
    for path, text in wanted.items():
        try:
            current = path.read_text(encoding="utf-8").strip()
        except OSError:
            current = None
        if current != text.strip():
            atomic_write_text(path, text)
    for file in vision_dir.glob(f"{_IMAGE_PREFIX}*.md"):
        if file not in wanted:
            file.unlink(missing_ok=True)


def write_manifest(
    vision_dir: Path,
    source: Path,
    source_hash: str,
    pages: list[dict[str, object]],
    images: list[dict[str, object]],
) -> None:
    """Ghi ``vision.json`` (atomic)."""
    vision_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"source": str(source), "source_sha256": source_hash, "pages": pages, "images": images}
    atomic_write_text(vision_dir / MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))


def remove(vision_dir: Path) -> None:
    """Xóa thư mục vision (khi file gốc không còn trang/ảnh nào cần Claude đọc)."""
    if vision_dir.is_dir():
        shutil.rmtree(vision_dir, ignore_errors=True)
