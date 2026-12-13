"""Đọc PDF thành ``model.Document`` bằng PyMuPDF — phân loại trang, dựng cấu trúc từ lớp chữ.

Mỗi trang được phân loại (design mục 6.3):
- ``text``: có lớp chữ đọc được → dựng heading (theo cỡ chữ/in đậm), đoạn, danh sách, bảng, ảnh.
- ``scan``: gần như không có chữ, ảnh phủ phần lớn trang → cần đọc bằng ảnh.
- ``garbled``: có lớp chữ nhưng là "rác" (ký tự lỗi, font tiếng Việt cũ TCVN3/VNI) → cần đọc bằng ảnh.
Trang cần đọc bằng ảnh được render thành PNG; Claude đọc ảnh và chép chữ (``ReadOptions.ocr_texts``),
``.md`` giữ cả chữ chép lẫn ảnh gốc. Danh sách nằm trong front matter (``ocr_pages``).

Tài liệu viết thành một mạch liên tục (không tách section theo trang) để heading không bị ngắt;
mỗi trang có mốc ``<!-- trang N -->``.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from lazydoc_core.model import (
    IMAGE_ROLE_FIGURE,
    Block,
    Comment,
    Document,
    Heading,
    Image,
    ListItem,
    Paragraph,
    Section,
    ShapeText,
    Table,
    TextRun,
)
from lazydoc_core.readers.base import (
    OCR_IMAGE_LONG_EDGE,
    AssetStore,
    PasswordRequiredError,
    ReadOptions,
    ReadResult,
)
from lazydoc_core.readers.layout import column_order, find_gutter
from lazydoc_core.readers.ocr import STATUS_DONE, STATUS_PENDING, ocr_page_blocks, ocr_warnings

# --- Ngưỡng phân loại / nhận dạng ---
_MIN_TEXT_CHARS = 25  # trang ít hơn số ký tự này coi như không có lớp chữ
_SCAN_IMAGE_COVERAGE = 0.5  # ảnh phủ ≥ 50% trang
_BACKGROUND_IMAGE_COVERAGE = 0.85  # ảnh nền (vd trang scan đã có lớp chữ OCR) — không xuất
# Ảnh nền + lớp chữ chỉ phủ < 10% trang (vài dòng: chữ ký số, số trang đóng dấu thêm) → nội dung thật
# nằm trong ảnh, phải đọc bằng ảnh. Lớp chữ OCR của bản scan phủ đầy trang hơn nhiều.
_THIN_TEXT_AREA_RATIO = 0.1
# Trang không có lớp chữ nhưng có ≥ ngần này nét vẽ → chữ đã bị chuyển thành đường vẽ (PDF xuất từ
# Canva/Illustrator...) hoặc hình vẽ dày đặc → đọc bằng ảnh. Biểu đồ thường ít nét hơn và có nhãn chữ.
_OUTLINED_TEXT_MIN_PATHS = 200
_GARBLED_RATIO = 0.08  # tỉ lệ ký tự lỗi (U+FFFD, vùng riêng) trên tổng ký tự
_LEGACY_STRONG_RATIO = 0.05  # ký hiệu đặc trưng font TCVN3 (§ ® ¸ µ ¶...)
_LEGACY_BROAD_RATIO = 0.12  # chữ Latin-1 không thuộc tiếng Việt (bắt VNI; tiếng Đức thật ~2-7%)
_HEADER_FOOTER_ZONE = 0.1  # 10% trên/dưới trang
_HEADING_SIZE_RATIO = 1.15  # cỡ chữ ≥ 115% chữ thường → heading
_HEADING_MAX_CHARS = 200
_MIN_IMAGE_SIDE = 30  # pt — bỏ icon, đường kẻ dạng ảnh
_FIGURE_MIN_AREA_RATIO = 0.015  # vùng hình vẽ vector ≥ 1.5% trang → render thành ảnh
_FIGURE_MERGE_GAP = 15  # pt — gộp các cụm hình vẽ gần nhau (khối SmartArt, mũi tên...)
_FIGURE_DPI = 150
_LIST_INDENT_STEP = 18  # pt — mỗi bậc thụt lề của danh sách
_BOLD_FLAG = 16
_ITALIC_FLAG = 2

# Ký hiệu bullet, gồm cả ký tự vùng riêng (PUA) của font Symbol/Wingdings mà Word hay xuất ra PDF
_PUA_BULLETS = {"": "•", "": "▪", "": "❖", "": "➢", "": "✓",
                "": "■", "": "◦", "": "➢", "": "□"}
_BULLET_CHARS = set("•·◦▪▫■□●○‣⁃∙➢➤►✓✔❖–-*") | set(_PUA_BULLETS.values())
_ORDERED_RE = re.compile(r"^(\(?\d{1,3}[.)]|[a-zA-Z][.)]|[ivxIVX]{1,4}[.)])\s+")
# Văn bản dùng font tiếng Việt cũ bị giải mã thành Latin-1, vd TCVN3 "Céng hßa x· héi chñ nghÜa",
# VNI "Coäng hoøa xaõ hoäi". Ký hiệu đặc trưng của TCVN3 gần như không xuất hiện trong văn bản thường:
_LEGACY_STRONG_CHARS = set("¸µ¶·¹¨©ª«¬­®§¤¥¦£¢¡¾»¼½ÆÇÌÎÏ×ØÞ÷þ")
# Mọi chữ Latin-1 không thuộc bảng chữ tiếng Việt (bắt cả VNI, vốn dùng chữ có dấu của Tây Âu)
_LEGACY_BROAD_CHARS = (
    {chr(c) for c in range(0xA1, 0x100)}
    - set("àáâãèéêìíòóôõùúýÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝ")
    - set("°±×÷")
)
_STANDALONE_BULLET_RE = re.compile(r"(?:(?<=\s)|^)[•·◦▪](?=\s)")
_MATH_ALNUM = (0x1D400, 0x1D7FF)
_LIGATURES = set("ﬀﬁﬂﬃﬄﬅﬆ")


def normalize_text(text: str) -> str:
    """Chuẩn hóa chữ lấy từ PDF: bullet PUA → ký tự thường, chữ toán học (𝑥) → x, ligature → chữ
    rời, bỏ soft hyphen, khoảng trắng không ngắt → khoảng trắng."""
    out = []
    for ch in text:
        if ch in _PUA_BULLETS:
            out.append(_PUA_BULLETS[ch])
        elif _MATH_ALNUM[0] <= ord(ch) <= _MATH_ALNUM[1] or ch in _LIGATURES:
            out.append(unicodedata.normalize("NFKC", ch))
        elif ch == "­":
            continue
        elif ch in (" ", " ", " "):
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def looks_garbled(text: str) -> bool:
    """Lớp chữ PDF có phải "rác" không: nhiều ký tự lỗi/vùng riêng, hoặc dấu hiệu font tiếng Việt cũ.

    Args:
        text: Chữ lấy từ một trang.

    Returns:
        True nếu nên OCR thay vì dùng lớp chữ.
    """
    # Ký hiệu bullet đứng riêng (vd "· mục") không phải dấu hiệu lỗi font; trong TCVN3 "·" dính chữ ("x·")
    text = _STANDALONE_BULLET_RE.sub(" ", text)
    chars = [ch for ch in text if not ch.isspace()]
    if not chars:
        return False
    total = len(chars)
    broken = sum(1 for ch in chars if ch == "�" or (0xE000 <= ord(ch) <= 0xF8FF and ch not in _PUA_BULLETS))
    strong = sum(1 for ch in chars if ch in _LEGACY_STRONG_CHARS)
    broad = sum(1 for ch in chars if ch in _LEGACY_BROAD_CHARS)
    return (
        broken / total >= _GARBLED_RATIO
        or strong / total >= _LEGACY_STRONG_RATIO
        or broad / total >= _LEGACY_BROAD_RATIO
    )


@dataclass
class _PageInfo:
    number: int
    kind: str  # text | scan | garbled
    reason: str = ""
    lines: list[tuple[str, float, float]] = field(default_factory=list)  # (chữ, y0, y1) để tìm header/footer


class PdfReader:
    """Reader cho file PDF."""

    extensions = (".pdf",)

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc PDF.

        Args:
            path: Đường dẫn file.
            assets: Nơi ghi ảnh xuất ra.
            options: Tùy chọn đọc (mật khẩu).

        Raises:
            PasswordRequiredError: PDF cần mật khẩu mà không có hoặc sai.
        """
        return _PdfParser(path, assets, options or ReadOptions()).parse()


class _PdfParser:
    def __init__(self, path: Path, assets: AssetStore, options: ReadOptions) -> None:
        import pymupdf  # import trễ: chỉ có trong venv của skill

        # PyMuPDF in thông báo gợi ý bằng print() ra stdout — tắt để không làm hỏng JSON output
        pymupdf.set_messages(pylogging=True)
        if hasattr(pymupdf, "no_recommend_layout"):
            pymupdf.no_recommend_layout()
        self._pymupdf = pymupdf
        self._path = path
        self._assets = assets
        self._doc = pymupdf.open(str(path))
        self._warnings: list[str] = []
        self._ocr_texts = options.ocr_texts
        if self._doc.needs_pass:
            if not options.password:
                raise PasswordRequiredError("PDF cần mật khẩu để mở — cung cấp bằng --password.")
            if not self._doc.authenticate(options.password):
                raise PasswordRequiredError("Mật khẩu PDF không đúng.")

    def parse(self) -> ReadResult:
        doc = self._doc
        infos = [self._classify(page) for page in doc]
        repeated = self._repeated_lines(infos)
        # Bảng và hình vẽ xác định trước để loại chữ bên trong chúng khỏi thống kê cỡ chữ
        # (vd chữ 34pt trong SmartArt không được biến cỡ đó thành heading cấp 1)
        regions: dict[int, tuple[list, list]] = {}
        for page, info in zip(doc, infos):
            if info.kind == "text":
                tables = self._tables(page)
                regions[page.number] = (tables, self._figures(page, [rect for rect, _ in tables]))
        body_size, heading_sizes = self._font_sizes(infos, regions)

        blocks: list[Block] = []
        ocr_pages: list[dict[str, object]] = []
        empty_pages: list[int] = []
        for page, info in zip(doc, infos):
            if info.kind != "text":
                image_link = self._render_page(page)
                text = self._ocr_texts.get(info.number)
                ocr_pages.append({
                    "page": info.number,
                    "reason": info.reason,
                    "image": image_link,
                    "status": STATUS_DONE if text and text.strip() else STATUS_PENDING,
                })
                blocks.extend(ocr_page_blocks(info.number, info.reason, image_link, text))
                continue
            blocks.append(Comment(f"trang {info.number}"))
            tables, figures = regions[page.number]
            page_blocks = self._page_blocks(page, repeated, body_size, heading_sizes, tables, figures)
            if not page_blocks:
                empty_pages.append(info.number)
            blocks.extend(page_blocks or [Comment("trang trống")])

        metadata: dict[str, object] = {"pages": doc.page_count, "images": self._assets.count}
        title = (doc.metadata or {}).get("title", "").strip()
        if title:
            metadata["doc_title"] = title
        if ocr_pages:
            metadata["ocr_pages"] = ocr_pages
            self._warnings.extend(ocr_warnings(ocr_pages))
        if empty_pages:
            self._warnings.append(
                f"Có {len(empty_pages)} trang không có nội dung đọc được (trang trống, hoặc chỉ có header/footer "
                f"/ đường kẻ): trang {', '.join(map(str, empty_pages))}"
            )
        if not doc.permissions & self._pymupdf.PDF_PERM_COPY:
            metadata["copy_restricted"] = True
            self._warnings.append(
                "PDF bị chủ sở hữu hạn chế sao chép nội dung — cần xác nhận người dùng có quyền sử dụng nội dung"
            )
        document = Document(
            title=self._path.name,
            source_name=self._path.name,
            source_format="pdf",
            sections=[Section(blocks=blocks)],
            metadata=metadata,
        )
        doc.close()
        return ReadResult(document, self._warnings)

    # --- Phân loại trang ---

    def _classify(self, page) -> _PageInfo:
        info = _PageInfo(number=page.number + 1, kind="text")
        text = page.get_text("text")
        char_count = sum(1 for ch in text if not ch.isspace())
        coverage = self._image_coverage(page)
        if char_count < _MIN_TEXT_CHARS and coverage >= _SCAN_IMAGE_COVERAGE:
            info.kind, info.reason = "scan", "trang ảnh/scan"
            return info
        if char_count < _MIN_TEXT_CHARS and len(page.get_drawings()) >= _OUTLINED_TEXT_MIN_PATHS:
            info.kind, info.reason = "scan", "không có lớp chữ, nội dung là nét vẽ"
            return info
        if char_count >= _MIN_TEXT_CHARS and looks_garbled(text):
            info.kind, info.reason = "garbled", "lớp chữ lỗi font"
            return info
        height = page.rect.height
        text_area = 0.0
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                line_text = normalize_text("".join(span["text"] for span in line["spans"])).strip()
                if line_text:
                    info.lines.append((line_text, line["bbox"][1] / height, line["bbox"][3] / height))
                    rect = self._pymupdf.Rect(line["bbox"]) & page.rect
                    text_area += 0.0 if rect.is_empty else rect.width * rect.height
        page_area = page.rect.width * page.rect.height
        if coverage >= _BACKGROUND_IMAGE_COVERAGE and page_area and text_area / page_area < _THIN_TEXT_AREA_RATIO:
            # Ảnh nền phủ cả trang sẽ bị bỏ khi dựng trang có chữ → nếu lớp chữ mỏng thì mất hết nội dung
            info.kind, info.reason = "scan", "trang scan, lớp chữ chỉ vài dòng như chữ ký số"
            info.lines = []
        return info

    def _render_page(self, page) -> str:
        """Render cả trang thành PNG (cạnh dài ``OCR_IMAGE_LONG_EDGE`` px) để Claude đọc; trả về link."""
        longest = max(page.rect.width, page.rect.height) or 1.0
        zoom = OCR_IMAGE_LONG_EDGE / longest
        pixmap = page.get_pixmap(matrix=self._pymupdf.Matrix(zoom, zoom))
        return self._assets.add(pixmap.tobytes("png"), ".png", stem=f"page{page.number + 1:03d}-scan")

    @staticmethod
    def _image_coverage(page) -> float:
        area = page.rect.width * page.rect.height
        if not area:
            return 0.0
        covered = 0.0
        for image in page.get_image_info():
            rect = page.rect & image["bbox"]
            if not rect.is_empty:
                covered += rect.width * rect.height
        return min(covered / area, 1.0)

    @staticmethod
    def _repeated_lines(infos: list[_PageInfo]) -> set[str]:
        """Header/footer: dòng lặp lại (bỏ qua khác biệt số, vd số trang) ở vùng trên/dưới của ≥ 50%
        số trang có chữ, tối thiểu 2 trang."""
        text_pages = [i for i in infos if i.kind == "text"]
        if len(text_pages) < 2:
            return set()
        counter: Counter[str] = Counter()
        for info in text_pages:
            keys = {
                _repeat_key(text, zone) for text, y0, y1 in info.lines if (zone := _zone(y0, y1))
            }
            counter.update(keys)
        threshold = max(2, (len(text_pages) + 1) // 2)
        return {key for key, count in counter.items() if count >= threshold}

    def _font_sizes(self, infos: list[_PageInfo], regions: dict[int, tuple[list, list]]) -> tuple[float, list[float]]:
        """(cỡ chữ thường = trung vị theo số ký tự, danh sách cỡ chữ heading giảm dần).

        Bỏ qua chữ nằm trong bảng và hình vẽ.
        """
        size_chars: Counter[float] = Counter()
        for page, info in zip(self._doc, infos):
            if info.kind != "text":
                continue
            tables, figures = regions.get(page.number, ([], []))
            excluded = [rect for rect, _ in tables] + [rect for rect, _ in figures]
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        text = span["text"].strip()
                        x0, y0, x1, y1 = span["bbox"]
                        center = self._pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
                        if text and not any(center in rect for rect in excluded):
                            size_chars[round(span["size"] * 2) / 2] += len(text)
        if not size_chars:
            return 12.0, []
        total = sum(size_chars.values())
        running = 0
        body = 12.0
        for size in sorted(size_chars):
            running += size_chars[size]
            if running >= total / 2:
                body = size
                break
        candidates = {size for size in size_chars if size >= body * _HEADING_SIZE_RATIO}
        return body, sorted(candidates, reverse=True)[:3]

    # --- Dựng nội dung một trang ---

    def _page_blocks(
        self, page, repeated: set[str], body_size: float, heading_sizes: list[float], tables: list, figures: list,
    ) -> list[Block]:
        height = page.rect.height or 1.0
        links = [(link["from"], link["uri"]) for link in page.get_links() if link.get("uri")]
        table_rects = [rect for rect, _ in tables]
        figure_rects = [rect for rect, _ in figures]
        figure_texts: dict[int, list[str]] = {i: [] for i in range(len(figures))}

        items: list[tuple[tuple[float, float, float, float], Block]] = []
        for rect, table in tables:
            items.append((tuple(rect), table))

        text_groups: list[list[dict]] = []
        for block in page.get_text("dict", sort=True)["blocks"]:
            if block["type"] != 0:
                continue
            rect = self._pymupdf.Rect(block["bbox"])
            center = (rect.tl + rect.br) / 2
            if any(center in r for r in table_rects):
                continue
            figure_index = next((i for i, r in enumerate(figure_rects) if center in r), None)
            lines = [line for line in block["lines"] if not self._is_repeated(line, height, repeated)]
            if not lines:
                continue
            if figure_index is not None:
                figure_texts[figure_index] += [
                    normalize_text("".join(s["text"] for s in line["spans"])).strip() for line in lines
                ]
                continue
            text_groups.append(lines)

        # PyMuPDF có thể gộp dòng cột trái và cột phải cùng tung độ vào một khối → tách theo đường
        # phân cột trước khi dựng đoạn, nếu không hai cột bị trộn vào nhau
        gutter = find_gutter([tuple(line["bbox"]) for lines in text_groups for line in lines], page.rect.width)
        for lines in text_groups:
            for group in _split_by_gutter(lines, gutter):
                box = self._pymupdf.Rect(group[0]["bbox"])
                for line in group[1:]:
                    box |= line["bbox"]
                items.extend(self._text_blocks(group, box, links, body_size, heading_sizes))

        for index, (rect, image_block) in enumerate(figures):
            items.append((tuple(rect), image_block))
            texts = [t for t in figure_texts[index] if t]
            if texts:
                below = (rect.x0, rect.y1 - 0.1, rect.x1, rect.y1)  # ngay sau ảnh hình vẽ
                items.append((below, ShapeText(texts, label="Chữ trong hình")))

        for rect, image in self._images(page, figure_rects):
            items.append((tuple(rect), image))

        return column_order(items, page.rect.width)

    @staticmethod
    def _is_repeated(line: dict, height: float, repeated: set[str]) -> bool:
        """Dòng rỗng hoặc là header/footer lặp lại."""
        text = normalize_text("".join(s["text"] for s in line["spans"])).strip()
        if not text:
            return True
        zone = _zone(line["bbox"][1] / height, line["bbox"][3] / height)
        return zone is not None and _repeat_key(text, zone) in repeated

    def _text_blocks(self, lines: list[dict], rect, links, body_size: float, heading_sizes: list[float]):
        """Chuyển các dòng của một khối chữ thành heading / danh sách / đoạn văn (xét từng dòng)."""
        texts = [normalize_text("".join(s["text"] for s in line["spans"])).strip() for line in lines]
        box = tuple(rect)

        results: list[tuple[tuple, Block]] = []
        paragraph: list[TextRun] = []
        list_item: ListItem | None = None
        list_x = 0.0
        left_margin = min(line["bbox"][0] for line in lines)
        heading: Heading | None = None
        heading_size = 0.0

        def flush_paragraph() -> None:
            if paragraph:
                results.append((box, Paragraph(list(paragraph))))
                paragraph.clear()

        for line, text in zip(lines, texts):
            runs = self._line_runs(line, links)
            if not runs:
                continue
            spans = [s for s in line["spans"] if s["text"].strip()]
            size = max(round(s["size"] * 2) / 2 for s in spans)
            is_bold_line = all(s["flags"] & _BOLD_FLAG for s in spans)
            if size in heading_sizes and len(text) <= _HEADING_MAX_CHARS:
                flush_paragraph()
                list_item = None
                if heading is not None and size == heading_size:
                    heading.text = f"{heading.text} {text}"  # heading dài xuống dòng
                else:
                    heading = Heading(text, heading_sizes.index(size) + 1)
                    heading_size = size
                    results.append((box, heading))
                continue
            heading = None
            if (len(lines) == 1 and is_bold_line and len(text) <= 120 and size >= body_size
                    and not text.endswith((".", ":", ";", ",")) and text[0] not in _BULLET_CHARS):
                results.append((box, Heading(text, min(len(heading_sizes) + 1, 4))))
                continue
            first = text[0]
            ordered_match = _ORDERED_RE.match(text)
            if first in _BULLET_CHARS and len(text) > 1 and (text[1].isspace() or first not in "-*–"):
                flush_paragraph()
                level = max(int((line["bbox"][0] - left_margin) // _LIST_INDENT_STEP), 0)
                list_item = ListItem(_strip_prefix(runs, 1), level=level, ordered=False)
                list_x = line["bbox"][0]
                results.append((box, list_item))
                continue
            if ordered_match:
                flush_paragraph()
                level = max(int((line["bbox"][0] - left_margin) // _LIST_INDENT_STEP), 0)
                # Giữ nhãn gốc ("4.", "a)", "II.") — đánh lại từ 1 sẽ sai tham chiếu kiểu "khoản 4"
                list_item = ListItem(
                    _strip_prefix(runs, len(ordered_match.group(0))), level=level, ordered=True,
                    label=ordered_match.group(1),
                )
                list_x = line["bbox"][0]
                results.append((box, list_item))
                continue
            if list_item is not None and line["bbox"][0] > list_x + 2:
                _append_line(list_item.runs, runs)  # dòng tiếp của mục danh sách
                continue
            list_item = None
            _append_line(paragraph, runs)
        flush_paragraph()
        return results

    @staticmethod
    def _line_runs(line: dict, links) -> list[TextRun]:
        runs = []
        for span in line["spans"]:
            text = normalize_text(span["text"])
            if not text:
                continue
            x0, y0, x1, y1 = span["bbox"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            link = next((uri for r, uri in links if r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1), None)
            runs.append(TextRun(
                text, bold=bool(span["flags"] & _BOLD_FLAG), italic=bool(span["flags"] & _ITALIC_FLAG), link=link,
            ))
        # Bỏ khoảng trắng đầu/cuối dòng
        if runs:
            runs[0] = TextRun(runs[0].text.lstrip(), runs[0].bold, runs[0].italic, runs[0].link)
            runs[-1] = TextRun(runs[-1].text.rstrip(), runs[-1].bold, runs[-1].italic, runs[-1].link)
        return [r for r in runs if r.text]

    # --- Bảng, hình vẽ, ảnh ---

    def _tables(self, page) -> list[tuple[object, Table]]:
        result = []
        try:
            found = page.find_tables()
        except Exception:  # noqa: BLE001 — nhận diện bảng lỗi thì coi như không có bảng
            return result
        for table in found.tables:
            rows = [[normalize_text(cell or "").strip() for cell in row] for row in table.extract()]
            rows = [row for row in rows if any(row)]
            if len(rows) < 1 or max(len(r) for r in rows) < 2:
                continue
            has_header = len(rows) > 1 and all(rows[0])
            result.append((self._pymupdf.Rect(table.bbox), Table(rows=rows, has_header=has_header)))
        return result

    def _figures(self, page, table_rects) -> list[tuple[object, Image]]:
        """Vùng hình vẽ vector (biểu đồ, sơ đồ) → render thành ảnh."""
        try:
            clusters = [self._pymupdf.Rect(r) for r in page.cluster_drawings()]
        except Exception:  # noqa: BLE001
            return []
        # Gộp lặp đến khi ổn định: khối A — mũi tên — khối B phải thành một hình dù A và B cách xa
        merged = list(clusters)
        changed = True
        while changed:
            changed = False
            for i in range(len(merged)):
                grown = merged[i] + (-_FIGURE_MERGE_GAP, -_FIGURE_MERGE_GAP, _FIGURE_MERGE_GAP, _FIGURE_MERGE_GAP)
                for j in range(i + 1, len(merged)):
                    if grown.intersects(merged[j]):
                        merged[i] = merged[i] | merged[j]
                        del merged[j]
                        changed = True
                        break
                if changed:
                    break
        merged.sort(key=lambda r: (r.y0, r.x0))
        page_area = page.rect.width * page.rect.height
        figures = []
        for rect in merged:
            rect = rect & page.rect
            if rect.is_empty or rect.width < 5 or rect.height < 5:
                continue
            area_ratio = rect.width * rect.height / page_area
            if area_ratio < _FIGURE_MIN_AREA_RATIO or area_ratio > 0.9:
                continue
            if any(rect.intersects(t) for t in table_rects):
                continue
            pixmap = page.get_pixmap(clip=rect, dpi=_FIGURE_DPI)
            link = self._assets.add(pixmap.tobytes("png"), ".png", stem=f"page{page.number + 1:03d}-figure")
            figures.append((rect, Image(link, f"Hình vẽ trang {page.number + 1}", role=IMAGE_ROLE_FIGURE)))
        return figures

    def _images(self, page, figure_rects) -> list[tuple[tuple, Image]]:
        page_area = page.rect.width * page.rect.height
        result = []
        for info in page.get_image_info(xrefs=True):
            rect = self._pymupdf.Rect(info["bbox"]) & page.rect
            xref = info.get("xref", 0)
            if rect.is_empty or rect.width < _MIN_IMAGE_SIDE or rect.height < _MIN_IMAGE_SIDE or not xref:
                continue
            if rect.width * rect.height / page_area >= _BACKGROUND_IMAGE_COVERAGE:
                continue  # ảnh nền cả trang (vd bản scan đã có lớp chữ OCR)
            center = (rect.tl + rect.br) / 2
            if any(center in f for f in figure_rects):
                continue
            data, ext = self._image_bytes(xref)
            if data is None:
                continue
            link = self._assets.add(data, ext, key=f"xref-{xref}")
            result.append((tuple(rect), Image(link, "")))
        return result

    def _image_bytes(self, xref: int) -> tuple[bytes | None, str]:
        try:
            extracted = self._doc.extract_image(xref)
        except Exception:  # noqa: BLE001
            extracted = None
        if extracted and extracted.get("ext") in ("png", "jpeg", "jpg", "gif", "bmp"):
            ext = extracted["ext"]
            return extracted["image"], ".jpg" if ext == "jpeg" else f".{ext}"
        try:
            pixmap = self._pymupdf.Pixmap(self._doc, xref)
            if pixmap.n - pixmap.alpha >= 4:  # CMYK → RGB
                pixmap = self._pymupdf.Pixmap(self._pymupdf.csRGB, pixmap)
            return pixmap.tobytes("png"), ".png"
        except Exception:  # noqa: BLE001
            self._warnings.append("Có ảnh định dạng không xuất được")
            return None, ""


def _split_by_gutter(lines: list[dict], gutter: float | None) -> list[list[dict]]:
    """Tách các dòng của một khối thành nhóm cắt ngang / cột trái / cột phải (giữ thứ tự dòng)."""
    if gutter is None:
        return [lines]
    spanning = [ln for ln in lines if ln["bbox"][0] < gutter < ln["bbox"][2]]
    left = [ln for ln in lines if ln["bbox"][2] <= gutter]
    right = [ln for ln in lines if ln["bbox"][0] >= gutter]
    return [group for group in (spanning, left, right) if group]


def _zone(y0: float, y1: float) -> str | None:
    """Vùng header (``top``) / footer (``bottom``) theo tọa độ tương đối; None nếu ở giữa trang."""
    if y1 <= _HEADER_FOOTER_ZONE:
        return "top"
    if y0 >= 1 - _HEADER_FOOTER_ZONE:
        return "bottom"
    return None


def _repeat_key(text: str, zone: str) -> str:
    """Khóa so khớp header/footer: vùng + chữ đã bỏ số (số trang khác nhau giữa các trang)."""
    normalized = re.sub(r"\d+", "#", " ".join(text.split())).lower()
    return f"{zone}:{normalized}"


def _strip_prefix(runs: list[TextRun], length: int) -> list[TextRun]:
    """Bỏ ``length`` ký tự đầu (ký hiệu bullet/số thứ tự) khỏi danh sách run."""
    result = []
    remaining = length
    for run in runs:
        if remaining >= len(run.text):
            remaining -= len(run.text)
            continue
        text = run.text[remaining:] if remaining else run.text
        remaining = 0
        result.append(TextRun(text, run.bold, run.italic, run.link))
    if result:
        result[0] = TextRun(result[0].text.lstrip(), result[0].bold, result[0].italic, result[0].link)
    return [r for r in result if r.text]


def _append_line(target: list[TextRun], runs: list[TextRun]) -> None:
    """Nối một dòng vào đoạn: bỏ gạch nối cuối dòng khi từ bị ngắt, còn lại thêm khoảng trắng."""
    if target and runs:
        last = target[-1]
        if last.text.endswith("-") and runs[0].text[:1].islower():
            target[-1] = TextRun(last.text[:-1], last.bold, last.italic, last.link)
        else:
            target.append(TextRun(" "))
    target.extend(runs)
