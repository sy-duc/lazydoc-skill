"""Bootstrap môi trường chạy cho skill lazydoc.

Module này được launcher của skill gọi bằng **Python hệ thống** (khi venv có thể chưa tồn tại),
nên chỉ được dùng thư viện chuẩn. Các lệnh:

- ``doctor``: kiểm tra Python, venv, công cụ ngoài (LibreOffice); in kết quả dạng JSON.
- ``setup``: tạo venv trong thư mục dữ liệu (mặc định ``~/.lazydoc``) và cài deps từ ``requirements.lock``.
- ``guide <tên>``: in hướng dẫn của từng luồng việc (``guides/<tên>.md``).
- Lệnh khác: chuyển tiếp sang ``python -m lazydoc_core.cli`` bằng Python của venv.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = SKILL_ROOT / "requirements.lock"
GUIDES_DIR = SKILL_ROOT / "guides"
README_GUIDE = "readme"
# Dòng gộp guide khác vào guide đang in (xem ``cmd_guide``)
_INCLUDE_RE = re.compile(r"^<!-- include: ([\w-]+) -->$", re.M)
DEFAULT_DATA_DIR_NAME = ".lazydoc"
MIN_PYTHON = (3, 10)
STAMP_NAME = ".lazydoc-stamp.json"
SETUP_LOG_NAME = "setup.log"

# Mã thoát để SKILL.md phân biệt tình huống
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NEEDS_SETUP = 3
EXIT_PYTHON_TOO_OLD = 4

STATUS_READY = "ready"
STATUS_MISSING = "missing"
STATUS_OUTDATED = "outdated"
STATUS_BROKEN = "broken"

# Vị trí cài mặc định trên Windows khi công cụ không nằm trong PATH
_WINDOWS_TOOL_PATHS: dict[str, list[str]] = {
    "libreoffice": [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ],
}
_TOOL_COMMANDS: dict[str, list[str]] = {
    "libreoffice": ["soffice", "libreoffice"],
    "uv": ["uv"],
}


@dataclass
class EnvStatus:
    """Trạng thái môi trường chạy của skill.

    Attributes:
        status: Một trong ``ready``, ``missing``, ``outdated``, ``broken``.
        data_dir: Thư mục dữ liệu của skill.
        venv_dir: Thư mục venv.
        detail: Mô tả ngắn lý do của trạng thái (cho người đọc).
    """

    status: str
    data_dir: Path
    venv_dir: Path
    detail: str = ""
    extra: dict[str, object] = field(default_factory=dict)


# --- Đường dẫn ---


def is_placeholder(value: str) -> bool:
    """Kiểm tra chuỗi có phải biến ``${...}`` chưa được Claude Code thay thế không."""
    return value.startswith("${") and value.endswith("}")


def resolve_data_dir(cli_value: str | None) -> Path:
    """Xác định thư mục dữ liệu của skill (chứa venv, log setup).

    Thứ tự ưu tiên: tham số ``--data`` → biến môi trường ``LAZYDOC_DATA_DIR`` → ``~/.lazydoc``.
    Không đặt trong thư mục skill: người dùng cập nhật skill bằng cách thay cả thư mục.

    Args:
        cli_value: Giá trị ``--data`` từ dòng lệnh (có thể rỗng hoặc là placeholder chưa thay).

    Returns:
        Đường dẫn tuyệt đối tới thư mục dữ liệu.
    """
    candidates = [
        cli_value,
        os.environ.get("LAZYDOC_DATA_DIR"),
    ]
    for value in candidates:
        if value and value.strip() and not is_placeholder(value.strip()):
            return Path(value.strip()).expanduser().resolve()
    return (Path.home() / DEFAULT_DATA_DIR_NAME).resolve()


def venv_python(venv_dir: Path) -> Path:
    """Đường dẫn interpreter Python bên trong venv theo hệ điều hành."""
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


# --- Lock & stamp ---


def lock_hash(lock_file: Path = LOCK_FILE) -> str:
    """Tính SHA-256 của file lock, chuẩn hóa xuống dòng để CRLF/LF cho cùng kết quả."""
    content = lock_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def read_stamp(venv_dir: Path) -> dict[str, object] | None:
    """Đọc stamp ghi lại lần setup thành công gần nhất; None nếu không có hoặc hỏng."""
    stamp_file = venv_dir / STAMP_NAME
    try:
        return json.loads(stamp_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_stamp(venv_dir: Path, installer: str) -> None:
    """Ghi stamp sau khi cài thành công (ghi atomic)."""
    stamp = {
        "lock_sha256": lock_hash(),
        "python": ".".join(str(p) for p in sys.version_info[:3]),
        "installer": installer,
        "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    stamp_file = venv_dir / STAMP_NAME
    tmp_file = stamp_file.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(stamp, indent=2), encoding="utf-8")
    os.replace(tmp_file, stamp_file)


# --- Kiểm tra môi trường ---


def check_env(data_dir: Path) -> EnvStatus:
    """Xác định trạng thái venv của skill (không cài gì).

    Args:
        data_dir: Thư mục dữ liệu của skill.

    Returns:
        EnvStatus mô tả venv đã sẵn sàng, thiếu, lỗi thời hay hỏng.
    """
    venv_dir = data_dir / "venv"
    if not venv_dir.exists():
        return EnvStatus(STATUS_MISSING, data_dir, venv_dir, "Chưa có venv.")
    if not venv_python(venv_dir).exists():
        return EnvStatus(STATUS_BROKEN, data_dir, venv_dir, "Venv thiếu interpreter Python.")
    stamp = read_stamp(venv_dir)
    if stamp is None:
        return EnvStatus(STATUS_BROKEN, data_dir, venv_dir, "Venv chưa cài xong (không có stamp).")
    if stamp.get("lock_sha256") != lock_hash():
        return EnvStatus(
            STATUS_OUTDATED, data_dir, venv_dir, "requirements.lock đã đổi so với lần cài trước."
        )
    return EnvStatus(STATUS_READY, data_dir, venv_dir, "Venv sẵn sàng.", {"stamp": stamp})


def find_tool(name: str) -> str | None:
    """Tìm đường dẫn công cụ ngoài (PATH trước, sau đó vị trí cài mặc định trên Windows)."""
    for command in _TOOL_COMMANDS.get(name, [name]):
        found = shutil.which(command)
        if found:
            return found
    if os.name == "nt":
        for candidate in _WINDOWS_TOOL_PATHS.get(name, []):
            if Path(candidate).exists():
                return candidate
    return None


def _child_env() -> dict[str, str]:
    """Biến môi trường cho tiến trình con: UTF-8 và import được lazydoc_core."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    # PyMuPDF in gợi ý cài thêm gói ra stdout — làm hỏng JSON output của CLI
    env["PYMUPDF_SUGGEST_LAYOUT_ANALYZER"] = "0"
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SKILL_ROOT) + (os.pathsep + existing if existing else "")
    return env


def check_imports(venv_dir: Path) -> dict[str, object]:
    """Chạy ``lazydoc_core.cli check-imports`` trong venv để xác nhận deps import được."""
    result = subprocess.run(
        [str(venv_python(venv_dir)), "-m", "lazydoc_core.cli", "check-imports"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_child_env(),
    )
    try:
        return json.loads(result.stdout)
    except ValueError:
        return {"ok": False, "errors": {"_": (result.stderr or result.stdout).strip()[-2000:]}}


def cmd_doctor(data_dir: Path) -> int:
    """In báo cáo môi trường dạng JSON.

    Returns:
        ``EXIT_OK`` nếu sẵn sàng, ``EXIT_NEEDS_SETUP`` nếu cần chạy setup,
        ``EXIT_PYTHON_TOO_OLD`` nếu Python hệ thống quá cũ.
    """
    python_ok = sys.version_info[:2] >= MIN_PYTHON
    env = check_env(data_dir)
    report: dict[str, object] = {
        "python": {
            "executable": sys.executable,
            "version": ".".join(str(p) for p in sys.version_info[:3]),
            "ok": python_ok,
            "required": ">=" + ".".join(str(p) for p in MIN_PYTHON),
        },
        "skill_root": str(SKILL_ROOT),
        "data_dir": str(env.data_dir),
        "venv": {"path": str(env.venv_dir), "status": env.status, "detail": env.detail},
        "tools": {
            "uv": find_tool("uv"),
            "libreoffice": find_tool("libreoffice"),
        },
    }
    exit_code = EXIT_OK
    if not python_ok:
        exit_code = EXIT_PYTHON_TOO_OLD
    elif env.status != STATUS_READY:
        exit_code = EXIT_NEEDS_SETUP
    else:
        imports = check_imports(env.venv_dir)
        report["packages"] = imports
        if not imports.get("ok"):
            report["venv"] = {
                "path": str(env.venv_dir),
                "status": STATUS_BROKEN,
                "detail": "Có thư viện không import được.",
            }
            exit_code = EXIT_NEEDS_SETUP
    report["exit_code"] = exit_code
    _print_json(report)
    return exit_code


# --- Setup ---


def _run_logged(command: list[str], log_file: Path) -> None:
    """Chạy lệnh, ghi toàn bộ output vào log; lỗi → RuntimeError kèm phần cuối log."""
    with log_file.open("a", encoding="utf-8") as log:
        log.write(f"\n$ {' '.join(command)}\n")
        log.flush()
        result = subprocess.run(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=_child_env(),
        )
    if result.returncode != 0:
        tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]
        raise RuntimeError(
            f"Lệnh thất bại (mã {result.returncode}): {' '.join(command)}\n" + "\n".join(tail)
        )


def build_setup_commands(venv_dir: Path, uv_path: str | None, create_venv: bool) -> list[list[str]]:
    """Dựng danh sách lệnh tạo venv và cài deps.

    Args:
        venv_dir: Thư mục venv đích.
        uv_path: Đường dẫn ``uv`` nếu có; None → dùng ``venv`` + ``pip``.
        create_venv: True nếu cần tạo venv mới.

    Returns:
        Danh sách lệnh (mỗi lệnh là list tham số) theo thứ tự chạy.
    """
    python = str(venv_python(venv_dir))
    commands: list[list[str]] = []
    if uv_path:
        if create_venv:
            commands.append([uv_path, "venv", "--python", sys.executable, str(venv_dir)])
        commands.append([uv_path, "pip", "install", "--python", python, "-r", str(LOCK_FILE)])
    else:
        if create_venv:
            commands.append([sys.executable, "-m", "venv", str(venv_dir)])
        commands.append(
            [
                python, "-m", "pip", "install",
                "--disable-pip-version-check", "--no-input",
                "-r", str(LOCK_FILE),
            ]
        )
    return commands


def cmd_setup(data_dir: Path, force: bool = False) -> int:
    """Tạo venv và cài deps; bỏ qua nếu đã sẵn sàng (trừ khi ``force``)."""
    if sys.version_info[:2] < MIN_PYTHON:
        _print_json({"ok": False, "error": "Python hệ thống quá cũ, cần >= 3.10.", "exit_code": EXIT_PYTHON_TOO_OLD})
        return EXIT_PYTHON_TOO_OLD

    env = check_env(data_dir)
    if env.status == STATUS_READY and not force:
        _print_json(
            {"ok": True, "skipped": True, "detail": "Venv đã sẵn sàng.", "venv": str(env.venv_dir), "exit_code": EXIT_OK}
        )
        return EXIT_OK

    data_dir.mkdir(parents=True, exist_ok=True)
    # Venv hỏng, lỗi thời (lock đổi — pip không gỡ gói đã bỏ khỏi lock) hoặc cài lại cưỡng bức
    # → xóa làm lại cho khớp đúng lock. Chỉ xóa venv trong thư mục dữ liệu.
    if env.venv_dir.exists() and (env.status in (STATUS_BROKEN, STATUS_OUTDATED) or force):
        shutil.rmtree(env.venv_dir)
    create_venv = not env.venv_dir.exists()

    uv_path = find_tool("uv")
    installer = "uv" if uv_path else "pip"
    log_file = data_dir / SETUP_LOG_NAME
    log_file.write_text(f"# lazydoc setup {dt.datetime.now().isoformat(timespec='seconds')}\n", encoding="utf-8")

    try:
        for command in build_setup_commands(env.venv_dir, uv_path, create_venv):
            _run_logged(command, log_file)
        write_stamp(env.venv_dir, installer)
    except (OSError, RuntimeError) as e:
        _print_json({"ok": False, "error": str(e), "log": str(log_file), "exit_code": EXIT_ERROR})
        return EXIT_ERROR

    _print_json(
        {
            "ok": True,
            "installer": installer,
            "venv": str(env.venv_dir),
            "size_mb": round(_dir_size(env.venv_dir) / 1024 / 1024),
            "log": str(log_file),
            "exit_code": EXIT_OK,
        }
    )
    return EXIT_OK


def _dir_size(path: Path) -> int:
    """Tổng dung lượng (bytes) các file trong thư mục."""
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


# --- Chuyển tiếp lệnh sang venv ---


def cmd_forward(data_dir: Path, args: list[str]) -> int:
    """Chạy ``lazydoc_core.cli`` bằng Python của venv với các tham số còn lại."""
    env = check_env(data_dir)
    if env.status != STATUS_READY:
        _print_json(
            {
                "ok": False,
                "needs_setup": True,
                "venv_status": env.status,
                "detail": env.detail + " Chạy lệnh `setup` trước.",
                "exit_code": EXIT_NEEDS_SETUP,
            }
        )
        return EXIT_NEEDS_SETUP
    result = subprocess.run(
        [str(venv_python(env.venv_dir)), "-m", "lazydoc_core.cli", *args],
        env=_child_env(),
    )
    return result.returncode


# --- Entry point ---


def _print_json(data: dict[str, object]) -> None:
    """In JSON UTF-8 (không escape tiếng Việt) ra stdout."""
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _configure_stdout() -> None:
    """Ép stdout/stderr dùng UTF-8 — console Windows mặc định có thể là cp1252."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def build_parser() -> argparse.ArgumentParser:
    """Parser cho các tham số chung và lệnh của bootstrap."""
    parser = argparse.ArgumentParser(prog="lazydoc", description="Launcher của skill lazydoc.")
    parser.add_argument("--data", default=None, help="Thư mục dữ liệu (mặc định ~/.lazydoc).")
    parser.add_argument("command", help="doctor | setup | guide <tên> | <lệnh của lazydoc_core.cli>")
    parser.add_argument("--force", action="store_true", help="(setup) Xóa venv và cài lại từ đầu.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Điểm vào của launcher.

    Args:
        argv: Tham số dòng lệnh (không gồm tên chương trình).

    Returns:
        Mã thoát.
    """
    _configure_stdout()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args, rest = parser.parse_known_args(argv)
    data_dir = resolve_data_dir(args.data)

    if args.command == "doctor":
        return cmd_doctor(data_dir)
    if args.command == "setup":
        return cmd_setup(data_dir, force=args.force)
    if args.command == "guide":
        return cmd_guide(rest[0] if rest else "")
    forwarded = [args.command, *rest] + (["--force"] if args.force else [])
    return cmd_forward(data_dir, forwarded)


def cmd_guide(name: str) -> int:
    """In nội dung một hướng dẫn trong ``guides/`` (markdown thuần, không phải JSON).

    Hướng dẫn được phát qua lệnh này thay vì để Claude đọc file: thư mục skill
    (``~/.claude/skills/lazydoc``) nằm ngoài thư mục làm việc nên Read file trong đó bị hỏi quyền, còn
    lệnh launcher đã được phép trong ``allowed-tools``. ``guide readme`` in README của skill (hướng dẫn
    cho người dùng).

    Dòng ``<!-- include: <tên> -->`` trong guide được thay bằng nội dung guide đó (bỏ tiêu đề cấp 1,
    hạ heading ``##`` → ``###``) — luồng dùng chung bước convert nhận đủ hướng dẫn trong một lần gọi.
    """
    sources = {p.stem: p for p in GUIDES_DIR.glob("*.md")}
    # Bản deploy: README.md là hướng dẫn người dùng. Repo phát triển: hướng dẫn người dùng nằm ở
    # SKILL_README.md (README.md của repo dành cho người phát triển); deploy chép nó thành README.md.
    dev_readme = SKILL_ROOT / "SKILL_README.md"
    sources[README_GUIDE] = dev_readme if dev_readme.is_file() else SKILL_ROOT / "README.md"
    if name not in sources:
        print(f"Không có hướng dẫn '{name}'. Có: {', '.join(sorted(sources))}")
        return EXIT_USAGE

    def expand(match: re.Match[str]) -> str:
        included = match.group(1)
        if included not in sources or included == name:
            raise ValueError(f"guide '{name}' include '{included}' không hợp lệ")
        lines = sources[included].read_text(encoding="utf-8").strip().splitlines()
        body = lines[1:] if lines and lines[0].startswith("# ") else lines
        return "\n".join(f"#{line}" if line.startswith("## ") else line for line in body).strip()

    print(_INCLUDE_RE.sub(expand, sources[name].read_text(encoding="utf-8")))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
