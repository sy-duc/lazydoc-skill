"""Hai chế độ của ``translate_fn`` truyền cho writer (giao thức của tool cũ, design mục 8.2).

Writer tự duyệt file và gọi ``translate_fn(text) -> str`` cho từng đơn vị chữ:
- ``Collector`` (prepare): ghi nhận chuỗi, trả nguyên gốc — writer ghi ra file tạm rồi bỏ.
- ``Lookup`` (apply): tra bản dịch theo **chính chuỗi gốc** (bỏ khoảng trắng đầu/cuối làm khóa).
"""

from __future__ import annotations


class Collector:
    """Thu thập các chuỗi cần dịch theo thứ tự gặp, không trùng lặp."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self._seen: set[str] = set()

    def __call__(self, text: str) -> str:
        key = text.strip()
        if key and key not in self._seen:
            self._seen.add(key)
            self.texts.append(key)
        return text


class Lookup:
    """Thay chuỗi bằng bản dịch; chuỗi không có bản dịch giữ nguyên và được ghi nhận."""

    def __init__(self, translations: dict[str, str]) -> None:
        self._translations = translations
        self.missing: set[str] = set()

    def __call__(self, text: str) -> str:
        key = text.strip()
        if not key:
            return text
        translated = self._translations.get(key)
        if translated is None:
            self.missing.add(key)
            return text
        # Giữ khoảng trắng đầu/cuối của chuỗi gốc (vd khoảng trắng giữa hai run)
        lead = text[: len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        return f"{lead}{translated.strip()}{trail}"
