"""Render ``model.Document`` ra markdown (CommonMark + bảng kiểu GFM).

Nguyên tắc escape: chỉ escape những chỗ **thực sự** làm vỡ markdown (ký tự đầu dòng giống cú
pháp khối, ``*``/``_`` có thể thành nhấn mạnh, ``<`` giống thẻ HTML, ``|`` trong bảng). Không escape
tràn lan để file ``.md`` vẫn dễ đọc cho người và AI.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from lazydoc_core.markdown.stats import estimate_tokens
from lazydoc_core.model import (
    Block,
    ChartData,
    Comment,
    Document,
    Footnotes,
    Heading,
    Image,
    ListItem,
    Notes,
    Paragraph,
    RawMarkdown,
    Section,
    ShapeText,
    Table,
    TextRun,
)

# Nhãn cố định trong output — gom một chỗ để đổi ngôn ngữ về sau
LABELS = {
    "notes": "Ghi chú",
    "shapes": "Hình khối",
    "links": "Liên kết",
    "image_description": "Mô tả ảnh",
    "chart": "Biểu đồ",
    "category": "Danh mục",
    "x_axis": "Trục X",
    "y_axis": "Trục Y",
}

_MAX_HEADING_LEVEL = 6
_LIST_INDENT = "    "

# Ký tự đầu dòng dễ bị hiểu nhầm thành cú pháp khối markdown
_LINE_START_RE = re.compile(
    r"^(?P<indent>\s*)(?:"
    r"(?P<hash>#{1,6})(?=\s|$)"
    r"|(?P<quote>>)"
    r"|(?P<bullet>[-+*])(?=\s|$)"
    r"|(?P<num>\d+)(?P<numsep>[.)])(?=\s|$)"
    r"|(?P<rule>(?:[=_-]\s*){3,}$)"
    r"|(?P<pipe>\|)"
    r")"
)
# ``*`` sát chữ (có thể mở/đóng nhấn mạnh); ``*`` đứng giữa hai khoảng trắng thì an toàn
_STAR_RE = re.compile(r"\*(?=\S)|(?<=\S)\*")
# ``_`` ở ranh giới từ; ``_`` giữa từ (snake_case) không tạo nhấn mạnh trong CommonMark
_UNDERSCORE_RE = re.compile(r"(?<!\w)_|_(?!\w)")
# ``<`` mở thẻ HTML thật theo CommonMark: tên thẻ ASCII rồi tới khoảng trắng, ``/`` hoặc ``>``;
# hoặc thẻ đóng, comment, processing instruction. ``<Tên khách hàng>`` không phải thẻ → giữ nguyên.
_TAG_START_RE = re.compile(r"<(?=[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$)|/[A-Za-z]|[!?])")
# Nhãn số thứ tự dùng được làm ký hiệu danh sách có thứ tự của CommonMark (tối đa 9 chữ số)
_NUMERIC_LABEL_RE = re.compile(r"(\d{1,9})[.)]")


@dataclass
class OutlineEntry:
    """Một mục trong mục lục của file markdown đã render.

    Attributes:
        level: Cấp heading markdown (1-6).
        title: Nội dung heading.
        line: Số dòng (bắt đầu từ 1) của heading trong file.
    """

    level: int
    title: str
    line: int


@dataclass
class RenderResult:
    """Kết quả render.

    Attributes:
        text: Nội dung markdown hoàn chỉnh (kết thúc bằng một ``\\n``).
        outline: Các heading theo thứ tự kèm số dòng — dùng để đọc/chia file theo đoạn.
        char_count: Số ký tự.
        est_tokens: Ước lượng số token (heuristic, xem ``stats.estimate_tokens``).
    """

    text: str
    outline: list[OutlineEntry] = field(default_factory=list)
    char_count: int = 0
    est_tokens: int = 0


# --- Escape ---


def escape_inline(text: str) -> str:
    """Escape ký tự trong dòng có thể bị hiểu thành định dạng markdown."""
    text = text.replace("\\", "\\\\").replace("`", "\\`")
    text = _STAR_RE.sub(r"\\*", text)
    text = _UNDERSCORE_RE.sub(r"\\_", text)
    text = _TAG_START_RE.sub(r"\\<", text)
    return text


def escape_line_start(line: str) -> str:
    """Escape ký tự đầu dòng giống cú pháp khối (heading, quote, list, đường kẻ, bảng)."""
    match = _LINE_START_RE.match(line)
    if not match:
        return line
    indent = match.group("indent")
    rest = line[len(indent):]
    if match.group("num"):
        digits = match.group("num")
        return f"{indent}{digits}\\{rest[len(digits):]}"
    return f"{indent}\\{rest}"


def _escape_link_text(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]")


def _format_url(url: str) -> str:
    """Bọc URL trong ``<>`` nếu có khoảng trắng hoặc ngoặc (CommonMark cho phép)."""
    if re.search(r"[\s()<>]", url):
        return "<" + url.replace("<", "%3C").replace(">", "%3E") + ">"
    return url


# --- Inline ---


def _merge_runs(runs: list[TextRun]) -> list[TextRun]:
    """Gộp các run liền nhau có cùng định dạng để tránh ``**a****b**``."""
    merged: list[TextRun] = []
    for run in runs:
        if not run.text:
            continue
        if merged and merged[-1].same_format(run):
            merged[-1] = TextRun(merged[-1].text + run.text, run.bold, run.italic, run.link)
        else:
            merged.append(TextRun(run.text, run.bold, run.italic, run.link))
    return merged


def render_runs(runs: list[TextRun]) -> str:
    """Render danh sách run thành markdown inline (chưa xử lý đầu dòng/ngắt dòng)."""
    parts: list[str] = []
    for run in _merge_runs(runs):
        text = run.text
        core = text.strip()
        if not core:
            parts.append(text)
            continue
        # Khoảng trắng đầu/cuối phải nằm ngoài dấu nhấn mạnh, nếu không markdown không nhận
        lead = text[: len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        core = escape_inline(core)
        if run.bold and run.italic:
            core = f"***{core}***"
        elif run.bold:
            core = f"**{core}**"
        elif run.italic:
            core = f"*{core}*"
        if run.link:
            core = f"[{_escape_link_text(core)}]({_format_url(run.link)})"
        parts.append(f"{lead}{core}{trail}")
    return "".join(parts)


def _render_paragraph_text(runs: list[TextRun]) -> str:
    """Render đoạn văn: escape đầu dòng, ``\\n`` trong đoạn → hard break (``\\`` cuối dòng)."""
    inline = render_runs(runs).strip()
    if not inline:
        return ""
    lines = [escape_line_start(line.strip()) for line in inline.split("\n")]
    lines = [line for line in lines if line]
    return "\\\n".join(lines)


# --- Khối ---


def _render_table(table: Table) -> str:
    """Render bảng GFM; ô gộp được điền giá trị ô góc trên-trái."""
    n_cols = max((len(row) for row in table.rows), default=0)
    if n_cols == 0:
        return ""
    grid = [list(row) + [""] * (n_cols - len(row)) for row in table.rows]
    n_rows = len(grid)
    for merge in table.merges:
        if not (0 <= merge.min_row < n_rows and 0 <= merge.min_col < n_cols):
            continue
        value = grid[merge.min_row][merge.min_col]
        for r in range(merge.min_row, min(merge.max_row, n_rows - 1) + 1):
            for c in range(merge.min_col, min(merge.max_col, n_cols - 1) + 1):
                grid[r][c] = value

    def fmt(cell: str) -> str:
        cell = escape_inline(cell.strip()).replace("|", "\\|")
        return re.sub(r"\s*\n\s*", "<br>", cell)

    if table.has_header:
        header, body = grid[0], grid[1:]
    else:
        labels = list(table.column_labels or [])
        header = (labels + [""] * n_cols)[:n_cols]
        body = grid
    lines: list[str] = []
    if table.title:
        lines += [f"**{escape_inline(table.title.strip())}**", ""]
    lines.append("| " + " | ".join(fmt(c) for c in header) + " |")
    lines.append("|" + "|".join(" --- " for _ in range(n_cols)) + "|")
    lines += ["| " + " | ".join(fmt(c) for c in row) + " |" for row in body]
    return "\n".join(lines)


def _render_image(image: Image) -> str:
    """Ảnh + mô tả (nếu có) dạng blockquote ngay bên dưới; mô tả là markdown do Claude viết."""
    rendered = f"![{_escape_link_text(image.alt.strip())}]({_format_url(image.path)})"
    description = (image.description or "").strip()
    if not description:
        return rendered
    lines = [f"> **{LABELS['image_description']}:**", ">"]
    lines += [f"> {line}" if line.strip() else ">" for line in description.splitlines()]
    return rendered + "\n\n" + "\n".join(lines)


def _render_chart(chart: ChartData) -> str:
    """Render số liệu biểu đồ: dòng mô tả + bảng danh mục × dãy số."""
    heading = f"{LABELS['chart']} ({chart.chart_type})"
    if chart.title.strip():
        heading += f": {chart.title.strip()}"
    lines = [f"**{escape_inline(heading)}**"]
    axes = []
    if chart.x_title.strip():
        axes.append(f"{LABELS['x_axis']}: {chart.x_title.strip()}")
    if chart.y_title.strip():
        axes.append(f"{LABELS['y_axis']}: {chart.y_title.strip()}")
    if axes:
        lines += ["", escape_inline(" · ".join(axes))]
    n_points = max([len(chart.categories)] + [len(s.values) for s in chart.series])
    if n_points and chart.series:
        categories = list(chart.categories) + [
            str(i + 1) for i in range(len(chart.categories), n_points)
        ]
        rows = [[LABELS["category"], *(s.name for s in chart.series)]]
        for i, category in enumerate(categories):
            rows.append([category, *(s.values[i] if i < len(s.values) else "" for s in chart.series)])
        lines += ["", _render_table(Table(rows=rows))]
    return "\n".join(lines)


def link_chains(links: list[tuple[str, str]]) -> list[list[str]]:
    """Gộp các cạnh nối thành chuỗi dài nhất có thể: (A,B),(B,C) → [A, B, C].

    Chỉ nối tiếp qua đỉnh có đúng một cạnh vào và một cạnh ra; đỉnh rẽ nhánh/hội tụ bắt đầu chuỗi mới.
    Thứ tự chuỗi theo thứ tự cạnh đầu tiên xuất hiện.
    """
    out_edges: dict[str, list[int]] = {}
    in_degree: dict[str, int] = {}
    for i, (src, dst) in enumerate(links):
        out_edges.setdefault(src, []).append(i)
        in_degree[dst] = in_degree.get(dst, 0) + 1
    used = [False] * len(links)

    def is_pass_through(node: str) -> bool:
        return in_degree.get(node, 0) == 1 and len(out_edges.get(node, [])) == 1

    def walk(start_edge: int) -> list[str]:
        src, dst = links[start_edge]
        used[start_edge] = True
        chain = [src, dst]
        while is_pass_through(chain[-1]):
            next_edge = out_edges[chain[-1]][0]
            if used[next_edge]:
                break
            used[next_edge] = True
            chain.append(links[next_edge][1])
        return chain

    chains = [walk(i) for i, (src, _) in enumerate(links) if not used[i] and not is_pass_through(src)]
    # Phần còn lại chỉ có thể là vòng khép kín
    chains += [walk(i) for i in range(len(links)) if not used[i]]
    chains.sort(key=lambda chain: min(i for i, (s, d) in enumerate(links) if s == chain[0] and d == chain[1]))
    return chains


def _render_shapes(shapes: ShapeText) -> str:
    levels = shapes.levels or [0] * len(shapes.texts)
    items = [(max(level, 0), t.strip()) for level, t in zip(levels, shapes.texts) if t.strip()]
    if not items and not shapes.links:
        return ""
    lines = [f"> **{escape_inline(shapes.label or LABELS['shapes'])}:**"]
    for level, item in items:
        indent = "  " * level
        item_lines = escape_inline(item).split("\n")
        lines.append(f"> {indent}- " + item_lines[0].strip())
        lines += [f"> {indent}  " + extra.strip() for extra in item_lines[1:] if extra.strip()]
    if shapes.links:
        chains = [" → ".join(" ".join(node.split()) for node in chain) for chain in link_chains(shapes.links)]
        lines += [">", f"> **{LABELS['links']}:** " + escape_inline(" · ".join(chains))]
    return "\n".join(lines)


def _blockquote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def _render_comment(comment: Comment) -> str:
    return "<!-- " + comment.text.replace("--", "—").strip() + " -->"


def _render_footnotes(footnotes: Footnotes) -> str:
    lines = []
    for note_id, text in footnotes.items:
        content = " ".join(escape_inline(text).split())
        if content:
            lines.append(f"[^{note_id}]: {content}")
    return "\n".join(lines)


def _render_list(items: list[ListItem]) -> str:
    """Render các ListItem liên tiếp thành một danh sách (đánh số riêng theo từng cấp).

    Mục có nhãn gốc (``label``) giữ đúng nhãn đó: nhãn số thuần (``3.``, ``4)``) làm luôn ký hiệu danh
    sách; nhãn khác (``a)``, ``II.``, ``Điều 5.``) không phải cú pháp danh sách markdown → ``- <nhãn> ...``.
    """
    lines: list[str] = []
    counters: dict[int, int] = {}
    for item in items:
        level = max(item.level, 0)
        # Quay lên cấp nông hơn → reset bộ đếm các cấp sâu hơn
        for deeper in [lv for lv in counters if lv > level]:
            del counters[deeper]
        text = render_runs(item.runs).strip().replace("\n", " ")
        label = " ".join((item.label or "").split())
        if label:
            numeric = _NUMERIC_LABEL_RE.fullmatch(label)
            if numeric:
                counters[level] = int(numeric.group(1))
                marker = label
            else:
                marker = f"- {escape_inline(label)}"
        elif item.ordered:
            counters[level] = counters.get(level, 0) + 1
            marker = f"{counters[level]}."
        else:
            counters.pop(level, None)
            marker = "-"
        lines.append(f"{_LIST_INDENT * level}{marker} {text}")
    return "\n".join(lines)


# --- Builder ---


class _Builder:
    """Gom các khối markdown, cách nhau một dòng trống, và theo dõi số dòng của heading."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.outline: list[OutlineEntry] = []

    def add(self, text: str) -> None:
        text = text.strip("\n")
        if not text:
            return
        if self.lines:
            self.lines.append("")
        self.lines.extend(text.split("\n"))

    def add_heading(self, level: int, title: str) -> None:
        level = min(max(level, 1), _MAX_HEADING_LEVEL)
        title = " ".join(title.split())
        self.add(f"{'#' * level} {escape_inline(title)}")
        self.outline.append(OutlineEntry(level, title, len(self.lines)))


def _render_blocks(builder: _Builder, blocks: list[Block], heading_offset: int, track: bool) -> None:
    """Render danh sách khối vào builder.

    Args:
        builder: Nơi gom output.
        blocks: Các khối theo thứ tự.
        heading_offset: Số cấp cộng thêm cho ``Heading`` (theo vị trí trong tài liệu).
        track: Ghi heading vào outline (False với khối lồng như Notes).
    """
    pending_list: list[ListItem] = []

    def flush_list() -> None:
        if pending_list:
            builder.add(_render_list(pending_list))
            pending_list.clear()

    for block in blocks:
        if isinstance(block, ListItem):
            pending_list.append(block)
            continue
        flush_list()
        if isinstance(block, Heading):
            level = block.level + heading_offset
            if track:
                builder.add_heading(level, block.text)
            else:
                builder.add(f"{'#' * min(max(level, 1), _MAX_HEADING_LEVEL)} {escape_inline(block.text.strip())}")
        elif isinstance(block, Paragraph):
            builder.add(_render_paragraph_text(block.runs))
        elif isinstance(block, Table):
            builder.add(_render_table(block))
        elif isinstance(block, Image):
            builder.add(_render_image(block))
        elif isinstance(block, ChartData):
            builder.add(_render_chart(block))
        elif isinstance(block, ShapeText):
            builder.add(_render_shapes(block))
        elif isinstance(block, Notes):
            inner = _Builder()
            _render_blocks(inner, block.blocks, heading_offset, track=False)
            body = "\n".join(inner.lines)
            if body:
                builder.add(_blockquote(f"**{LABELS['notes']}:**\n\n{body}"))
        elif isinstance(block, Comment):
            builder.add(_render_comment(block))
        elif isinstance(block, RawMarkdown):
            builder.add(block.text)
        elif isinstance(block, Footnotes):
            builder.add(_render_footnotes(block))
        else:  # pragma: no cover — bảo vệ khi thêm loại khối mới mà quên render
            raise TypeError(f"Không hỗ trợ render khối {type(block).__name__}")
    flush_list()


def _front_matter(doc: Document) -> str:
    """Khối YAML đầu file; giá trị viết dạng JSON (JSON là tập con hợp lệ của YAML)."""
    fields: dict[str, object] = {"source": doc.source_name, "format": doc.source_format}
    fields.update(doc.metadata)
    lines = ["---"]
    lines += [
        f"{key}: {json.dumps(value, ensure_ascii=False, default=str)}" for key, value in fields.items()
    ]
    lines.append("---")
    return "\n".join(lines)


def render_markdown(doc: Document) -> RenderResult:
    """Render tài liệu ra markdown.

    Cấp heading: tiêu đề tài liệu ``#``; tiêu đề section ``##``; ``Heading`` trong nội dung dời
    xuống dưới cấp đó (Heading 1 → ``##`` nếu section không có tiêu đề, ``###`` nếu có).

    Args:
        doc: Tài liệu cần render.

    Returns:
        RenderResult gồm nội dung, outline và thống kê.
    """
    builder = _Builder()
    builder.add(_front_matter(doc))
    builder.add_heading(1, doc.title)
    for section in doc.sections:
        _render_section(builder, section)
    text = "\n".join(builder.lines) + "\n"
    return RenderResult(
        text=text,
        outline=builder.outline,
        char_count=len(text),
        est_tokens=estimate_tokens(text),
    )


def _render_section(builder: _Builder, section: Section) -> None:
    if section.title:
        builder.add_heading(2, section.title)
        _render_blocks(builder, section.blocks, heading_offset=2, track=True)
    else:
        _render_blocks(builder, section.blocks, heading_offset=1, track=True)
