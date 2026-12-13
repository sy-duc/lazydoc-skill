"""Test cho tools/deploy.py — đích chỉ chứa phần chạy, thay toàn bộ mỗi lần, chặn ghi đè nhầm."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

DEV_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("deploy", DEV_ROOT / "tools" / "deploy.py")
deploy_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy_mod)


def _tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_deploys_runtime_files_only(tmp_path: Path) -> None:
    target = tmp_path / "skills" / "lazydoc"
    deploy_mod.deploy(target)
    tree = _tree(target)

    for required in (
        "SKILL.md",
        "README.md",
        "requirements.lock",
        "scripts/lazydoc.py",
        "guides/convert.md",
        "lazydoc_core/bootstrap.py",
    ):
        assert required in tree, required
    for guide in (DEV_ROOT / "guides").glob("*.md"):
        assert f"guides/{guide.name}" in tree
    for name in tree:
        top = name.split("/")[0]
        assert top not in {"tests", "docs", "tools", ".venv", "CLAUDE.md", "pyproject.toml", ".gitignore",
                           "SKILL_README.md"}, name
        assert "__pycache__" not in name and not name.endswith(".pyc"), name


def test_skill_readme_becomes_readme(tmp_path: Path) -> None:
    """README.md của repo dành cho người phát triển; README của skill là hướng dẫn người dùng."""
    target = tmp_path / "lazydoc"
    deploy_mod.deploy(target)
    deployed = (target / "README.md").read_text(encoding="utf-8")
    assert deployed == (DEV_ROOT / "SKILL_README.md").read_text(encoding="utf-8")
    assert deployed != (DEV_ROOT / "README.md").read_text(encoding="utf-8")


def test_redeploy_replaces_whole_target(tmp_path: Path) -> None:
    target = tmp_path / "lazydoc"
    deploy_mod.deploy(target)
    (target / "stale.txt").write_text("cũ", encoding="utf-8")
    (target / ".venv").mkdir()
    deploy_mod.deploy(target)
    assert not (target / "stale.txt").exists()
    assert not (target / ".venv").exists()
    assert not any(p.name.startswith(".lazydoc-deploy") for p in tmp_path.iterdir())


def test_refuses_target_with_other_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="phải tên"):
        deploy_mod.deploy(tmp_path / "khac")


def test_refuses_existing_non_skill_dir(tmp_path: Path) -> None:
    target = tmp_path / "lazydoc"
    target.mkdir()
    (target / "du-lieu-quan-trong.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="không phải skill"):
        deploy_mod.deploy(target)
    assert (target / "du-lieu-quan-trong.txt").exists()


def test_refuses_target_inside_dev_repo() -> None:
    with pytest.raises(ValueError, match="repo phát triển"):
        deploy_mod.deploy(DEV_ROOT / "lazydoc")
