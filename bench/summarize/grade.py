"""Chấm kết quả thử nghiệm so sánh (chỉ cần thư viện chuẩn).

    python bench/summarize/grade.py <thư mục kết quả của run_bench.py>

Ghi ``grade.json`` vào từng thư mục lần chạy và ``report.md`` (bảng tổng hợp) vào thư mục kết quả.

Văn bản được chấm = câu trả lời cuối trong chat + file báo cáo Claude ghi ra (tên chứa summary / tóm tắt /
báo cáo / report...). File trích xuất trung gian (``*.docx.md`` của lazydoc, ``*.txt`` Claude tự dump...)
**không** được chấm vì chứa nguyên văn tài liệu — danh sách file được/không được chấm ghi trong
``grade.json`` để kiểm tra tay.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH_DIR))

from scenarios import CONTRADICTION_WORDS, SCENARIOS  # noqa: E402

REPORT_NAME_RE = re.compile(
    r"summary|tom[-_ ]?tat|tóm[-_ ]?tắt|report|bao[-_ ]?cao[-_ ]?tong|báo[-_ ]?cáo[-_ ]?tổng|tong[-_ ]?hop"
    r"|tổng[-_ ]?hợp|tra[-_ ]?loi|trả[-_ ]?lời|answer",
    re.I,
)
SKIP_DIR_PARTS = {"venv", ".venv", "node_modules", ".lazydoc-work", "parts"}
CONVERTED_SUFFIXES = (".docx.md", ".xlsx.md", ".pptx.md", ".csv.md")
PIP_INSTALL_RE = re.compile(r"pip3?(\.exe)?\s+install|-m\s+pip\s+install|uv\s+pip\s+install|uv\s+add", re.I)
VENV_RE = re.compile(r"-m\s+venv|virtualenv|uv\s+venv", re.I)
SHELL_TOOLS = {"Bash", "PowerShell"}


def load_events(transcript: Path) -> list[dict]:
    """Đọc các sự kiện stream-json (bỏ dòng không phải JSON)."""
    events = []
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return events


def collect_tool_uses(events: list[dict]) -> list[dict]:
    """Mọi lần gọi tool (cả của subagent) trong transcript."""
    uses = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        for item in event.get("message", {}).get("content", []):
            if isinstance(item, dict) and item.get("type") == "tool_use":
                uses.append({
                    "name": item.get("name"),
                    "input": item.get("input", {}),
                    "subagent": event.get("parent_tool_use_id") is not None,
                })
    return uses


def report_files(work: Path) -> tuple[list[Path], list[Path]]:
    """Tách file Claude ghi ra thành (file báo cáo được chấm, file khác không chấm)."""
    graded, skipped = [], []
    for path in sorted(work.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue
        relative = path.relative_to(work)
        if relative.parts[0] == "docs" and len(relative.parts) == 2:
            continue  # tài liệu gốc
        in_skipped_dir = any(
            part in SKIP_DIR_PARTS or part.endswith((".assets", ".vision")) for part in relative.parts[:-1]
        )
        is_report = REPORT_NAME_RE.search(path.name) and not path.name.endswith(CONVERTED_SUFFIXES)
        (graded if is_report and not in_skipped_dir else skipped).append(path)
    return graded, skipped


def grade_run(run_dir: Path) -> dict:
    """Chấm một lần chạy."""
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    scenario = SCENARIOS[meta["scenario"]]
    events = load_events(run_dir / "transcript.jsonl")
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    answer = result.get("result") or ""

    work = run_dir / "work"
    graded_files, skipped_files = report_files(work)
    full_text = "\n\n".join([answer, *(p.read_text(encoding="utf-8", errors="replace") for p in graded_files)])

    use_answer_pattern = scenario.key == "s2"
    facts = {}
    for fact in scenario.facts:
        pattern = fact.answer if use_answer_pattern else fact.evidence
        facts[fact.key] = {
            "hidden": fact.hidden,
            "in_chat": bool(re.search(pattern, answer, re.I)),
            "in_output": bool(re.search(pattern, full_text, re.I)),
        }
    has_contradiction_word = bool(re.search(CONTRADICTION_WORDS, full_text, re.I))
    contradictions = {}
    for item in scenario.contradictions:
        both = all(re.search(p, full_text, re.I) for p in item.patterns)
        contradictions[item.key] = {"both_values": both, "flagged": both and has_contradiction_word}

    uses = collect_tool_uses(events)
    tool_counts: dict[str, int] = defaultdict(int)
    for use in uses:
        tool_counts[use["name"]] += 1
    shell_commands = [
        str(u["input"].get("command", "")) for u in uses if u["name"] in SHELL_TOOLS
    ]
    model_usage = result.get("modelUsage") or {}
    tokens = {
        key: sum(int(m.get(key, 0) or 0) for m in model_usage.values())
        for key in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
    }
    hidden = [f for f in facts.values() if f["hidden"]]
    grade = {
        **meta,
        "model": init.get("model"),
        "is_error": result.get("is_error", True),
        "num_turns": result.get("num_turns"),
        "duration_s": round((result.get("duration_ms") or 0) / 1000, 1),
        "cost_usd": result.get("total_cost_usd"),
        "tokens": tokens,
        "permission_denials": len(result.get("permission_denials") or []),
        "tool_counts": dict(tool_counts),
        "subagent_calls": tool_counts.get("Agent", 0) + tool_counts.get("Task", 0),
        "shell_commands": len(shell_commands),
        "pip_installs": sum(bool(PIP_INSTALL_RE.search(c)) for c in shell_commands),
        "venv_creations": sum(bool(VENV_RE.search(c)) for c in shell_commands),
        "facts": facts,
        "hidden_found": sum(f["in_output"] for f in hidden),
        "hidden_found_chat": sum(f["in_chat"] for f in hidden),
        "hidden_total": len(hidden),
        "contradictions": contradictions,
        "graded_files": [str(p.relative_to(work)) for p in graded_files],
        "skipped_files": [str(p.relative_to(work)) for p in skipped_files][:50],
        "answer_chars": len(answer),
    }
    (run_dir / "grade.json").write_text(json.dumps(grade, ensure_ascii=False, indent=2), encoding="utf-8")
    return grade


def _avg(values: list[float | int | None], digits: int = 1) -> str:
    clean = [v for v in values if v is not None]
    return f"{mean(clean):.{digits}f}" if clean else "–"


def build_report(grades: list[dict]) -> str:
    """Bảng tổng hợp theo tình huống × cách chạy (trung bình các lần lặp)."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for g in grades:
        groups[(g["scenario"], g["condition"])].append(g)
    lines = [
        "# Kết quả thử nghiệm so sánh: skill lazydoc và prompt thường",
        "",
        "| Tình huống | Cách | Lần | Dữ kiện ẩn tìm thấy | Mâu thuẫn chỉ ra | Lệnh shell | Hỏi quyền bị chặn"
        " | Cài pip | Subagent | Lượt | Thời gian (s) | Chi phí quy đổi (USD) | Token ra |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for (scenario, condition), items in sorted(groups.items()):
        total = items[0]["hidden_total"]
        found = "; ".join(str(g["hidden_found"]) for g in items)
        flagged = "; ".join(
            str(sum(c["flagged"] for c in g["contradictions"].values())) for g in items
        ) if items[0]["contradictions"] else "–"
        lines.append(
            f"| {scenario} | {condition} | {len(items)} | {found} / {total} | {flagged}"
            f" | {_avg([g['shell_commands'] for g in items])} | {_avg([g['permission_denials'] for g in items])}"
            f" | {_avg([g['pip_installs'] for g in items])} | {_avg([g['subagent_calls'] for g in items])}"
            f" | {_avg([g['num_turns'] for g in items])} | {_avg([g['duration_s'] for g in items], 0)}"
            f" | {_avg([g['cost_usd'] for g in items], 2)} | {_avg([g['tokens']['outputTokens'] for g in items], 0)} |"
        )
    lines += ["", "## Chi tiết dữ kiện (✓ = có trong câu trả lời/báo cáo)", ""]
    keys = sorted({k for g in grades for k in g["facts"]})
    for scenario in sorted({g["scenario"] for g in grades}):
        runs = sorted((g for g in grades if g["scenario"] == scenario), key=lambda g: (g["condition"], g["repeat"]))
        fact_keys = [k for k in keys if k in runs[0]["facts"]]
        lines.append(f"### {scenario}: {SCENARIOS[scenario].title}")
        lines.append("")
        lines.append("| Dữ kiện | " + " | ".join(f"{g['condition']} r{g['repeat']}" for g in runs) + " |")
        lines.append("|---|" + "---|" * len(runs))
        for key in fact_keys:
            cells = ["✓" if g["facts"][key]["in_output"] else "✗" for g in runs]
            lines.append(f"| {key} | " + " | ".join(cells) + " |")
        for key in runs[0]["contradictions"]:
            cells = [
                "✓" if g["contradictions"][key]["flagged"] else ("½" if g["contradictions"][key]["both_values"] else "✗")
                for g in runs
            ]
            lines.append(f"| mâu thuẫn: {key} | " + " | ".join(cells) + " |")
        lines.append("")
    lines.append("½ = nêu cả hai giá trị nhưng không có từ chỉ mâu thuẫn.")
    return "\n".join(lines) + "\n"


def main() -> int:
    """Điểm vào dòng lệnh."""
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out_dir = Path(sys.argv[1])
    grades = [grade_run(meta.parent) for meta in sorted(out_dir.glob("*/meta.json"))]
    if not grades:
        print("Không có lần chạy nào để chấm.", file=sys.stderr)
        return 1
    report = build_report(grades)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
