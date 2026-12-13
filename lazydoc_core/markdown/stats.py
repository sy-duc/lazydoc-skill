"""Ước lượng số token của văn bản mà không cần tokenizer (không dùng tiktoken)."""

from __future__ import annotations

import math
import re

# Chữ Nhật/Trung/Hàn và dấu câu toàn độ rộng: ~1 token mỗi ký tự
_CJK_RE = re.compile(
    "[　-〿぀-ゟ゠-ヿ㐀-䶿一-鿿"
    "가-힯＀-￯]"
)

# Số ký tự trung bình cho mỗi token, đo sơ bộ: ASCII (tiếng Anh, số, markdown) ~4;
# ký tự Latin có dấu (tiếng Việt) bị tách vụn hơn nhiều, ~1.5
_ASCII_CHARS_PER_TOKEN = 4.0
_ACCENTED_CHARS_PER_TOKEN = 1.5


def estimate_tokens(text: str) -> int:
    """Ước lượng thô số token — đủ để quyết định đọc cả file hay chia nhỏ, không dùng tính tiền.

    Args:
        text: Văn bản cần ước lượng.

    Returns:
        Số token ước lượng (làm tròn lên).
    """
    cjk = len(_CJK_RE.findall(text))
    ascii_count = sum(1 for ch in text if ord(ch) < 128)
    other = len(text) - cjk - ascii_count
    return math.ceil(
        cjk + ascii_count / _ASCII_CHARS_PER_TOKEN + other / _ACCENTED_CHARS_PER_TOKEN
    )
