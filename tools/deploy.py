"""Deploy skill lazydoc từ repo phát triển sang thư mục skill của Claude Code.

Chỉ copy phần chạy (SKILL.md, SKILL_README.md → README.md, launcher, guides, lõi Python, lock) — bỏ test, tài liệu thiết kế,
venv, cache. Thư mục đích (mặc định ``~/.claude/skills/lazydoc``) bị **thay toàn bộ** mỗi lần deploy, nên
nó luôn đúng bằng bản phát hành: zip thẳng thư mục đó để gửi người khác.

Chạy: ``python tools/deploy.py [--target <thư mục>]``.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

DEV_ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME = "lazydoc"
DEFAULT_TARGET = Path.home() / ".claude" / "skills" / SKILL_NAME
INCLUDE_FILES = ["SKILL.md", "SKILL_README.md", "requirements.lock"]
# Tên file trong bản deploy khác tên trong repo: README.md của repo dành cho người phát triển, hướng dẫn
# người dùng (SKILL_README.md) trở thành README.md của skill
RENAMES = {Path("SKILL_README.md"): Path("README.md")}
INCLUDE_DIRS = ["scripts", "guides", "lazydoc_core"]
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}


def read_version(root: Path = DEV_ROOT) -> str:
    """Đọc ``__version__`` trong ``lazydoc_core/__init__.py`` (không import để khỏi cần deps)."""
    text = (root / "lazydoc_core" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise ValueError("Không tìm thấy __version__ trong lazydoc_core/__init__.py")
    return match.group(1)


def collect_files(root: Path = DEV_ROOT) -> list[Path]:
    """Danh sách file phần chạy (đường dẫn tương đối so với gốc repo), đã sắp xếp."""
    files = [Path(name) for name in INCLUDE_FILES]
    for dir_name in INCLUDE_DIRS:
        for path in (root / dir_name).rglob("*"):
            rel = path.relative_to(root)
            if path.is_file() and not EXCLUDE_PARTS & set(rel.parts) and path.suffix not in EXCLUDE_SUFFIXES:
                files.append(rel)
    missing = [str(f) for f in files if not (root / f).is_file()]
    if missing:
        raise FileNotFoundError(f"Thiếu file: {', '.join(missing)}")
    return sorted(files)


def _check_target(target: Path, root: Path) -> None:
    """Chặn deploy vào chỗ có thể xóa nhầm dữ liệu (đích bị thay toàn bộ)."""
    if target.name != SKILL_NAME:
        raise ValueError(f"Thư mục đích phải tên '{SKILL_NAME}' (trùng tên skill): {target}")
    if target == root or root in target.parents or target in root.parents:
        raise ValueError(f"Thư mục đích không được trùng/lồng với repo phát triển: {target}")
    if target.exists() and not (target / "SKILL.md").is_file():
        raise ValueError(f"Thư mục đích đã tồn tại nhưng không phải skill (thiếu SKILL.md), không ghi đè: {target}")


def deploy(target: Path = DEFAULT_TARGET, root: Path = DEV_ROOT) -> list[Path]:
    """Thay thư mục ``target`` bằng phần chạy của skill.

    Dựng bản mới trong thư mục tạm cạnh đích rồi mới tráo vào, nên lỗi giữa chừng không để lại bản dở.

    Args:
        target: Thư mục skill đích, tên phải là ``lazydoc``.
        root: Gốc repo phát triển.

    Returns:
        Danh sách file đã deploy (tương đối so với ``target``).
    """
    target = target.expanduser().resolve()
    root = root.resolve()
    _check_target(target, root)
    files = collect_files(root)

    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{SKILL_NAME}-deploy-tmp"
    backup = target.parent / f".{SKILL_NAME}-deploy-old"
    for leftover in (staging, backup):
        if leftover.exists():
            shutil.rmtree(leftover)

    deployed = []
    for rel in files:
        dest_rel = RENAMES.get(rel, rel)
        dest = staging / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dest)
        deployed.append(dest_rel)

    if target.exists():
        target.rename(backup)
    staging.rename(target)
    if backup.exists():
        shutil.rmtree(backup)
    return sorted(deployed)


def main(argv: list[str] | None = None) -> int:
    """Điểm vào dòng lệnh."""
    parser = argparse.ArgumentParser(description="Deploy skill lazydoc sang thư mục skill của Claude Code.")
    parser.add_argument("--target", default=str(DEFAULT_TARGET), help=f"Thư mục đích (mặc định {DEFAULT_TARGET}).")
    args = parser.parse_args(argv)
    # Console Windows mặc định có thể là cp1252 — không in được tiếng Việt
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    files = deploy(Path(args.target))
    print(f"Đã deploy lazydoc {read_version()} ({len(files)} file) → {Path(args.target).expanduser()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
