"""Chạy thử nghiệm so sánh bằng ``claude -p``: skill lazydoc và prompt thường trên cùng bộ tài liệu.

Chạy từ gốc repo (chỉ cần thư viện chuẩn), sau khi đã sinh bộ tài liệu bằng ``make_corpus.py``:

    python bench/summarize/run_bench.py --out <thư mục kết quả> [--scenarios s1 s2 s3]
        [--conditions skill plain] [--repeats 2] [--parallel 2]

Mỗi lần chạy có thư mục riêng ``<out>/<tình huống>-<cách>-r<lần>/`` gồm ``work/docs/`` (bản sao tài liệu),
``transcript.jsonl`` (stream-json) và ``meta.json``. Lần chạy đã có ``meta.json`` được bỏ qua (chạy lại lệnh
để làm tiếp phần còn thiếu).

Hai cách chạy:
- ``skill``: ``/lazydoc <yêu cầu>``, quyền mặc định — đúng như người dùng thật gọi skill.
- ``plain``: cùng yêu cầu, chặn tool Skill (để lazydoc hay skill khác không tự kích hoạt). Cho phép sẵn
  Bash/PowerShell/Read/Write/Edit/Glob/Grep, mô phỏng người dùng bấm đồng ý mọi hộp thoại hỏi quyền; số
  lệnh shell được ghi lại để ước lượng số lần bị hỏi. Đặt ``PIP_REQUIRE_VIRTUALENV=true`` để Claude không
  cài được thư viện vào Python chung của máy (lệnh cài vẫn được ghi nhận khi chấm).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH_DIR))

from scenarios import SCENARIOS, Scenario  # noqa: E402

CORPUS_DIR = BENCH_DIR / "corpus"
PLAIN_ALLOWED_TOOLS = "Bash,PowerShell,Read,Write,Edit,Glob,Grep"
RUN_TIMEOUT_SECONDS = 45 * 60

# Windows: ``python3`` mặc định là alias Microsoft Store — gọi tới là bật cửa sổ Store trên máy chạy thử.
# Shim dưới đây in đúng thông báo + exit code của alias (Claude thấy kết quả y như máy thật) nhưng không
# mở Store. Đặt đầu PATH cho cả hai cách chạy.
STORE_ALIAS_MESSAGE = (
    "Python was not found; run without arguments to install from the Microsoft Store, or disable this "
    "shortcut from Settings > Apps > Advanced app settings > App execution aliases."
)
STORE_ALIAS_EXIT = 49


def make_python3_shim(out_dir: Path) -> Path | None:
    """Tạo thư mục chứa shim ``python3`` (Git Bash + cmd/PowerShell) nếu máy dùng alias Microsoft Store.

    Returns:
        Thư mục shim, hoặc None khi không cần (không phải Windows, hoặc ``python3`` là Python thật).
    """
    found = shutil.which("python3")
    if os.name != "nt" or not found or "WindowsApps" not in found:
        return None
    shim_dir = out_dir / "_shim"
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / "python3").write_text(
        f"#!/bin/sh\necho '{STORE_ALIAS_MESSAGE}' >&2\nexit {STORE_ALIAS_EXIT}\n", encoding="utf-8", newline="\n"
    )
    (shim_dir / "python3.cmd").write_text(
        f"@echo off\r\necho {STORE_ALIAS_MESSAGE} 1>&2\r\nexit /b {STORE_ALIAS_EXIT}\r\n", encoding="utf-8"
    )
    return shim_dir


def build_command(
    claude: str, scenario: Scenario, condition: str, shim_dir: Path | None = None
) -> tuple[list[str], dict[str, str]]:
    """Dựng lệnh ``claude -p`` và biến môi trường cho một cách chạy.

    Args:
        claude: Đường dẫn tới CLI ``claude``.
        scenario: Tình huống thử nghiệm.
        condition: ``skill`` hoặc ``plain``.
        shim_dir: Thư mục shim ``python3`` đặt đầu PATH (xem ``make_python3_shim``).

    Returns:
        Cặp (danh sách tham số lệnh, biến môi trường).
    """
    env = dict(os.environ)
    if shim_dir:
        env["PATH"] = f"{shim_dir}{os.pathsep}{env.get('PATH', '')}"
    # Máy người dùng thật không có biến này; để lại sẽ giúp script Claude tự viết in tiếng Việt dễ hơn
    env.pop("PYTHONIOENCODING", None)
    if condition == "skill":
        prompt = f"/lazydoc {scenario.prompt}"
        extra: list[str] = []
    else:
        prompt = scenario.prompt[0].upper() + scenario.prompt[1:]
        extra = ["--disallowedTools", "Skill", "--allowedTools", PLAIN_ALLOWED_TOOLS]
        env["PIP_REQUIRE_VIRTUALENV"] = "true"
    command = [claude, "-p", prompt, "--output-format", "stream-json", "--verbose", *extra]
    return command, env


def find_claude() -> str | None:
    """Tìm CLI ``claude``; trên Windows ưu tiên ``claude.exe`` thật thay vì shim ``.cmd`` của npm
    (đi qua cmd.exe thì prompt nhiều dòng bị cắt)."""
    found = shutil.which("claude")
    if found and found.lower().endswith(".cmd"):
        exe = Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            return str(exe)
    return found


def run_one(
    claude: str, out_dir: Path, scenario: Scenario, condition: str, repeat: int, shim_dir: Path | None
) -> str:
    """Chạy một lần thử nghiệm; bỏ qua nếu đã có kết quả.

    Returns:
        Một dòng trạng thái để in ra.
    """
    run_dir = out_dir / f"{scenario.key}-{condition}-r{repeat}"
    meta_file = run_dir / "meta.json"
    if meta_file.exists():
        return f"= {run_dir.name}: đã có kết quả, bỏ qua"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    work = run_dir / "work"
    shutil.copytree(CORPUS_DIR / scenario.corpus, work / "docs")
    command, env = build_command(claude, scenario, condition, shim_dir)
    started = time.time()
    timed_out = False
    with (run_dir / "transcript.jsonl").open("wb") as stdout, (run_dir / "stderr.txt").open("wb") as stderr:
        try:
            completed = subprocess.run(
                command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                timeout=RUN_TIMEOUT_SECONDS,
            )
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = -1
    meta = {
        "scenario": scenario.key,
        "condition": condition,
        "repeat": repeat,
        "prompt": command[2],
        "command": command[3:],
        "exit_code": exit_code,
        "timed_out": timed_out,
        "wall_seconds": round(time.time() - started, 1),
    }
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"{'✓' if exit_code == 0 else '✗'} {run_dir.name}: exit {exit_code}, {meta['wall_seconds']}s"


def main() -> int:
    """Điểm vào dòng lệnh."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path, help="Thư mục chứa kết quả các lần chạy.")
    parser.add_argument("--scenarios", nargs="+", default=list(SCENARIOS), choices=list(SCENARIOS))
    parser.add_argument("--conditions", nargs="+", default=["skill", "plain"], choices=["skill", "plain"])
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--parallel", type=int, default=2, help="Số lần chạy song song.")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    claude = find_claude()
    if not claude:
        print("Không tìm thấy lệnh claude trong PATH.", file=sys.stderr)
        return 1
    if not CORPUS_DIR.exists():
        print("Chưa có bộ tài liệu — chạy make_corpus.py trước.", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    shim_dir = make_python3_shim(args.out)
    # Xen kẽ hai cách chạy để chênh lệch theo thời điểm (tải máy chủ, giới hạn usage) chia đều
    jobs = [
        (SCENARIOS[s], condition, repeat)
        for repeat in range(1, args.repeats + 1)
        for s in args.scenarios
        for condition in args.conditions
    ]
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futures = [pool.submit(run_one, claude, args.out, *job, shim_dir) for job in jobs]
        for future in futures:
            print(future.result(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
