"""Kiểm tra quy ước của SKILL.md và các guide của skill."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
SKILL_FILE = SKILL_ROOT / "SKILL.md"
GUIDE_FILES = sorted((SKILL_ROOT / "guides").glob("*.md"))
LAUNCHER = '"${CLAUDE_SKILL_DIR}/scripts/lazydoc.py"'
# Claude Code trên Windows có thể chọn tool Bash hoặc PowerShell → phải cho phép cả hai
REQUIRED_RULES = [
    f"{tool}({interpreter} {LAUNCHER} *)"
    for tool in ("Bash", "PowerShell")
    for interpreter in ("python", "py -3")
]


def _frontmatter(path: Path) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert match, f"{path} thiếu frontmatter"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def test_name_and_description() -> None:
    """Tên skill phải là ``lazydoc`` — trùng tên thư mục deploy (``tools/deploy.py``)."""
    fields = _frontmatter(SKILL_FILE)
    assert fields.get("name") == "lazydoc"
    assert len(fields.get("description", "")) > 20


def test_launcher_allowed_for_all_shells() -> None:
    allowed = _frontmatter(SKILL_FILE)["allowed-tools"]
    for rule in REQUIRED_RULES:
        assert rule in allowed, f"thiếu rule {rule}"


def test_can_read_images_and_write_vision_files() -> None:
    """Luồng convert đọc ảnh (Read) và ghi chữ chép / mô tả ảnh (Edit — Claude Code chỉ xét rule Edit cho
    mọi thao tác ghi file; rule ``Write(...)`` bị bỏ qua)."""
    allowed = _frontmatter(SKILL_FILE)["allowed-tools"]
    assert "Read(//**/*.assets/*)" in allowed
    assert "Edit(//**/*.vision/*.md)" in allowed


def test_can_write_summaries() -> None:
    allowed = _frontmatter(SKILL_FILE)["allowed-tools"]
    assert "Read(//**/*.md)" in allowed
    assert "Edit(//**/*.summary.md)" in allowed
    assert "Edit(//**/summary-*.md)" in allowed


def test_translate_reads_batches_and_writes_only_targets() -> None:
    allowed = _frontmatter(SKILL_FILE)["allowed-tools"]
    assert "Read(//**/.lazydoc-work/**)" in allowed
    assert "Edit(//**/.lazydoc-work/**/*.tgt.json)" in allowed


def test_no_write_or_skill_rules() -> None:
    allowed = _frontmatter(SKILL_FILE)["allowed-tools"]
    assert "Write(" not in allowed
    assert "Skill(" not in allowed


@pytest.mark.parametrize("doc", [SKILL_FILE, *GUIDE_FILES], ids=lambda p: p.name)
def test_subagents_run_in_foreground(doc: Path) -> None:
    """`allowed-tools` chỉ có hiệu lực trong lượt đã gọi skill — subagent chạy nền làm Claude kết thúc lượt
    để chờ, subagent và cả Claude mất quyền (đã tái hiện khi chạy thử luồng dịch)."""
    text = doc.read_text(encoding="utf-8")
    if "subagent" in text:
        assert "run_in_background: false" in text, f"{doc.name} giao việc cho subagent nhưng không chạy foreground"


@pytest.mark.parametrize("doc", [SKILL_FILE, *GUIDE_FILES], ids=lambda p: p.name)
def test_no_plugin_leftovers(doc: Path) -> None:
    """Skill cá nhân không có ``CLAUDE_PLUGIN_*`` hay lệnh dạng ``/lazydoc:<skill>`` của plugin cũ; guide
    phát qua ``LAZYDOC guide`` chứ không Read file trong thư mục skill (bị hỏi quyền)."""
    text = doc.read_text(encoding="utf-8")
    assert "CLAUDE_PLUGIN_" not in text
    assert "/lazydoc:" not in text
    assert "${CLAUDE_SKILL_DIR}/guides" not in text
    assert "${CLAUDE_SKILL_DIR}/references" not in text


def test_forbids_ad_hoc_scripts() -> None:
    """Đo được ở bench/summarize (2026-12-11): trong luồng skill, Claude tự viết script (``python3 -c``,
    script tạm, awk) để thống kê bảng → bị chặn quyền 4 lần mỗi lượt; trên Windows ``python3`` còn mở
    Microsoft Store. SKILL.md phải cấm rõ và chỉ chỗ lấy thống kê có sẵn."""
    text = SKILL_FILE.read_text(encoding="utf-8")
    assert "python3" in text
    assert "table_stats" in text
    assert "table_stats" in (SKILL_ROOT / "guides" / "convert.md").read_text(encoding="utf-8")


def test_guides_do_not_reference_arguments() -> None:
    """``$ARGUMENTS`` chỉ được thay trong SKILL.md, guide in qua script sẽ giữ nguyên chuỗi đó."""
    for guide in GUIDE_FILES:
        assert "$ARGUMENTS" not in guide.read_text(encoding="utf-8"), guide.name
