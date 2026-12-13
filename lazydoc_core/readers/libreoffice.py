"""Chuyển định dạng Office cũ (.doc, .ppt, .xls) sang định dạng mới bằng LibreOffice headless."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from lazydoc_core.bootstrap import find_tool
from lazydoc_core.readers.base import MissingToolError

_TIMEOUT_SECONDS = 180


@contextmanager
def converted_copy(source: Path, target_ext: str) -> Iterator[Path]:
    """Tạo bản chuyển đổi tạm của ``source`` sang ``target_ext`` (vd ``docx``).

    Dùng profile LibreOffice riêng trong thư mục tạm để không đụng cửa sổ LibreOffice người
    dùng đang mở (dùng chung profile sẽ khiến lệnh headless thoát ngay mà không làm gì).

    Args:
        source: File gốc định dạng cũ.
        target_ext: Định dạng đích, không có dấu chấm.

    Yields:
        Đường dẫn file đã chuyển đổi (bị xóa khi thoát context).

    Raises:
        MissingToolError: Máy chưa cài LibreOffice.
        RuntimeError: Chuyển đổi thất bại hoặc quá lâu.
    """
    soffice = find_tool("libreoffice")
    if not soffice:
        raise MissingToolError(
            f"Cần cài LibreOffice để đọc file {source.suffix} "
            f"(hoặc mở file bằng Office và lưu lại dạng .{target_ext})."
        )
    with tempfile.TemporaryDirectory(prefix="lazydoc-lo-") as tmp:
        tmp_dir = Path(tmp)
        profile = (tmp_dir / "profile").as_uri()
        command = [
            soffice, f"-env:UserInstallation={profile}", "--headless",
            "--convert-to", target_ext, "--outdir", str(tmp_dir), str(source),
        ]
        try:
            subprocess.run(command, capture_output=True, timeout=_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"LibreOffice chuyển đổi quá {_TIMEOUT_SECONDS} giây.") from e
        output = tmp_dir / f"{source.stem}.{target_ext}"
        if not output.exists():
            raise RuntimeError(f"LibreOffice không chuyển đổi được file {source.suffix} này.")
        yield output
