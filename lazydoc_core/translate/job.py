"""Điều phối một lần dịch: prepare → Claude dịch từng batch → status → apply (design mục 8.2, 8.5).

Thư mục làm việc ``<out>/.lazydoc-work/<tên file>-<ngôn ngữ>-<hash8>/``:
- ``manifest.json`` (script sở hữu): file gốc + SHA-256, ngôn ngữ đích, brief, các unit, các batch.
- ``batch_001.src.json`` (**chỉ đọc** với Claude): ``{batch, of, target_lang, brief, glossary, units}``.
- ``batch_001.tgt.json`` (Claude tạo): ``{"u00001": "bản dịch", ...}``.

Checkpoint theo batch: dừng giữa chừng vẫn giữ các batch đã dịch; chạy lại prepare trên cùng file, cùng
ngôn ngữ, nội dung không đổi → dùng lại thư mục làm việc cũ.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
from pathlib import Path

from lazydoc_core.fileio import atomic_output, atomic_write_text, sanitize_filename, unique_path
from lazydoc_core.glossary import contains_term
from lazydoc_core.markdown.stats import estimate_tokens
from lazydoc_core.translate import tags
from lazydoc_core.translate.collect import Collector, Lookup
from lazydoc_core.translate.mask import should_translate
from lazydoc_core.vision_store import file_sha256
from lazydoc_core.writers import get_writer

WORK_DIR_NAME = ".lazydoc-work"
MANIFEST_NAME = "manifest.json"
DEFAULT_BATCH_CHARS = 8000
DEFAULT_OUTPUT_DIR_NAME = "lazydoc-output"
_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
_MAX_ERRORS_PER_BATCH = 20
# Token cố định mỗi batch ngoài nội dung (đọc hướng dẫn dịch, JSON, lời gọi tool) — ước lượng thô
_BATCH_OVERHEAD_TOKENS = 1_500

STATE_DONE = "done"
STATE_MISSING = "missing"
STATE_INVALID = "invalid"
STATE_INCOMPLETE = "incomplete"


class TranslateError(RuntimeError):
    """Lỗi có thông báo thân thiện cho người dùng (tham số sai, file gốc đổi, chưa dịch xong...)."""


# --- Đường dẫn ---


def output_path_for(source: Path, out_dir: Path, target_lang: str, suffix: str) -> Path:
    """File dịch: giữ tên gốc + hậu tố ngôn ngữ, vd ``Báo cáo.en.docx``."""
    return out_dir / f"{sanitize_filename(source.stem)}.{target_lang}{suffix}"


def work_dir_for(source: Path, out_dir: Path, target_lang: str, source_hash: str) -> Path:
    """Thư mục làm việc của một cặp (file, ngôn ngữ, phiên bản nội dung)."""
    return out_dir / WORK_DIR_NAME / f"{sanitize_filename(source.name)}-{target_lang}-{source_hash[:8]}"


def _batch_paths(work_dir: Path, number: int) -> tuple[Path, Path]:
    return work_dir / f"batch_{number:03d}.src.json", work_dir / f"batch_{number:03d}.tgt.json"


# --- Prepare ---


def build_batches(units: list[dict[str, object]], batch_chars: int) -> list[list[dict[str, object]]]:
    """Chia unit cần dịch thành batch theo giới hạn ký tự, giữ thứ tự; unit quá lớn thành batch riêng."""
    batches: list[list[dict[str, object]]] = []
    current: list[dict[str, object]] = []
    size = 0
    for unit in units:
        length = len(str(unit["src"]))
        if current and size + length > batch_chars:
            batches.append(current)
            current, size = [], 0
        current.append(unit)
        size += length
    if current:
        batches.append(current)
    return batches


def _batch_glossary(units: list[dict[str, object]], glossary: dict[str, str]) -> dict[str, str]:
    """Thuật ngữ glossary xuất hiện trong batch (so khớp không phân biệt hoa thường, bỏ tag)."""
    text = "\n".join(tags.strip_tags(str(u["src"])) for u in units)
    return {src: tgt for src, tgt in glossary.items() if contains_term(text, src)}


def prepare(
    source: Path,
    target_lang: str,
    out_dir: Path | None = None,
    brief: str = "",
    glossary: dict[str, str] | None = None,
    batch_chars: int = DEFAULT_BATCH_CHARS,
    fresh: bool = False,
) -> dict[str, object]:
    """Thu thập chuỗi cần dịch, chia batch, ghi thư mục làm việc.

    Args:
        source: File cần dịch.
        target_lang: Mã ngôn ngữ đích (vd ``en``, ``vi``, ``ja``).
        out_dir: Thư mục output; None → ``lazydoc-output/`` cạnh file gốc.
        brief: Bối cảnh cho người dịch (domain, văn phong, yêu cầu thêm).
        glossary: Thuật ngữ nguồn → đích cho cặp ngôn ngữ này.
        batch_chars: Giới hạn ký tự mỗi batch.
        fresh: Bỏ thư mục làm việc cũ (nếu có), làm lại từ đầu.

    Returns:
        Kết quả dạng dict (in JSON ở CLI).

    Raises:
        TranslateError: Tham số sai hoặc không đọc được file.
    """
    source = source.expanduser().resolve()
    if not source.is_file():
        raise TranslateError("Không tìm thấy file.")
    if not _LANG_RE.match(target_lang):
        raise TranslateError(f"Mã ngôn ngữ '{target_lang}' không hợp lệ (vd: vi, en, ja).")
    writer = get_writer(source)
    target_dir = out_dir.expanduser().resolve() if out_dir else source.parent / DEFAULT_OUTPUT_DIR_NAME
    source_hash = file_sha256(source)
    work_dir = work_dir_for(source, target_dir, target_lang, source_hash)

    if work_dir.is_dir() and (work_dir / MANIFEST_NAME).exists() and not fresh:
        result = status(work_dir)
        result["resumed"] = True
        return result
    if work_dir.is_dir():
        for file in work_dir.glob("*.json"):
            file.unlink()
    # Không ghi đè file dịch đã có (vd bản người dùng đã sửa tay) → "Báo cáo.en (1).docx"
    output = unique_path(output_path_for(source, target_dir, target_lang, writer.output_suffix(source)))

    collector = Collector()
    with tempfile.TemporaryDirectory(prefix="lazydoc-collect-") as tmp:
        writer.write_translated(source, Path(tmp) / f"collect{writer.output_suffix(source)}", collector)

    units = [
        {"id": f"u{i:05d}", "src": text, "translate": should_translate(text)}
        for i, text in enumerate(collector.texts, start=1)
    ]
    to_translate = [u for u in units if u["translate"]]
    batches = build_batches(to_translate, batch_chars)
    work_dir.mkdir(parents=True, exist_ok=True)
    batch_info = []
    for number, batch in enumerate(batches, start=1):
        src_path, tgt_path = _batch_paths(work_dir, number)
        payload = {
            "batch": number,
            "of": len(batches),
            "target_lang": target_lang,
            "brief": brief,
            "glossary": _batch_glossary(batch, glossary or {}),
            "units": [{"id": u["id"], "src": u["src"]} for u in batch],
        }
        atomic_write_text(src_path, json.dumps(payload, ensure_ascii=False, indent=1))
        batch_info.append({"name": src_path.name.removesuffix(".src.json"), "ids": [u["id"] for u in batch]})

    manifest = {
        "source": str(source),
        "source_sha256": source_hash,
        "target_lang": target_lang,
        "brief": brief,
        "output": str(output),
        "batch_chars": batch_chars,
        "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "units": units,
        "batches": batch_info,
    }
    atomic_write_text(work_dir / MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=1))
    result = status(work_dir)
    result.update({"resumed": False, "units": len(units), "to_translate": len(to_translate),
                   "skipped": len(units) - len(to_translate),
                   "glossary_terms": len({t for b in batches for t in _batch_glossary(b, glossary or {})}),
                   "warnings": writer.warnings})
    return result


# --- Status ---


def _load_manifest(work_dir: Path) -> dict:
    try:
        return json.loads((work_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TranslateError(f"Không đọc được thư mục làm việc {work_dir}: chạy lại bước prepare.") from e


def _check_batch(src_path: Path, tgt_path: Path) -> tuple[str, list[str], list[str], dict[str, str]]:
    """(trạng thái, lỗi, cảnh báo glossary, các bản dịch hợp lệ) của một batch."""
    source = json.loads(src_path.read_text(encoding="utf-8"))
    units = {u["id"]: u["src"] for u in source["units"]}
    if not tgt_path.exists():
        return STATE_MISSING, [], [], {}
    try:
        target = json.loads(tgt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return STATE_INVALID, [f"File dịch không phải JSON hợp lệ: {e}"], [], {}
    if not isinstance(target, dict):
        return STATE_INVALID, ["File dịch phải là object JSON dạng {\"id\": \"bản dịch\"}"], [], {}

    errors: list[str] = []
    warnings: list[str] = []
    valid: dict[str, str] = {}
    for unit_id in target:
        if unit_id not in units:
            errors.append(f"{unit_id}: id không có trong batch")
    for unit_id, src in units.items():
        translated = target.get(unit_id)
        if not isinstance(translated, str) or not translated.strip():
            errors.append(f"{unit_id}: thiếu bản dịch")
            continue
        tag_errors = tags.validate(src, translated)
        if tag_errors:
            errors.extend(f"{unit_id}: {e}" for e in tag_errors)
            continue
        valid[unit_id] = translated
        for term_src, term_tgt in source.get("glossary", {}).items():
            if contains_term(tags.strip_tags(src), term_src) and not contains_term(tags.strip_tags(translated), term_tgt):
                warnings.append(f"{unit_id}: chưa dùng thuật ngữ '{term_src}' → '{term_tgt}'")
    state = STATE_DONE if not errors else STATE_INCOMPLETE
    return state, errors, warnings, valid


def status(work_dir: Path) -> dict[str, object]:
    """Tình trạng các batch: xong / thiếu / lỗi, kèm danh sách batch cần làm (tiếp).

    Raises:
        TranslateError: Thư mục làm việc không hợp lệ.
    """
    manifest = _load_manifest(work_dir)
    sources = {str(u["id"]): str(u["src"]) for u in manifest["units"]}
    batches = []
    pending = []
    pending_texts: list[str] = []
    done = 0
    for number, info in enumerate(manifest["batches"], start=1):
        src_path, tgt_path = _batch_paths(work_dir, number)
        state, errors, warnings, _ = _check_batch(src_path, tgt_path)
        entry: dict[str, object] = {"name": info["name"], "state": state, "units": len(info["ids"])}
        if errors:
            entry["errors"] = errors[:_MAX_ERRORS_PER_BATCH]
        if warnings:
            entry["glossary_warnings"] = warnings[:_MAX_ERRORS_PER_BATCH]
        batches.append(entry)
        if state == STATE_DONE:
            done += 1
        else:
            pending.append({"name": info["name"], "src": str(src_path), "tgt": str(tgt_path), "state": state})
            pending_texts += [sources.get(unit_id, "") for unit_id in info["ids"]]
    pending_chars = sum(len(text) for text in pending_texts)
    return {
        # Usage ước lượng của phần còn phải dịch: đọc nguồn + viết bản dịch (~ gấp đôi) + chi phí mỗi batch
        "pending_chars": pending_chars,
        "est_tokens": (2 * estimate_tokens("\n".join(pending_texts)) + _BATCH_OVERHEAD_TOKENS * len(pending))
        if pending else 0,
        "work_dir": str(work_dir),
        "source": manifest["source"],
        "target_lang": manifest["target_lang"],
        "output": manifest["output"],
        "batches_total": len(batches),
        "batches_done": done,
        "ready": done == len(batches),
        "pending": pending,
        "batches": batches,
    }


# --- Apply ---


def apply(work_dir: Path, allow_partial: bool = False) -> dict[str, object]:
    """Ghép bản dịch vào file gốc → file đích (ghi atomic).

    Args:
        work_dir: Thư mục làm việc từ ``prepare``.
        allow_partial: Cho ghép khi còn batch chưa xong (chuỗi thiếu bản dịch giữ nguyên gốc).

    Raises:
        TranslateError: File gốc đã đổi, còn batch chưa xong, hoặc file đích không hợp lệ.
    """
    manifest = _load_manifest(work_dir)
    source = Path(manifest["source"])
    if not source.is_file() or file_sha256(source) != manifest["source_sha256"]:
        raise TranslateError("File gốc đã thay đổi (hoặc không còn) sau bước prepare — chạy lại prepare.")
    current = status(work_dir)
    if not current["ready"] and not allow_partial:
        raise TranslateError(
            f"Còn {len(current['pending'])} batch chưa dịch xong — dịch tiếp, hoặc dùng --allow-partial."
        )

    by_id: dict[str, str] = {}
    for number in range(1, len(manifest["batches"]) + 1):
        src_path, tgt_path = _batch_paths(work_dir, number)
        by_id.update(_check_batch(src_path, tgt_path)[3])
    translations = {
        str(unit["src"]): by_id[str(unit["id"])]
        for unit in manifest["units"] if unit["translate"] and unit["id"] in by_id
    }
    skipped = {str(u["src"]) for u in manifest["units"] if not u["translate"]}

    writer = get_writer(source)
    output = Path(manifest["output"])
    lookup = Lookup(translations)
    with atomic_output(output) as tmp:
        writer.write_translated(source, tmp, lookup)
        problems = writer.verify(source, tmp)
        if problems:
            raise TranslateError("File đích không hợp lệ, đã hủy ghi: " + "; ".join(problems))
    missing = sorted(lookup.missing - skipped)
    return {
        "output": str(output),
        "translated_units": len(translations),
        "missing_units": len(missing),
        "missing_examples": missing[:10],
        "partial": not current["ready"],
        "warnings": writer.warnings,
    }


# --- Clean ---


def clean(work_dir: Path) -> dict[str, object]:
    """Xóa thư mục làm việc (sau khi apply xong và người dùng đồng ý).

    Raises:
        TranslateError: Đường dẫn không phải thư mục làm việc của lazydoc (chặn xóa nhầm).
    """
    work_dir = work_dir.expanduser().resolve()
    if work_dir.parent.name != WORK_DIR_NAME or not (work_dir / MANIFEST_NAME).is_file():
        raise TranslateError(f"{work_dir} không phải thư mục làm việc của lazydoc — không xóa.")
    for file in work_dir.iterdir():
        if file.is_file() and file.suffix == ".json":
            file.unlink()
    removed = not any(work_dir.iterdir())
    if removed:
        work_dir.rmdir()
        parent = work_dir.parent
        if not any(parent.iterdir()):
            parent.rmdir()
    return {"work_dir": str(work_dir), "removed": removed}
