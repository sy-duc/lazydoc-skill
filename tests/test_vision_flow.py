"""Test luồng Claude đọc ảnh: convert → Claude ghi chữ chép / mô tả ảnh → convert lại để ghép."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

pytest.importorskip("pymupdf")

from PIL import Image as PILImage  # noqa: E402

from lazydoc_core.convert import convert_file  # noqa: E402
from lazydoc_core.markdown import render_markdown  # noqa: E402
from lazydoc_core.readers import get_reader  # noqa: E402
from lazydoc_core.readers.base import OCR_IMAGE_LONG_EDGE, AssetStore, ReadOptions  # noqa: E402
from tests.readers.pdf_factory import build_scan_pdf  # noqa: E402


def _write_transcripts(result: dict, texts: dict[int, str]) -> None:
    """Giả lập Claude: ghi chữ chép vào đúng file mà convert yêu cầu."""
    for entry in result["vision"]["pending_pages"]:
        if entry["page"] in texts:
            Path(entry["write_to"]).write_text(texts[entry["page"]], encoding="utf-8")


def test_pending_pages_then_assemble(tmp_path: Path) -> None:
    source = build_scan_pdf(tmp_path / "scan.pdf")
    first = convert_file(source)
    assert first["ok"], first
    vision = first["vision"]
    assert [e["page"] for e in vision["pending_pages"]] == [2, 3]
    assert vision["done_pages"] == []
    assert Path(vision["dir"]).name == "scan.pdf.vision"
    for entry in vision["pending_pages"]:
        assert Path(entry["image"]).is_file()
        assert Path(entry["write_to"]).parent == Path(vision["dir"])
    manifest = json.loads((Path(vision["dir"]) / "vision.json").read_text(encoding="utf-8"))
    assert len(manifest["source_sha256"]) == 64

    _write_transcripts(first, {2: "## Biên bản họp\n\n| A | B |\n| --- | --- |\n| 1 | 2 |"})
    second = convert_file(source)
    assert [e["page"] for e in second["vision"]["pending_pages"]] == [3]
    assert second["vision"]["done_pages"] == [2]
    text = Path(str(second["output"])).read_text(encoding="utf-8")
    page2 = text.split("<!-- trang 2:", 1)[1].split("<!-- trang 3", 1)[0]
    assert "## Biên bản họp" in page2 and "| 1 | 2 |" in page2
    assert "![Trang 2 — ảnh gốc](scan.pdf.assets/" in page2
    assert page2.index("Biên bản họp") < page2.index("![Trang 2 — ảnh gốc]")


def test_changed_source_discards_old_transcripts(tmp_path: Path) -> None:
    source = build_scan_pdf(tmp_path / "scan.pdf")
    first = convert_file(source)
    _write_transcripts(first, {2: "chữ cũ", 3: "chữ cũ"})
    source.write_bytes(source.read_bytes() + b"\n% sua file\n")  # nội dung đổi → hash đổi
    second = convert_file(source)
    assert [e["page"] for e in second["vision"]["pending_pages"]] == [2, 3]
    assert "chữ cũ" not in Path(str(second["output"])).read_text(encoding="utf-8")


def test_nothing_to_read_removes_stale_dir(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    stale = tmp_path / "lazydoc-output" / "data.csv.vision"
    stale.mkdir(parents=True)
    result = convert_file(source)
    assert "vision" not in result
    assert not stale.exists()


# --- Mô tả ảnh nhúng ---


def _docx_with_images(path: Path) -> Path:
    """Word có 1 ảnh lớn (cần mô tả) và 1 ảnh icon nhỏ (bỏ qua)."""
    import docx
    from docx.shared import Inches

    big = io.BytesIO()
    PILImage.new("RGB", (600, 400), "navy").save(big, "PNG")
    icon = io.BytesIO()
    PILImage.new("RGB", (32, 32), "red").save(icon, "PNG")
    document = docx.Document()
    document.add_paragraph("Sơ đồ tổ chức:")
    document.add_picture(io.BytesIO(big.getvalue()), width=Inches(3))
    document.add_picture(io.BytesIO(icon.getvalue()), width=Inches(0.3))
    document.save(path)
    return path


def test_embedded_images_described_once_and_small_skipped(tmp_path: Path) -> None:
    source = _docx_with_images(tmp_path / "to-chuc.docx")
    first = convert_file(source)
    pending = first["vision"]["pending_images"]
    assert len(pending) == 1  # icon 32px bị bỏ qua
    assert first["vision"]["pending_pages"] == []
    assert Path(pending[0]["image"]).is_file()
    assert Path(pending[0]["write_to"]).name == "image_image001.md"

    Path(pending[0]["write_to"]).write_text("Sơ đồ tổ chức 3 cấp: Giám đốc → 2 phòng ban.", encoding="utf-8")
    second = convert_file(source)
    assert second["vision"]["pending_images"] == []
    assert second["vision"]["done_images"] == 1
    text = Path(str(second["output"])).read_text(encoding="utf-8")
    assert "> **Mô tả ảnh:**\n>\n> Sơ đồ tổ chức 3 cấp: Giám đốc → 2 phòng ban." in text


def test_scan_page_images_not_described_again(tmp_path: Path) -> None:
    result = convert_file(build_scan_pdf(tmp_path / "scan.pdf"))
    assert result["vision"]["pending_images"] == []


def test_pdf_figures_are_described(tmp_path: Path) -> None:
    sample = Path(__file__).resolve().parent / "fixtures" / "pdf" / "sample-generated.pdf"
    if not sample.exists():
        pytest.skip("Chưa có file PDF mẫu")
    result = convert_file(sample, tmp_path / "out")
    names = sorted(Path(e["image"]).name for e in result["vision"]["pending_images"])
    assert names == ["image003.png", "page001-figure001.png", "page001-figure002.png"]


# --- File ảnh ---


def _png(path: Path, size: tuple[int, int], mode: str = "RGB", fmt: str = "PNG") -> Path:
    PILImage.new(mode, size, "white").save(path, fmt)
    return path


def test_image_file_small_png_kept_as_is(tmp_path: Path) -> None:
    source = _png(tmp_path / "hoa-don.png", (800, 600))
    result = get_reader(source).read(source, AssetStore(tmp_path / "a", "x.assets"))
    assert result.document.metadata["pages"] == 1
    assert (tmp_path / "a" / "page001.png").read_bytes() == source.read_bytes()
    assert result.document.metadata["ocr_pages"][0]["status"] == "pending"
    assert "chưa chép chữ từ ảnh (file ảnh)" in render_markdown(result.document).text


def test_image_file_large_or_unreadable_format_converted(tmp_path: Path) -> None:
    big = _png(tmp_path / "scan.jpg", (4000, 3000), fmt="JPEG")
    get_reader(big).read(big, AssetStore(tmp_path / "a", "x.assets"))
    with PILImage.open(tmp_path / "a" / "page001.png") as out:
        assert max(out.size) == OCR_IMAGE_LONG_EDGE

    bmp = _png(tmp_path / "anh.bmp", (300, 200), fmt="BMP")
    get_reader(bmp).read(bmp, AssetStore(tmp_path / "b", "x.assets"))
    assert (tmp_path / "b" / "page001.png").exists()


def test_multipage_tiff_one_page_per_frame(tmp_path: Path) -> None:
    source = tmp_path / "fax.tif"
    frames = [PILImage.new("L", (500, 700), shade) for shade in (255, 200, 150)]
    frames[0].save(source, "TIFF", save_all=True, append_images=frames[1:])
    options = ReadOptions(ocr_texts={2: "Trang hai đã chép."})
    result = get_reader(source).read(source, AssetStore(tmp_path / "a", "x.assets"), options)
    statuses = [(p["page"], p["status"]) for p in result.document.metadata["ocr_pages"]]
    assert statuses == [(1, "pending"), (2, "done"), (3, "pending")]
    assert "Trang hai đã chép." in render_markdown(result.document).text


def test_corrupt_image_reports_error(tmp_path: Path) -> None:
    broken = tmp_path / "hong.png"
    broken.write_bytes(b"not an image")
    result = convert_file(broken)
    assert result["ok"] is False and "Không đọc được file" in str(result["error"])


def test_image_bytes_helper_roundtrip() -> None:
    buffer = io.BytesIO()
    PILImage.new("RGB", (10, 10)).save(buffer, "PNG")
    assert buffer.getvalue().startswith(b"\x89PNG")


# --- Mô tả ảnh gắn theo nội dung ảnh, không theo tên file ---
# Tái hiện: mô tả lưu theo tên ``image00N``; bản skill mới đổi thứ tự đánh số ảnh (vd thêm trang scan)
# trong khi file gốc không đổi → mô tả cũ bị ghép vào ảnh khác mà không báo.


def _manifest(result: dict) -> tuple[Path, dict]:
    path = Path(result["vision"]["dir"]) / "vision.json"
    return path, json.loads(path.read_text(encoding="utf-8"))


def test_description_follows_image_content_when_names_shift(tmp_path: Path) -> None:
    source = _docx_with_images(tmp_path / "to-chuc.docx")
    first = convert_file(source)
    write_to = Path(first["vision"]["pending_images"][0]["write_to"])
    write_to.write_text("Sơ đồ tổ chức 3 cấp.", encoding="utf-8")

    # Giả lập phiên bản cũ đã đánh số ảnh này là image009
    manifest_path, manifest = _manifest(first)
    assert len(manifest["images"][0]["sha256"]) == 64
    manifest["images"][0]["image"] = manifest["images"][0]["image"].replace("image001", "image009")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    write_to.rename(write_to.with_name("image_image009.md"))

    second = convert_file(source)
    assert second["vision"]["pending_images"] == []
    text = Path(str(second["output"])).read_text(encoding="utf-8")
    assert "> Sơ đồ tổ chức 3 cấp." in text
    # File mô tả được chuyển theo tên ảnh hiện tại, file theo tên cũ bị dọn
    assert write_to.read_text(encoding="utf-8") == "Sơ đồ tổ chức 3 cấp."
    assert not write_to.with_name("image_image009.md").exists()


def test_description_of_different_image_not_reused(tmp_path: Path) -> None:
    source = _docx_with_images(tmp_path / "to-chuc.docx")
    first = convert_file(source)
    write_to = Path(first["vision"]["pending_images"][0]["write_to"])
    write_to.write_text("Mô tả của một ảnh khác.", encoding="utf-8")
    manifest_path, manifest = _manifest(first)
    manifest["images"][0]["sha256"] = "0" * 64  # cùng tên image001 nhưng là ảnh khác
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    second = convert_file(source)
    assert len(second["vision"]["pending_images"]) == 1
    assert "Mô tả của một ảnh khác." not in Path(str(second["output"])).read_text(encoding="utf-8")


def test_legacy_manifest_without_hash_not_trusted(tmp_path: Path) -> None:
    source = _docx_with_images(tmp_path / "to-chuc.docx")
    first = convert_file(source)
    Path(first["vision"]["pending_images"][0]["write_to"]).write_text("Mô tả cũ.", encoding="utf-8")
    manifest_path, manifest = _manifest(first)
    for entry in manifest["images"]:
        del entry["sha256"]
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    second = convert_file(source)
    assert len(second["vision"]["pending_images"]) == 1
    assert "Mô tả cũ." not in Path(str(second["output"])).read_text(encoding="utf-8")
