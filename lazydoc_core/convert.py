"""Điều phối chuyển tài liệu sang markdown: đọc → render → ghi ``.md`` + thư mục ảnh (atomic)."""

from __future__ import annotations

import datetime as dt
import os
import shutil
import uuid
from dataclasses import replace
from pathlib import Path

from lazydoc_core import vision_store
from lazydoc_core.errors import format_file_error
from lazydoc_core.fileio import atomic_write_text, sanitize_filename
from lazydoc_core.logging_utils import format_size, sanitize_error
from lazydoc_core.markdown import render_markdown
from lazydoc_core.markdown import parts as md_parts
from lazydoc_core.markdown.table_stats import document_table_stats
from lazydoc_core.readers import (
    PLANNED_EXTENSIONS,
    AssetStore,
    MissingToolError,
    PasswordRequiredError,
    ReadOptions,
    UnsupportedFormatError,
    get_reader,
    supported_extensions,
)
from lazydoc_core.model import IMAGE_ROLE_PAGE, Block, Document, Image, Notes
from lazydoc_core.readers.ocr import STATUS_DONE, STATUS_PENDING

DEFAULT_OUTPUT_DIR_NAME = "lazydoc-output"
_MAX_OUTLINE_ENTRIES = 60
# Ảnh Claude đọc được; ảnh nhỏ hơn ngưỡng (icon, logo, đường kẻ) không cần mô tả
_DESCRIBABLE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_MIN_DESCRIBE_SIDE = 100


def output_paths(source: Path, out_dir: Path) -> tuple[Path, Path]:
    """Đường dẫn ``.md`` và thư mục ảnh cho một file nguồn.

    Tên giữ cả extension gốc (``Báo cáo.docx.md``) để ``a.docx`` và ``a.xlsx`` không đè nhau.
    """
    name = sanitize_filename(source.name)
    return out_dir / f"{name}.md", out_dir / f"{name}.assets"


def convert_file(
    source: Path,
    out_dir: Path | None = None,
    options: ReadOptions | None = None,
) -> dict[str, object]:
    """Chuyển một file sang markdown.

    Chạy lại trên cùng file sẽ **ghi đè** ``.md`` và thư mục ảnh do chính lệnh này tạo trước đó.

    Args:
        source: File cần chuyển.
        out_dir: Thư mục output; None → ``lazydoc-output/`` cạnh file gốc.
        options: Tùy chọn đọc (vd giới hạn số hàng bảng tính).

    Returns:
        Dict kết quả (``ok``, đường dẫn output, thống kê, outline, cảnh báo, hoặc ``error``).
    """
    source = source.expanduser().resolve()
    result: dict[str, object] = {"source": str(source), "ok": False}
    if not source.is_file():
        result["error"] = "Không tìm thấy file."
        return result

    target_dir = (out_dir.expanduser().resolve() if out_dir else source.parent / DEFAULT_OUTPUT_DIR_NAME)
    md_path, assets_dir = output_paths(source, target_dir)
    staging = target_dir / f".{assets_dir.name}.tmp-{uuid.uuid4().hex[:8]}"
    store = AssetStore(staging, link_prefix=assets_dir.name)
    vision_dir = vision_store.vision_dir_for(md_path)
    try:
        source_hash = vision_store.file_sha256(source)
        vision_texts = vision_store.load(vision_dir, source_hash)
        read_options = replace(options or ReadOptions(), ocr_texts=vision_texts.pages)
        read_result = get_reader(source).read(source, store, read_options)
        document = read_result.document
        document.metadata.setdefault(
            "converted_at", dt.datetime.now().astimezone().isoformat(timespec="seconds")
        )
        describable = _describable_images(document, staging)
        # Mô tả gắn theo nội dung ảnh — tên image00N có thể dời giữa các phiên bản skill
        image_hashes = {
            Path(image.path).name: vision_store.file_sha256(staging / Path(image.path).name) for image in describable
        }
        for image in _iter_images(document):
            sha = image_hashes.get(Path(image.path).name)
            if sha in vision_texts.images:
                image.description = vision_texts.images[sha]
        rendered = render_markdown(document)

        target_dir.mkdir(parents=True, exist_ok=True)
        if assets_dir.exists():
            shutil.rmtree(assets_dir)
        if staging.exists():
            os.replace(staging, assets_dir)
        atomic_write_text(md_path, rendered.text)
        vision_info = _update_vision_store(
            document.metadata.get("ocr_pages") or [], describable, image_hashes, vision_texts, source, source_hash,
            vision_dir,
        )
    except (UnsupportedFormatError, MissingToolError, PasswordRequiredError) as e:
        result["error"] = str(e)
        return result
    except OSError as e:
        # Lỗi file bị khóa/không có quyền → thông báo thân thiện; OSError khác (vd ảnh hỏng —
        # PIL.UnidentifiedImageError là OSError) → báo không đọc được file
        friendly = format_file_error(e)
        result["error"] = friendly if friendly != str(e) else f"Không đọc được file: {sanitize_error(e)}"
        return result
    except Exception as e:  # noqa: BLE001 — file hỏng/định dạng lạ: báo lỗi từng file, không dừng cả lô
        result["error"] = f"Không đọc được file: {sanitize_error(e)}"
        return result
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    result.update(
        {
            "ok": True,
            "output": str(md_path),
            "assets_dir": str(assets_dir) if store.count else None,
            "images": store.count,
            "chars": rendered.char_count,
            "est_tokens": rendered.est_tokens,
            "outline": [
                {"level": e.level, "title": e.title, "line": e.line}
                for e in rendered.outline[:_MAX_OUTLINE_ENTRIES]
            ],
            "outline_truncated": len(rendered.outline) > _MAX_OUTLINE_ENTRIES,
            "warnings": read_result.warnings,
        }
    )
    if vision_info:
        result["vision"] = vision_info
    table_stats = document_table_stats(document)
    if table_stats:
        # Bảng lớn: thống kê sẵn để Claude không phải tự viết script đếm/cộng (bị hỏi quyền)
        result["table_stats"] = table_stats
    if md_parts.needs_parts(rendered.text, rendered.est_tokens):
        # File không vừa một lần Read (quá token hoặc quá số dòng): kế hoạch chia phần theo khoảng dòng
        result["parts"] = [_part_entry(i, p) for i, p in enumerate(
            md_parts.plan_parts(rendered.text, rendered.outline), start=1,
        )]
    return result


def _part_entry(number: int, part: md_parts.Part) -> dict[str, object]:
    entry: dict[str, object] = {
        "part": number, "start_line": part.start_line, "end_line": part.end_line,
        "est_tokens": part.est_tokens, "heading": part.heading,
    }
    if part.table_header:
        entry["table_header"] = part.table_header
    return entry


def _iter_images(document: Document):
    """Mọi khối ảnh trong tài liệu, kể cả ảnh nằm trong khối ghi chú."""
    def walk(blocks: list[Block]):
        for block in blocks:
            if isinstance(block, Image):
                yield block
            elif isinstance(block, Notes):
                yield from walk(block.blocks)

    for section in document.sections:
        yield from walk(section.blocks)


def _describable_images(document: Document, staging: Path) -> list[Image]:
    """Ảnh cần Claude mô tả: bỏ ảnh trang scan (đã chép chữ), ảnh trùng, định dạng Claude không đọc
    được (EMF/WMF...) và ảnh nhỏ (icon, logo)."""
    from PIL import Image as PILImage, UnidentifiedImageError

    seen: set[str] = set()
    result = []
    for image in _iter_images(document):
        name = Path(image.path).name
        if image.role == IMAGE_ROLE_PAGE or name in seen or Path(name).suffix.lower() not in _DESCRIBABLE_EXTS:
            continue
        seen.add(name)
        try:
            with PILImage.open(staging / name) as opened:
                if max(opened.size) < _MIN_DESCRIBE_SIDE:
                    continue
        except (OSError, UnidentifiedImageError):
            continue
        result.append(image)
    return result


def _update_vision_store(
    pages: list[dict[str, object]],
    images: list[Image],
    image_hashes: dict[str, str],
    texts: vision_store.VisionTexts,
    source: Path,
    source_hash: str,
    vision_dir: Path,
) -> dict[str, object] | None:
    """Ghi danh sách việc cho Claude (trang cần chép chữ, ảnh cần mô tả); trả về phần ``vision``
    của kết quả convert.

    Mỗi việc chưa làm có ``image`` (ảnh cần xem) và ``write_to`` (file cần ghi) — đường dẫn tuyệt đối.
    Claude ghi xong rồi chạy lại ``convert`` để ghép vào ``.md``. Mô tả đã có được đặt lại theo tên ảnh
    hiện tại (tên có thể dời giữa các phiên bản skill).
    """
    if not pages and not images:
        vision_store.remove(vision_dir)
        return None
    base = vision_dir.parent
    page_entries = [
        {
            "page": page["page"],
            "reason": page["reason"],
            "status": page["status"],
            "image": str(base / str(page["image"])),
            "write_to": str(vision_store.page_path(vision_dir, int(page["page"]))),
        }
        for page in pages
    ]
    image_entries = [
        {
            "image": str(base / image.path),
            "sha256": image_hashes[Path(image.path).name],
            "status": STATUS_DONE if image_hashes[Path(image.path).name] in texts.images else STATUS_PENDING,
            "write_to": str(vision_store.image_path(vision_dir, Path(image.path).name)),
        }
        for image in images
    ]
    vision_store.write_manifest(vision_dir, source, source_hash, page_entries, image_entries)
    vision_store.sync_image_descriptions(vision_dir, {
        Path(image.path).name: texts.images[image_hashes[Path(image.path).name]]
        for image in images if image_hashes[Path(image.path).name] in texts.images
    })
    return {
        "dir": str(vision_dir),
        "pending_pages": [
            {"page": e["page"], "image": e["image"], "write_to": e["write_to"]}
            for e in page_entries if e["status"] == STATUS_PENDING
        ],
        "pending_images": [
            {"image": e["image"], "write_to": e["write_to"]}
            for e in image_entries if e["status"] == STATUS_PENDING
        ],
        "done_pages": [e["page"] for e in page_entries if e["status"] == STATUS_DONE],
        "done_images": sum(1 for e in image_entries if e["status"] == STATUS_DONE),
    }


def scan_paths(paths: list[Path], recursive: bool = False) -> list[dict[str, object]]:
    """Liệt kê file tài liệu trong các đường dẫn (file hoặc thư mục) để người dùng chọn.

    Bỏ qua file tạm của Office (``~$...``), file ẩn và thư mục output của lazydoc.

    Args:
        paths: File hoặc thư mục.
        recursive: Duyệt cả thư mục con.

    Returns:
        Danh sách file kèm kích thước, định dạng, trạng thái hỗ trợ.
    """
    known = set(supported_extensions()) | set(PLANNED_EXTENSIONS)
    found: list[Path] = []
    for path in paths:
        path = path.expanduser().resolve()
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            pattern = "**/*" if recursive else "*"
            for candidate in sorted(path.glob(pattern)):
                relative_parts = candidate.relative_to(path).parts
                if any(p.startswith((".", "~$")) or p == DEFAULT_OUTPUT_DIR_NAME for p in relative_parts):
                    continue
                if candidate.is_file() and candidate.suffix.lower() in known:
                    found.append(candidate)
    supported = set(supported_extensions())
    return [
        {
            "path": str(f),
            "name": f.name,
            "size": format_size(f.stat().st_size),
            "format": f.suffix.lower().lstrip("."),
            "supported": f.suffix.lower() in supported,
        }
        for f in found
    ]
