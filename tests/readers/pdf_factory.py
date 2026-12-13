"""Sinh file PDF mẫu cho test bằng PyMuPDF (chỉ dùng font Base-14 → chữ Latin-1)."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from tests.readers.docx_factory import png_bytes

# Văn bản tiếng Việt font TCVN3 bị giải mã thành Latin-1 — "Cộng hòa xã hội chủ nghĩa Việt Nam..."
TCVN3_GARBLED = "Céng hßa x· héi chñ nghÜa ViÖt Nam - §éc lËp Tù do H¹nh phóc. Qu¶n lý nhµ n­íc vÒ ®Êt ®ai."


def _header_footer(page: pymupdf.Page, number: int) -> None:
    page.insert_text((72, 40), "ACME Corporation - Internal", fontsize=9)
    page.insert_text((72, 770), f"Page {number}", fontsize=9)


def build_text_pdf(path: Path) -> Path:
    """PDF 3 trang có lớp chữ: heading 2 cấp, đoạn có gạch nối, bullet, danh sách số, heading in
    đậm, link, bảng kẻ ô, ảnh, trang 2 cột, header/footer lặp lại."""
    doc = pymupdf.open()

    page = doc.new_page()
    _header_footer(page, 1)
    page.insert_text((72, 100), "Annual Report", fontsize=22)
    page.insert_text((72, 140), "Introduction", fontsize=16)
    page.insert_text((72, 170), "Revenue grew strongly this year thanks to better infor-", fontsize=11)
    page.insert_text((72, 184), "mation systems and new markets.", fontsize=11)
    page.insert_text((72, 220), "• First point", fontsize=11)
    page.insert_text((90, 234), "• Nested point", fontsize=11)
    page.insert_text((72, 248), "• Second point", fontsize=11)
    page.insert_text((72, 290), "1. Step one", fontsize=11)
    page.insert_text((72, 304), "2. Step two", fontsize=11)
    page.insert_text((72, 350), "Summary", fontsize=11, fontname="hebo")
    page.insert_text((72, 390), "Visit our website for details.", fontsize=11)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(70, 378, 250, 394),
                      "uri": "https://example.com/report"})

    # Bảng kẻ ô 3x2
    left, top, col_w, row_h = 72, 430, 150, 22
    rows = [["Region", "Revenue"], ["North", "1,200"], ["South", "900"]]
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            rect = pymupdf.Rect(left + c * col_w, top + r * row_h, left + (c + 1) * col_w, top + (r + 1) * row_h)
            page.draw_rect(rect, color=(0, 0, 0), width=0.8)
            page.insert_text((rect.x0 + 4, rect.y1 - 7), text, fontsize=10)
    page.insert_image(pymupdf.Rect(72, 540, 272, 640), stream=png_bytes("green", (200, 100)))

    page = doc.new_page()
    _header_footer(page, 2)
    page.insert_text((72, 100), "Details", fontsize=16)
    page.insert_text((72, 130), "The second page continues the report with more text.", fontsize=11)

    # Trang 3: hai cột, tiêu đề chạy ngang cả trang
    page = doc.new_page()
    _header_footer(page, 3)
    page.insert_text((72, 100), "Two Column Section Title Spanning The Whole Page Width", fontsize=16)
    for i in range(4):
        page.insert_text((72, 150 + i * 40), f"Left column paragraph {i + 1}.", fontsize=11)
        page.insert_text((330, 150 + i * 40), f"Right column paragraph {i + 1}.", fontsize=11)

    doc.set_metadata({"title": "Annual Report 2026"})
    doc.save(path)
    return path


def build_scan_pdf(path: Path) -> Path:
    """Trang 1 có chữ; trang 2 chỉ là ảnh phủ cả trang (bản scan); trang 3 chữ lỗi font TCVN3."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "This page has a normal text layer with enough characters.", fontsize=11)
    page = doc.new_page()
    page.insert_image(page.rect, stream=png_bytes("white", (612, 792)))
    page = doc.new_page()
    for i in range(5):
        page.insert_text((72, 100 + i * 20), TCVN3_GARBLED, fontsize=10)
    doc.save(path)
    return path


def build_encrypted_pdf(path: Path, user_password: str) -> Path:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "Secret content behind a password.", fontsize=11)
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-pass", user_pw=user_password)
    return path


def build_copy_restricted_pdf(path: Path) -> Path:
    """Mở không cần mật khẩu nhưng chủ sở hữu cấm sao chép nội dung."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "Readable but copying is not permitted by the owner.", fontsize=11)
    permissions = int(pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_ACCESSIBILITY)
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-pass", user_pw="",
             permissions=permissions)
    return path
