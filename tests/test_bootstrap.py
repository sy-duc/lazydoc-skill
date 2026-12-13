"""Test cho lazydoc_core.bootstrap — không cài gì thật (trừ test đánh dấu slow)."""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

import pytest

from lazydoc_core import bootstrap
from lazydoc_core.bootstrap import (
    EXIT_NEEDS_SETUP,
    STATUS_BROKEN,
    STATUS_MISSING,
    STATUS_OUTDATED,
    STATUS_READY,
    build_setup_commands,
    check_env,
    lock_hash,
    resolve_data_dir,
    venv_python,
    write_stamp,
)

SKILL_ROOT = Path(__file__).resolve().parents[1]


def _fake_venv(tmp_path: Path) -> Path:
    """Tạo venv giả: chỉ có file interpreter rỗng."""
    venv_dir = tmp_path / "venv"
    python = venv_python(venv_dir)
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    return venv_dir


class TestResolveDataDir:
    def test_uses_cli_value(self, tmp_path: Path) -> None:
        assert resolve_data_dir(str(tmp_path)) == tmp_path.resolve()

    def test_uses_env_var_and_ignores_placeholder(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("LAZYDOC_DATA_DIR", str(tmp_path))
        assert resolve_data_dir("${LAZYDOC_DATA}") == tmp_path.resolve()

    def test_falls_back_to_home_lazydoc(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.delenv("LAZYDOC_DATA_DIR", raising=False)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        assert resolve_data_dir("") == (tmp_path / ".lazydoc").resolve()

    def test_never_inside_skill_dir(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Cập nhật skill = thay cả thư mục → venv không được nằm trong thư mục skill."""
        monkeypatch.delenv("LAZYDOC_DATA_DIR", raising=False)
        assert SKILL_ROOT not in resolve_data_dir("").parents


def test_venv_python_path_matches_os(tmp_path: Path) -> None:
    expected = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    assert venv_python(tmp_path).parts[-2:] == expected


def test_lock_hash_ignores_line_endings(tmp_path: Path) -> None:
    lf = tmp_path / "lf.lock"
    crlf = tmp_path / "crlf.lock"
    lf.write_bytes(b"a==1\nb==2\n")
    crlf.write_bytes(b"a==1\r\nb==2\r\n")
    assert lock_hash(lf) == lock_hash(crlf)


class TestCheckEnv:
    def test_missing(self, tmp_path: Path) -> None:
        assert check_env(tmp_path).status == STATUS_MISSING

    def test_broken_without_interpreter(self, tmp_path: Path) -> None:
        (tmp_path / "venv").mkdir()
        assert check_env(tmp_path).status == STATUS_BROKEN

    def test_broken_without_stamp(self, tmp_path: Path) -> None:
        _fake_venv(tmp_path)
        assert check_env(tmp_path).status == STATUS_BROKEN

    def test_ready_after_stamp(self, tmp_path: Path) -> None:
        write_stamp(_fake_venv(tmp_path), installer="pip")
        assert check_env(tmp_path).status == STATUS_READY

    def test_outdated_when_lock_changes(self, tmp_path: Path) -> None:
        venv_dir = _fake_venv(tmp_path)
        write_stamp(venv_dir, installer="pip")
        stamp_file = venv_dir / bootstrap.STAMP_NAME
        stamp = json.loads(stamp_file.read_text(encoding="utf-8"))
        stamp["lock_sha256"] = "khac"
        stamp_file.write_text(json.dumps(stamp), encoding="utf-8")
        assert check_env(tmp_path).status == STATUS_OUTDATED


class TestBuildSetupCommands:
    def test_pip_creates_then_installs(self, tmp_path: Path) -> None:
        commands = build_setup_commands(tmp_path / "venv", uv_path=None, create_venv=True)
        assert commands[0] == [sys.executable, "-m", "venv", str(tmp_path / "venv")]
        assert commands[1][:4] == [str(venv_python(tmp_path / "venv")), "-m", "pip", "install"]
        assert commands[1][-2:] == ["-r", str(bootstrap.LOCK_FILE)]

    def test_pip_existing_venv_only_installs(self, tmp_path: Path) -> None:
        commands = build_setup_commands(tmp_path / "venv", uv_path=None, create_venv=False)
        assert len(commands) == 1

    def test_uv(self, tmp_path: Path) -> None:
        commands = build_setup_commands(tmp_path / "venv", uv_path="uv", create_venv=True)
        assert commands[0][:2] == ["uv", "venv"]
        assert commands[1][:3] == ["uv", "pip", "install"]


def test_forward_requires_setup(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = bootstrap.main(["--data", str(tmp_path), "convert", "a.docx"])
    assert code == EXIT_NEEDS_SETUP
    assert json.loads(capsys.readouterr().out)["needs_setup"] is True


def test_doctor_reports_missing_venv(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = bootstrap.main(["--data", str(tmp_path), "doctor"])
    report = json.loads(capsys.readouterr().out)
    assert code == EXIT_NEEDS_SETUP
    assert report["venv"]["status"] == STATUS_MISSING
    assert report["python"]["ok"] is True


def test_bootstrap_uses_only_stdlib() -> None:
    """bootstrap chạy bằng Python hệ thống trước khi có venv → không được import thư viện ngoài."""
    for module_file in ("bootstrap.py", "__init__.py"):
        tree = ast.parse((SKILL_ROOT / "lazydoc_core" / module_file).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or top == "__future__", f"{module_file}: {name}"


def test_launcher_runs_doctor(tmp_path: Path) -> None:
    """Launcher tự tìm được lazydoc_core từ gốc skill, chạy bằng Python hệ thống (không có venv)."""
    import subprocess

    result = subprocess.run(
        [sys.executable, str(SKILL_ROOT / "scripts" / "lazydoc.py"), "--data", str(tmp_path), "doctor"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
    )
    report = json.loads(result.stdout)
    assert report["exit_code"] == EXIT_NEEDS_SETUP
    assert report["skill_root"] == str(SKILL_ROOT)


@pytest.mark.slow
def test_setup_real_install(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Cài thật vào thư mục tạm (chậm, cần mạng). Chạy: pytest -m slow."""
    assert bootstrap.main(["--data", str(tmp_path), "setup"]) == 0
    capsys.readouterr()
    assert bootstrap.main(["--data", str(tmp_path), "doctor"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["packages"]["ok"] is True


def test_guide_prints_shared_guides(capsys: pytest.CaptureFixture[str]) -> None:
    assert bootstrap.main(["guide", "convert"]) == 0
    assert "LAZYDOC convert" in capsys.readouterr().out
    assert bootstrap.main(["guide", "vision"]) == 0
    assert "Mô tả ảnh nhúng" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["summarize", "to-markdown"])
def test_workflow_guide_includes_convert_steps(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Luồng dùng chung bước convert nhận luôn nội dung ``convert`` trong một lần gọi guide — đo ở
    bench/summarize (2026-12-11): mỗi lần gọi guide thêm một lượt + ~4.500 ký tự vào ngữ cảnh."""
    assert bootstrap.main(["guide", name]) == 0
    out = capsys.readouterr().out
    assert "### A. Chọn file" in out and "### C. Đọc ảnh" in out
    assert "<!-- include" not in out
    assert "LAZYDOC guide convert" not in out


def test_every_guide_include_resolves(capsys: pytest.CaptureFixture[str]) -> None:
    for path in (SKILL_ROOT / "guides").glob("*.md"):
        assert bootstrap.main(["guide", path.stem]) == 0, path.stem
        assert "<!-- include" not in capsys.readouterr().out, path.stem


def test_guide_unknown_lists_available(capsys: pytest.CaptureFixture[str]) -> None:
    assert bootstrap.main(["guide", "khong-co"]) == bootstrap.EXIT_USAGE
    assert "convert" in capsys.readouterr().out


def test_skills_reference_only_existing_guides() -> None:
    """Mọi `LAZYDOC guide <tên>` được nhắc trong SKILL.md/guide phải có file tương ứng."""
    import re

    texts = [(SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")]
    texts += [p.read_text(encoding="utf-8") for p in (SKILL_ROOT / "guides").glob("*.md")]
    names = {m for text in texts for m in re.findall(r"LAZYDOC guide ([\w-]+)", text)}
    assert names
    for name in names - {bootstrap.README_GUIDE}:
        assert (SKILL_ROOT / "guides" / f"{name}.md").exists(), name


def test_every_workflow_guide_routed_from_skill() -> None:
    """Guide luồng việc nào cũng phải có đường vào từ bảng định tuyến trong SKILL.md."""
    skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    for name in ("to-markdown", "summarize", "translate", "glossary", bootstrap.README_GUIDE):
        assert f"LAZYDOC guide {name}" in skill, name


def test_guide_readme_prints_skill_readme(capsys: pytest.CaptureFixture[str]) -> None:
    assert bootstrap.main(["guide", "readme"]) == 0
    assert "# LazyDoc" in capsys.readouterr().out
