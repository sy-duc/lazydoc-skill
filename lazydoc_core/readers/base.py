"""Thành phần dùng chung cho các bộ đọc định dạng (reader)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from lazydoc_core.model import Document


class UnsupportedFormatError(ValueError):
    """Định dạng file chưa được hỗ trợ."""


class MissingToolError(RuntimeError):
    """Thiếu công cụ ngoài (vd LibreOffice) để đọc định dạng này."""


class PasswordRequiredError(RuntimeError):
    """File cần mật khẩu để mở, hoặc mật khẩu đã cho không đúng."""


class AssetStore:
    """Nơi ghi ảnh xuất ra từ tài liệu; trả về đường dẫn tương đối để chèn vào markdown.

    Attributes:
        directory: Thư mục ghi ảnh (có thể là thư mục tạm, đổi tên sau khi convert xong).
        link_prefix: Tiền tố đường dẫn dùng trong markdown (tên thư mục assets cuối cùng).
        count: Số ảnh đã ghi.
    """

    def __init__(self, directory: Path, link_prefix: str) -> None:
        self.directory = directory
        self.link_prefix = link_prefix.rstrip("/")
        self.count = 0
        self._links: dict[str, str] = {}

    def add(self, data: bytes, ext: str, key: str | None = None, stem: str = "image") -> str:
        """Ghi một ảnh (bỏ qua nếu ``key`` đã ghi trước đó) và trả về link tương đối.

        Args:
            data: Nội dung ảnh.
            ext: Phần mở rộng, gồm dấu chấm (``.png``).
            key: Khóa chống trùng (vd tên part trong file Office); None → luôn ghi mới.
            stem: Tiền tố tên file ảnh.

        Returns:
            Đường dẫn dạng ``<link_prefix>/<tên ảnh>`` dùng trong markdown.
        """
        if key is not None and key in self._links:
            return self._links[key]
        self.count += 1
        name = f"{stem}{self.count:03d}{ext.lower()}"
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / name).write_bytes(data)
        link = f"{self.link_prefix}/{name}"
        if key is not None:
            self._links[key] = link
        return link


DEFAULT_MAX_ROWS = 2000


@dataclass
class ReadOptions:
    """Tùy chọn khi đọc file.

    Attributes:
        max_rows: Số hàng có dữ liệu tối đa mỗi sheet/bảng tính đưa vào markdown; None = không giới hạn.
        password: Mật khẩu mở file (PDF). Không bao giờ ghi vào log hay output.
        ocr_texts: Chữ Claude đã chép từ ảnh của từng trang cần OCR: số trang (từ 1) → markdown.
    """

    max_rows: int | None = DEFAULT_MAX_ROWS
    password: str | None = field(default=None, repr=False)
    ocr_texts: dict[int, str] = field(default_factory=dict, repr=False)


# Cạnh dài ảnh render cho Claude đọc: ảnh lớn hơn bị Claude thu nhỏ lại nên không lợi thêm độ nét
OCR_IMAGE_LONG_EDGE = 1568


@dataclass
class ReadResult:
    """Kết quả đọc một file.

    Attributes:
        document: Tài liệu dạng mô hình.
        warnings: Cảnh báo cho người dùng (nội dung bỏ qua, chưa hỗ trợ...).
    """

    document: Document
    warnings: list[str] = field(default_factory=list)


class Reader(Protocol):
    """Giao diện chung của bộ đọc định dạng."""

    extensions: tuple[str, ...]

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc file thành ``ReadResult``."""
        ...
