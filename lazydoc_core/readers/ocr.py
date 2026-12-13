"""Khối nội dung cho trang chỉ đọc được bằng ảnh (PDF scan/lỗi font, file ảnh).

Chữ do **chính Claude** đọc ảnh và chép lại (không dùng công cụ OCR ngoài). Trong ``.md`` luôn có
ảnh gốc của trang ngay sau phần chữ chép, để đối chiếu khi Claude đọc sai.
"""

from __future__ import annotations

from lazydoc_core.model import IMAGE_ROLE_PAGE, Block, Comment, Image, RawMarkdown

STATUS_DONE = "done"
STATUS_PENDING = "pending"


def ocr_page_blocks(number: int, reason: str, image_link: str, text: str | None) -> list[Block]:
    """Khối markdown của một trang cần đọc ảnh.

    Args:
        number: Số trang (từ 1).
        reason: Lý do cần đọc ảnh (vd "trang ảnh/scan").
        image_link: Link tương đối tới ảnh trang.
        text: Chữ Claude đã chép (markdown); None nếu chưa chép.

    Returns:
        [mốc trang, chữ đã chép (nếu có), ảnh gốc].
    """
    if text and text.strip():
        return [
            Comment(f"trang {number}: chữ do Claude chép từ ảnh ({reason}) — đối chiếu ảnh gốc bên dưới"),
            RawMarkdown(text.strip()),
            Image(image_link, f"Trang {number} — ảnh gốc", role=IMAGE_ROLE_PAGE),
        ]
    return [
        Comment(f"trang {number}: chưa chép chữ từ ảnh ({reason})"),
        Image(image_link, f"Trang {number} — ảnh gốc", role=IMAGE_ROLE_PAGE),
    ]


def ocr_warnings(entries: list[dict[str, object]]) -> list[str]:
    """Cảnh báo tóm tắt trạng thái các trang đọc bằng ảnh."""
    pending = [str(e["page"]) for e in entries if e["status"] == STATUS_PENDING]
    done = [str(e["page"]) for e in entries if e["status"] == STATUS_DONE]
    warnings = []
    if pending:
        warnings.append(f"Có {len(pending)} trang chỉ đọc được bằng ảnh, chưa chép chữ: trang {', '.join(pending)}")
    if done:
        warnings.append(
            f"{len(done)} trang có chữ do Claude chép từ ảnh (trang {', '.join(done)}) — có thể sai sót, "
            "ảnh gốc được giữ để đối chiếu"
        )
    return warnings
