"""Dựng bảng markdown từ lưới ô của một sheet (dùng chung cho xlsx, xls, csv).

Một sheet thường chứa **nhiều vùng dữ liệu tách biệt** (bảng chính ở A1, bảng phụ ở Q9...). Gộp tất cả
vào một lưới sẽ ra bảng thưa, khó đọc — nên tách thành từng "đảo" ô liền kề, mỗi đảo một bảng.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from lazydoc_core.model import CellRange, Table

# Hai ô cách nhau tối đa 1 hàng/cột trống vẫn coi là cùng một vùng dữ liệu
_ISLAND_GAP = 2
# Số dòng tiêu đề tối đa tách ra phía trên một bảng
_MAX_TITLE_ROWS = 3


@dataclass
class Cell:
    """Giá trị hiển thị của một ô.

    Attributes:
        text: Chuỗi hiển thị (đã định dạng số/ngày).
        is_text: Ô kiểu chữ (dùng để đoán hàng tiêu đề).
    """

    text: str
    is_text: bool = True


@dataclass
class Merge:
    """Vùng ô gộp, chỉ số hàng/cột bắt đầu từ 1 như Excel (bao gồm hai đầu)."""

    min_row: int
    min_col: int
    max_row: int
    max_col: int


@dataclass
class SheetTable:
    """Một bảng đã tách từ sheet, kèm vị trí để sắp xếp cùng ảnh/shape.

    Attributes:
        top: Hàng đầu (1-based).
        left: Cột đầu (1-based).
        table: Bảng cho renderer.
        columns: Các cột (1-based) của sheet có trong bảng.
    """

    top: int
    left: int
    table: Table
    columns: list[int] = field(default_factory=list, repr=False)


def column_letter(index: int) -> str:
    """Chỉ số cột (1-based) → chữ cột Excel: 1 → A, 28 → AB."""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _islands(occupied: set[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    """Tách các ô chiếm chỗ thành nhóm liền kề (cho phép cách nhau tối đa 1 hàng/cột trống)."""
    remaining = set(occupied)
    groups = []
    offsets = [(dr, dc) for dr in range(-_ISLAND_GAP, _ISLAND_GAP + 1)
               for dc in range(-_ISLAND_GAP, _ISLAND_GAP + 1) if (dr, dc) != (0, 0)]
    while remaining:
        start = remaining.pop()
        group = {start}
        queue = deque([start])
        while queue:
            r, c = queue.popleft()
            for dr, dc in offsets:
                neighbor = (r + dr, c + dc)
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    group.add(neighbor)
                    queue.append(neighbor)
        groups.append(group)
    return groups


def _merge_boxes(boxes: list[list[int]]) -> list[list[int]]:
    """Gộp các khung chữ nhật chồng lấn nhau (để một vùng không bị cắt làm hai bảng đè nhau)."""
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    return boxes


def build_tables(
    cells: dict[tuple[int, int], Cell],
    merges: list[Merge],
    max_rows: int | None = None,
    decimal_separator: str | None = None,
) -> tuple[list[SheetTable], int]:
    """Tách lưới ô thành các bảng.

    Args:
        cells: (hàng, cột) 1-based → giá trị ô; chỉ gồm ô có nội dung.
        merges: Vùng ô gộp.
        max_rows: Số hàng có dữ liệu tối đa giữ lại (tính trên toàn sheet); None = không giới hạn.
            Hàng bị cắt của bảng chạm ngưỡng cắt được giữ trong ``Table.omitted_rows`` để thống kê.
        decimal_separator: Dấu thập phân của giá trị ô (``.`` với Excel); None = không rõ (CSV).

    Returns:
        (danh sách bảng theo thứ tự trên→dưới, trái→phải; số hàng có dữ liệu bị cắt bớt).
    """
    cells = {pos: cell for pos, cell in cells.items() if cell.text.strip()}
    all_cells = cells
    data_rows = sorted({r for r, _ in cells})
    truncated = 0
    overflow: dict[int, dict[int, Cell]] = {}
    if max_rows is not None and len(data_rows) > max_rows:
        cutoff = data_rows[max_rows - 1]
        truncated = len(data_rows) - max_rows
        cells = {pos: cell for pos, cell in all_cells.items() if pos[0] <= cutoff}
        for (r, c), cell in all_cells.items():
            if r > cutoff:
                overflow.setdefault(r, {})[c] = cell

    # Ô gộp có giá trị chiếm cả vùng → giúp nối các ô hai bên vùng gộp thành một đảo
    last_row = max((r for r, _ in cells), default=0)
    occupied = set(cells)
    for merge in merges:
        if (merge.min_row, merge.min_col) in cells:
            occupied.update(
                (r, c) for r in range(merge.min_row, min(merge.max_row, last_row) + 1)
                for c in range(merge.min_col, merge.max_col + 1)
            )

    boxes = [
        [min(r for r, _ in g), min(c for _, c in g), max(r for r, _ in g), max(c for _, c in g)]
        for g in _islands(occupied)
    ]
    tables = []
    for box in _merge_boxes(boxes):
        sheet_table = _box_table(box, cells, merges)
        if sheet_table is None:
            continue
        sheet_table.table.decimal_separator = decimal_separator
        if overflow:
            sheet_table.table.omitted_rows = _omitted_rows(box[2], sheet_table.columns, overflow, all_cells, merges)
        tables.append(sheet_table)
    tables.sort(key=lambda t: (t.top, t.left))
    return tables, truncated


def _box_table(box: list[int], cells: dict[tuple[int, int], Cell], merges: list[Merge]) -> SheetTable | None:
    top, left, bottom, right = box
    box_merges = [m for m in merges if top <= m.min_row <= bottom and left <= m.min_col <= right
                  and (m.min_row, m.min_col) in cells]
    covered = set()
    for m in box_merges:
        covered.update((r, c) for r in range(m.min_row, min(m.max_row, bottom) + 1)
                       for c in range(m.min_col, min(m.max_col, right) + 1))
    # Giữ hàng/cột có ít nhất một ô có dữ liệu hoặc nằm trong vùng gộp có dữ liệu
    rows = [r for r in range(top, bottom + 1)
            if any((r, c) in cells or (r, c) in covered for c in range(left, right + 1))]
    cols = [c for c in range(left, right + 1)
            if any((r, c) in cells or (r, c) in covered for r in range(top, bottom + 1))]
    if not rows or not cols:
        return None
    row_index = {r: i for i, r in enumerate(rows)}
    col_index = {c: i for i, c in enumerate(cols)}

    grid = [[cells[(r, c)].text if (r, c) in cells else "" for c in cols] for r in rows]
    table_merges = []
    for m in box_merges:
        kept_rows = [row_index[r] for r in range(m.min_row, m.max_row + 1) if r in row_index]
        kept_cols = [col_index[c] for c in range(m.min_col, m.max_col + 1) if c in col_index]
        if kept_rows and kept_cols and (len(kept_rows) > 1 or len(kept_cols) > 1):
            table_merges.append(CellRange(kept_rows[0], kept_cols[0], kept_rows[-1], kept_cols[-1]))

    titles, title_rows = _title_rows(grid, table_merges, cells, rows, cols)
    if title_rows:
        grid, rows = grid[title_rows:], rows[title_rows:]
        table_merges = [
            CellRange(m.min_row - title_rows, m.min_col, m.max_row - title_rows, m.max_col)
            for m in table_merges if m.min_row >= title_rows
        ]

    header_is_text = len(rows) > 1 and all(
        _filled(grid, table_merges, 0, j) and _is_text_at(cells, table_merges, rows, cols, 0, j)
        for j in range(len(cols))
    )
    table = Table(
        rows=grid,
        merges=table_merges,
        has_header=header_is_text,
        column_labels=None if header_is_text else [column_letter(c) for c in cols],
        title=" — ".join(titles) or None,
    )
    return SheetTable(top=top, left=left, table=table, columns=cols)


def _title_rows(
    grid: list[list[str]],
    merges: list[CellRange],
    cells: dict[tuple[int, int], Cell],
    rows: list[int],
    cols: list[int],
) -> tuple[list[str], int]:
    """Dòng tiêu đề phía trên bảng: hàng chỉ có **một** ô chữ (thường gộp hết chiều ngang), vd
    "BÁO CÁO DOANH THU THÁNG 10", và ngay sau đó là hàng có nhiều ô (tiêu đề cột). Không tách thì tiêu đề
    bị lấy làm hàng tiêu đề cột, lặp ở mọi cột. Vùng ô rải rác (mỗi hàng một ô) không bị coi là tiêu đề.

    Returns:
        (các tiêu đề, số hàng đầu của lưới thuộc phần tiêu đề — kể cả hàng nằm trong vùng gộp tiêu đề).
    """
    def sources_of(i: int) -> set[tuple[int, int]]:
        return {_source_of(merges, i, j) for j in range(len(cols)) if _filled(grid, merges, i, j)}

    titles: list[str] = []
    consumed = 0
    while len(cols) >= 2 and len(grid) - consumed >= 2 and len(titles) < _MAX_TITLE_ROWS:
        sources = sources_of(consumed)
        if len(sources) != 1:
            break
        source_row, source_col = sources.pop()
        if source_row < consumed:  # hàng tiếp theo của vùng gộp tiêu đề cao nhiều hàng
            consumed += 1
            continue
        cell = cells.get((rows[source_row], cols[source_col]))
        if cell is None or not cell.is_text:
            break
        titles.append(" ".join(grid[source_row][source_col].split()))
        consumed += 1
    if not titles or consumed >= len(grid) or len(sources_of(consumed)) < 2:
        return [], 0
    return titles, consumed


def _omitted_rows(
    bottom: int,
    cols: list[int],
    overflow: dict[int, dict[int, Cell]],
    all_cells: dict[tuple[int, int], Cell],
    merges: list[Merge],
) -> list[list[str]]:
    """Hàng bị cắt (sau ngưỡng ``max_rows``) thuộc bảng kết thúc ở hàng ``bottom``: tiếp nối ngay dưới
    bảng (cách tối đa 1 hàng trống), lấy theo các cột của bảng, ô gộp được điền giá trị ô gốc."""
    col_set = set(cols)
    first_overflow = min(overflow)
    merged_values: dict[tuple[int, int], str] = {}
    for m in merges:
        source = all_cells.get((m.min_row, m.min_col))
        if source is None or m.max_row < first_overflow or not col_set.intersection(range(m.min_col, m.max_col + 1)):
            continue
        for r in range(max(m.min_row, first_overflow), m.max_row + 1):
            for c in range(m.min_col, m.max_col + 1):
                if c in col_set:
                    merged_values[(r, c)] = source.text
    result = []
    last = bottom
    for r in sorted(overflow):
        if r - last > _ISLAND_GAP:
            break
        row_cells = overflow[r]
        if not any(c in row_cells for c in cols):
            continue
        result.append([row_cells[c].text if c in row_cells else merged_values.get((r, c), "") for c in cols])
        last = r
    return result


def _source_of(merges: list[CellRange], i: int, j: int) -> tuple[int, int]:
    """Ô gốc (góc trên-trái vùng gộp) chứa ô (i, j) của bảng."""
    for m in merges:
        if m.contains(i, j):
            return m.min_row, m.min_col
    return i, j


def _filled(grid: list[list[str]], merges: list[CellRange], i: int, j: int) -> bool:
    si, sj = _source_of(merges, i, j)
    return bool(grid[si][sj].strip())


def _is_text_at(
    cells: dict[tuple[int, int], Cell],
    merges: list[CellRange],
    rows: list[int],
    cols: list[int],
    i: int,
    j: int,
) -> bool:
    si, sj = _source_of(merges, i, j)
    cell = cells.get((rows[si], cols[sj]))
    return cell is not None and cell.is_text
