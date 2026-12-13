"""Mô hình tài liệu có thứ tự — đầu ra chung của mọi bộ đọc định dạng, đầu vào của renderer markdown.

Khác ``ExtractedContent`` của tool cũ (dict phẳng theo section, bảng tách riêng), mô hình này giữ
**thứ tự** các khối nội dung (đoạn, bảng, ảnh...) để dựng lại cấu trúc tài liệu trong ``.md``.

Cấu trúc: ``Document`` → ``Section`` (sheet / slide / trang / thân văn bản) → danh sách ``Block``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

# --- Inline ---


@dataclass
class TextRun:
    """Một đoạn chữ cùng định dạng trong đoạn văn.

    Attributes:
        text: Nội dung chữ; ``\\n`` là ngắt dòng mềm trong cùng đoạn.
        bold: In đậm.
        italic: In nghiêng.
        link: URL nếu đoạn chữ là hyperlink.
    """

    text: str
    bold: bool = False
    italic: bool = False
    link: str | None = None

    def same_format(self, other: TextRun) -> bool:
        """Hai run có cùng định dạng (để gộp liền nhau)."""
        return (self.bold, self.italic, self.link) == (other.bold, other.italic, other.link)


# --- Khối nội dung ---


@dataclass
class Heading:
    """Tiêu đề trong nội dung (vd Heading 1 của Word).

    Attributes:
        text: Nội dung tiêu đề.
        level: Cấp tiêu đề gốc, bắt đầu từ 1. Renderer tự dời cấp theo vị trí trong tài liệu.
    """

    text: str
    level: int = 1


@dataclass
class Paragraph:
    """Đoạn văn gồm nhiều run định dạng."""

    runs: list[TextRun] = field(default_factory=list)

    @classmethod
    def from_text(cls, text: str) -> Paragraph:
        """Tạo đoạn văn không định dạng từ chuỗi."""
        return cls([TextRun(text)])

    @property
    def plain_text(self) -> str:
        """Nội dung chữ thuần, bỏ định dạng."""
        return "".join(run.text for run in self.runs)


@dataclass
class ListItem:
    """Một mục danh sách. Các ``ListItem`` liên tiếp được render thành một danh sách.

    Attributes:
        runs: Nội dung mục.
        level: Cấp lồng, bắt đầu từ 0.
        ordered: Danh sách đánh số (True) hay gạch đầu dòng (False).
        label: Nhãn số thứ tự gốc (``3.``, ``a)``, ``Điều 5.``); None → renderer tự đánh số từ 1.
            Giữ nhãn gốc để tham chiếu kiểu "khoản 3" trong tài liệu vẫn khớp.
    """

    runs: list[TextRun] = field(default_factory=list)
    level: int = 0
    ordered: bool = False
    label: str | None = None


@dataclass
class CellRange:
    """Vùng ô (chỉ số từ 0, bao gồm cả hai đầu)."""

    min_row: int
    min_col: int
    max_row: int
    max_col: int

    def contains(self, row: int, col: int) -> bool:
        """Ô (row, col) có nằm trong vùng không."""
        return self.min_row <= row <= self.max_row and self.min_col <= col <= self.max_col


@dataclass
class Table:
    """Bảng dữ liệu.

    Attributes:
        rows: Lưới ô dạng chuỗi. Ô bị gộp chỉ cần giá trị ở ô góc trên-trái; renderer tự điền
            giá trị đó vào các ô còn lại của vùng gộp.
        merges: Danh sách vùng ô gộp.
        has_header: Hàng đầu là tiêu đề cột.
        column_labels: Nhãn cột dùng làm hàng tiêu đề khi ``has_header`` là False (vd A, B, C
            của Excel). None → hàng tiêu đề để trống.
        title: Tiêu đề/chú thích của bảng (nếu có).
        decimal_separator: Dấu thập phân của số trong ô (``.`` với giá trị Excel đã định dạng);
            None = không rõ (CSV, bảng Word/PDF) → thống kê tự nhận theo từng cột.
        omitted_rows: Hàng dữ liệu bị cắt khỏi markdown (giới hạn ``--max-rows``), đã điền ô gộp —
            không render, chỉ dùng để thống kê trên toàn bộ dữ liệu.
    """

    rows: list[list[str]] = field(default_factory=list)
    merges: list[CellRange] = field(default_factory=list)
    has_header: bool = True
    column_labels: list[str] | None = None
    title: str | None = None
    decimal_separator: str | None = None
    omitted_rows: list[list[str]] = field(default_factory=list)


IMAGE_ROLE_CONTENT = "content"  # ảnh nhúng trong tài liệu
IMAGE_ROLE_FIGURE = "figure"  # hình vẽ vector render thành ảnh (PDF)
IMAGE_ROLE_PAGE = "page"  # ảnh cả trang (scan) — đã có chữ chép, không cần mô tả thêm


@dataclass
class Image:
    """Ảnh đã được xuất ra file.

    Attributes:
        path: Đường dẫn tương đối từ file ``.md`` tới ảnh (dấu ``/``).
        alt: Mô tả ngắn cho ảnh.
        description: Mô tả nội dung ảnh do Claude viết (markdown); None nếu chưa có.
        role: Vai trò ảnh (``content``, ``figure``, ``page``) — quyết định ảnh có cần mô tả không.
    """

    path: str
    alt: str = ""
    description: str | None = None
    role: str = IMAGE_ROLE_CONTENT


@dataclass
class ChartSeries:
    """Một dãy số liệu của biểu đồ."""

    name: str
    values: list[str] = field(default_factory=list)


@dataclass
class ChartData:
    """Số liệu gốc của biểu đồ Office (đọc từ XML, không đoán từ ảnh).

    Attributes:
        chart_type: Loại biểu đồ (bar, line, pie...).
        title: Tiêu đề biểu đồ.
        categories: Nhãn trục danh mục.
        series: Các dãy số liệu, mỗi dãy có số giá trị bằng số danh mục.
        x_title: Tiêu đề trục X.
        y_title: Tiêu đề trục Y.
    """

    chart_type: str
    title: str = ""
    categories: list[str] = field(default_factory=list)
    series: list[ChartSeries] = field(default_factory=list)
    x_title: str = ""
    y_title: str = ""


@dataclass
class ShapeText:
    """Chữ trong shape/textbox theo thứ tự đọc, kèm quan hệ nối giữa các shape (connector).

    Attributes:
        texts: Chữ của từng shape.
        links: Các cạnh nối (chữ shape đầu, chữ shape cuối), vd từ mũi tên connector.
        levels: Cấp lồng của từng mục trong ``texts`` (SmartArt phân cấp); None = cùng một cấp.
        label: Nhãn khối (vd "SmartArt"); None = nhãn mặc định cho shape.
    """

    texts: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    levels: list[int] | None = None
    label: str | None = None


@dataclass
class Notes:
    """Khối ghi chú (vd speaker notes của slide), chứa các khối con."""

    blocks: list[Block] = field(default_factory=list)


@dataclass
class Comment:
    """Chú thích ẩn trong markdown (``<!-- ... -->``), vd đánh dấu trang lấy từ OCR."""

    text: str


@dataclass
class RawMarkdown:
    """Markdown đã dựng sẵn, chèn nguyên văn (vd nội dung Claude chép lại từ trang ảnh)."""

    text: str


@dataclass
class Footnotes:
    """Nội dung chú thích cuối trang, render dạng ``[^id]: nội dung``.

    Tham chiếu tương ứng nằm trong đoạn văn dưới dạng chữ ``[^id]``.

    Attributes:
        items: Các cặp (id, nội dung) theo thứ tự.
    """

    items: list[tuple[str, str]] = field(default_factory=list)


Block = Union[
    Heading, Paragraph, ListItem, Table, Image, ChartData, ShapeText, Notes, Comment, RawMarkdown,
    Footnotes,
]


# --- Cấu trúc tài liệu ---


@dataclass
class Section:
    """Một phần lớn của tài liệu: sheet, slide, trang PDF hoặc thân văn bản Word.

    Attributes:
        title: Tiêu đề phần; None → không in tiêu đề (vd thân văn bản Word).
        blocks: Các khối nội dung theo thứ tự.
        kind: Loại phần (``body``, ``sheet``, ``slide``, ``page``).
    """

    title: str | None = None
    blocks: list[Block] = field(default_factory=list)
    kind: str = "body"


@dataclass
class Document:
    """Tài liệu đã đọc, sẵn sàng render ra markdown.

    Attributes:
        title: Tiêu đề tài liệu (thường là tên file gốc).
        source_name: Tên file gốc.
        source_format: Định dạng gốc (``docx``, ``xlsx``, ``pptx``, ``pdf``...).
        sections: Các phần theo thứ tự.
        metadata: Thông tin bổ sung đưa vào front matter (số trang, số sheet...).
    """

    title: str
    source_name: str
    source_format: str
    sections: list[Section] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)
