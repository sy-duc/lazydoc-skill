"""Giải mã file văn bản không rõ encoding (phổ biến ở Việt Nam / Nhật Bản)."""

from __future__ import annotations

import re
import unicodedata

# Chữ Nhật (kana, kanji) và dấu câu toàn độ rộng
_JAPANESE_RE = re.compile("[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef]")


def decode_text(raw: bytes) -> tuple[str, str]:
    """Giải mã bytes của file văn bản, đoán encoding phổ biến ở VN/JP.

    Thứ tự: BOM (UTF-8/UTF-16) → UTF-8 → Shift-JIS (cp932, chỉ khi phần lớn ký tự đọc ra là chữ
    Nhật) → Windows tiếng Việt (cp1258) → latin-1 (không bao giờ lỗi).

    Returns:
        (nội dung, tên encoding).
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        text = raw.decode("cp932")
        non_ascii = [ch for ch in text if ord(ch) > 127]
        if non_ascii and sum(1 for ch in non_ascii if _JAPANESE_RE.match(ch)) / len(non_ascii) > 0.8:
            return text, "cp932"
    except UnicodeDecodeError:
        pass
    try:
        # cp1258 lưu dấu thanh tiếng Việt dạng ký tự dấu rời (o + ́) → chuẩn hóa NFC thành chữ dựng
        # sẵn (ố), nếu không tìm kiếm/grep "Số" sẽ không khớp dù hiển thị giống nhau
        return unicodedata.normalize("NFC", raw.decode("cp1258")), "cp1258"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"
