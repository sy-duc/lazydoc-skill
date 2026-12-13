"""Giao diện chung của bộ ghi file dịch (writer) — giữ nguyên interface của tool cũ."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path

TranslateFn = Callable[[str], str]


class FileWriter(ABC):
    """Writer mở file gốc, gọi ``translate_fn`` cho từng đơn vị chữ, ghi file mới giữ định dạng.

    Cùng một writer chạy hai lần: lần thu thập (``translate_fn`` trả nguyên gốc) và lần ghép bản dịch.
    Thứ tự và cách tách đơn vị chữ phải **xác định** (cùng file gốc → cùng các chuỗi).
    """

    extensions: tuple[str, ...] = ()

    def __init__(self) -> None:
        # Cảnh báo cho người dùng sau khi ghi (vd đoạn giữ nguyên vì tag bản dịch không dùng được)
        self.warnings: list[str] = []

    @abstractmethod
    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        """Ghi bản dịch của ``source`` ra ``output``.

        Args:
            source: File gốc.
            output: File đích (định dạng theo ``output_suffix``).
            translate_fn: Hàm dịch một đơn vị chữ.
        """

    def output_suffix(self, source: Path) -> str:
        """Phần mở rộng của file đích (mặc định giữ nguyên; vd .xls → .xlsx)."""
        return source.suffix.lower()

    def verify(self, source: Path, output: Path) -> list[str]:
        """Kiểm tra file đích sau khi ghi (bất biến, mở lại được...); trả về danh sách lỗi."""
        return []
