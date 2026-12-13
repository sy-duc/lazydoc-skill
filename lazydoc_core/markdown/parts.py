"""Chia file markdown lớn thành các phần theo khoảng dòng để đọc/tóm tắt song song.

Không tạo file trung gian: mỗi phần là một khoảng dòng ``[start_line, end_line]`` trên chính file
``.md``; subagent đọc đúng khoảng đó. Ưu tiên cắt tại heading (cấp ≤ 3), phần quá lớn thì cắt tại dòng
trống, cuối cùng mới cắt theo số dòng (vd bảng rất dài). Phần bắt đầu giữa bảng kèm ``table_header``
(dòng tiêu đề cột của bảng) để người đọc phần đó biết cột nào là gì.

Mỗi phần phải vừa **một lần Read** của Claude Code: tool Read mặc định trả tối đa 2000 dòng và từ chối
nội dung quá ~25.000 token — file vượt một trong hai giới hạn mà đọc một lần sẽ bị sót phần đuôi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lazydoc_core.markdown.render import OutlineEntry
from lazydoc_core.markdown.stats import estimate_tokens

# Kích thước tối đa mỗi phần: dưới giới hạn ~25.000 token của Read, chừa biên vì est_tokens chỉ là
# ước lượng (bảng nhiều số thường tốn token hơn ước lượng)
PART_MAX_TOKENS = 20_000
# Số dòng tối đa mỗi phần: dưới mức 2000 dòng mặc định của Read
PART_MAX_LINES = 1_800
# Tài liệu vượt ngưỡng này (hoặc dài hơn PART_MAX_LINES dòng) mới cần chia phần
PARTS_THRESHOLD_TOKENS = PART_MAX_TOKENS
# Tổng nội dung (mọi file của một lần convert) vượt ngưỡng này → kèm kế hoạch đọc ``read_groups``
# để chia việc cho subagent; dưới ngưỡng Claude tự đọc hết từng file
READ_ALONE_MAX_TOKENS = 60_000
_SPLIT_HEADING_LEVEL = 3


@dataclass
class Part:
    """Một phần của file markdown.

    Attributes:
        start_line: Dòng đầu (bắt đầu từ 1, bao gồm).
        end_line: Dòng cuối (bao gồm).
        est_tokens: Ước lượng token của phần.
        heading: Heading đầu tiên nằm trong phần (nếu có) — để đặt tên phần khi báo cáo.
        table_header: Phần bắt đầu giữa một bảng → dòng tiêu đề cột + dòng ``| --- |`` của bảng đó.
    """

    start_line: int
    end_line: int
    est_tokens: int
    heading: str | None = None
    table_header: str | None = None


_TABLE_SEPARATOR_RE = re.compile(r"\|(?:\s*:?-{3,}:?\s*\|)+")


def needs_parts(text: str, est_tokens: int) -> bool:
    """File có cần chia phần không: quá ngưỡng token hoặc dài hơn số dòng một lần Read đọc được."""
    return est_tokens > PARTS_THRESHOLD_TOKENS or text.count("\n") > PART_MAX_LINES


def plan_parts(
    text: str,
    outline: list[OutlineEntry],
    max_tokens: int = PART_MAX_TOKENS,
    max_lines: int = PART_MAX_LINES,
) -> list[Part]:
    """Chia văn bản thành các phần liền nhau, mỗi phần ≤ ``max_tokens`` và ≤ ``max_lines`` dòng (trừ
    dòng đơn quá lớn).

    Args:
        text: Nội dung markdown.
        outline: Heading kèm số dòng (từ renderer).
        max_tokens: Kích thước tối đa mỗi phần.
        max_lines: Số dòng tối đa mỗi phần.

    Returns:
        Các phần phủ kín toàn bộ văn bản, theo thứ tự.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return []
    line_tokens = [estimate_tokens(line + "\n") for line in lines]

    def tokens(start: int, end: int) -> int:
        return sum(line_tokens[start - 1:end])

    def fits(start: int, end: int) -> bool:
        return end - start + 1 <= max_lines and tokens(start, end) <= max_tokens

    # 1. Đoạn theo heading
    starts = sorted({1, *(e.line for e in outline if e.level <= _SPLIT_HEADING_LEVEL and 1 < e.line <= len(lines))})
    segments = [(s, (starts[i + 1] - 1) if i + 1 < len(starts) else len(lines)) for i, s in enumerate(starts)]

    # 2. Đoạn quá lớn → cắt tại dòng trống; vẫn quá lớn → cắt theo dòng
    pieces: list[tuple[int, int]] = []
    for start, end in segments:
        if fits(start, end):
            pieces.append((start, end))
            continue
        pieces.extend(_split_segment(start, end, lines, line_tokens, max_tokens, max_lines))

    # 3. Gom các mảnh liền nhau tới sát giới hạn
    parts: list[tuple[int, int]] = []
    for start, end in pieces:
        if parts and fits(parts[-1][0], end):
            parts[-1] = (parts[-1][0], end)
        else:
            parts.append((start, end))

    headings = sorted((e.line, e.title) for e in outline)
    return [
        Part(
            start_line=start,
            end_line=end,
            est_tokens=tokens(start, end),
            heading=next((title for line, title in headings if start <= line <= end), None),
            table_header=_table_header(lines, start),
        )
        for start, end in parts
    ]


def _table_header(lines: list[str], start: int) -> str | None:
    """Dòng tiêu đề cột của bảng mà phần bắt đầu tại dòng ``start`` (1-based) đang nằm giữa; None nếu
    phần không bắt đầu giữa bảng (hoặc bắt đầu ngay tại dòng tiêu đề/dòng ``| --- |``)."""
    first = start - 1  # chỉ số 0-based của dòng đầu phần
    if first == 0 or not lines[first].startswith("|") or not lines[first - 1].startswith("|"):
        return None
    top = first - 1
    while top > 0 and lines[top - 1].startswith("|"):
        top -= 1
    if top + 1 >= first or not _TABLE_SEPARATOR_RE.fullmatch(lines[top + 1].strip()):
        return None
    return f"{lines[top]}\n{lines[top + 1]}"


def _split_segment(
    start: int, end: int, lines: list[str], line_tokens: list[int], max_tokens: int, max_lines: int,
) -> list[tuple[int, int]]:
    """Cắt một đoạn lớn: ưu tiên ngay sau dòng trống, không có thì cắt tại dòng bất kỳ."""
    pieces: list[tuple[int, int]] = []
    piece_start = start
    running = 0
    last_blank: int | None = None
    line = start
    while line <= end:
        running += line_tokens[line - 1]
        if not lines[line - 1].strip():
            last_blank = line
        if (running > max_tokens or line - piece_start + 1 > max_lines) and line > piece_start:
            cut = last_blank if last_blank is not None and last_blank >= piece_start else line - 1
            pieces.append((piece_start, cut))
            piece_start = cut + 1
            running = sum(line_tokens[piece_start - 1:line])
            last_blank = None
        line += 1
    if piece_start <= end:
        pieces.append((piece_start, end))
    return pieces


def plan_read_groups(files: list[dict], max_tokens: int = PART_MAX_TOKENS) -> list[dict]:
    """Gom nội dung cần đọc của nhiều file thành các nhóm ≤ ``max_tokens`` (mỗi nhóm cho một subagent).

    File nhỏ đọc nguyên file; file lớn (có ``parts``) đọc theo từng phần. Giữ thứ tự file và phần; một
    mục vượt ``max_tokens`` đứng riêng một nhóm. Mọi file/phần đều có mặt — không bỏ sót nội dung nào.

    Args:
        files: Kết quả convert thành công của từng file (``output``, ``est_tokens``, ``parts`` nếu có).
        max_tokens: Kích thước tối đa mỗi nhóm.

    Returns:
        Danh sách nhóm ``{"group", "est_tokens", "items"}``; mỗi mục có ``file`` và, với phần của file
        lớn, ``start_line`` / ``end_line``.
    """
    items: list[tuple[dict, int]] = []
    for entry in files:
        if entry.get("parts"):
            for part in entry["parts"]:
                item = {
                    "file": entry["output"], "start_line": part["start_line"], "end_line": part["end_line"],
                }
                if part.get("table_header"):
                    item["table_header"] = part["table_header"]
                items.append((item, int(part["est_tokens"])))
        else:
            items.append(({"file": entry["output"]}, int(entry["est_tokens"])))

    groups: list[dict] = []
    for item, tokens in items:
        if groups and groups[-1]["est_tokens"] + tokens <= max_tokens:
            groups[-1]["items"].append(item)
            groups[-1]["est_tokens"] += tokens
        else:
            groups.append({"group": len(groups) + 1, "est_tokens": tokens, "items": [item]})
    return groups
