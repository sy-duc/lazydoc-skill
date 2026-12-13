"""Đọc bảng tính Excel (.xlsx, .xlsm, .xls) thành ``model.Document``.

- Ô: openpyxl (``data_only`` để lấy giá trị công thức đã tính). File chưa từng được Excel tính lại
  (vd sinh bằng code) không có giá trị cache → hiện chuỗi công thức kèm cảnh báo.
- Ảnh, shape, connector: đọc thẳng XML drawing (openpyxl bỏ qua shape).
- ``.xls``: xlrd (chỉ ô và ô gộp; định dạng cũ không có drawing đọc được).
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from lazydoc_core.model import Block, Comment, Document, Image, Section, ShapeText
from lazydoc_core.readers.base import AssetStore, ReadOptions, ReadResult
from lazydoc_core.readers.cell_format import format_value
from lazydoc_core.readers.charts import parse_chart
from lazydoc_core.readers.ooxml import Package, paragraph_texts, q
from lazydoc_core.readers.sheet_tables import Cell, Merge, build_tables
from lazydoc_core.readers.smartart import parse_smartart

_ANCHOR_TAGS = {q("xdr", t) for t in ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor")}
_HIDDEN_STATES = {"hidden", "veryHidden"}


@dataclass
class _Drawing:
    """Nội dung drawing của một sheet, kèm vị trí (hàng, cột 1-based) để xếp cùng bảng."""

    items: list[tuple[int, int, Block]] = field(default_factory=list)
    # (hàng, cột, thứ tự, id shape, chữ)
    shapes: list[tuple[int, int, int, str, str]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)


class XlsxReader:
    """Reader cho file Excel."""

    extensions = (".xlsx", ".xlsm", ".xls")

    def read(self, path: Path, assets: AssetStore, options: ReadOptions | None = None) -> ReadResult:
        """Đọc file Excel; mỗi sheet hiển thị là một section.

        Args:
            path: Đường dẫn file.
            assets: Nơi ghi ảnh xuất ra.
            options: Tùy chọn đọc (giới hạn số hàng).

        Returns:
            ReadResult gồm tài liệu và cảnh báo.
        """
        options = options or ReadOptions()
        parser = _XlsParser(path, options) if path.suffix.lower() == ".xls" else _XlsxParser(path, assets, options)
        return parser.parse()


class _SheetDocBuilder:
    """Phần chung: gom section, cảnh báo, metadata."""

    def __init__(self, path: Path, options: ReadOptions) -> None:
        self.path = path
        self.options = options
        self.sections: list[Section] = []
        self.hidden: list[str] = []
        self.warnings: dict[str, int] = {}
        self.truncated_total = 0

    def warn(self, message: str) -> None:
        self.warnings[message] = self.warnings.get(message, 0) + 1

    def warn_hidden(
        self, name: str, cells: dict[tuple[int, int], Cell], rows: set[int], columns: set[int],
    ) -> None:
        """Hàng/cột ẩn (kể cả hàng đang bị lọc) có dữ liệu vẫn được đưa vào — báo để người dùng biết,
        vì đó thường là dữ liệu phụ/cũ mà người tạo file không muốn hiện."""
        hidden_rows = {r for r, _ in cells if r in rows}
        hidden_cols = {c for _, c in cells if c in columns}
        parts = [f"{len(hidden_rows)} hàng ẩn" if hidden_rows else "", f"{len(hidden_cols)} cột ẩn" if hidden_cols else ""]
        if hidden_rows or hidden_cols:
            self.warn(
                f"Sheet '{name}': {' và '.join(p for p in parts if p)} có dữ liệu (ẩn hoặc đang bị lọc) — "
                "vẫn được đưa vào .md"
            )

    def add_sheet(
        self,
        name: str,
        cells: dict[tuple[int, int], Cell],
        merges: list[Merge],
        drawing: _Drawing | None = None,
    ) -> None:
        # Giá trị số đã qua format_value → luôn dùng "." thập phân, "," phân cách nghìn
        tables, truncated = build_tables(cells, merges, self.options.max_rows, decimal_separator=".")
        if truncated:
            self.truncated_total += truncated
            self.warn(
                f"Sheet '{name}': chỉ lấy {self.options.max_rows} hàng có dữ liệu đầu tiên, "
                f"bỏ {truncated} hàng (đổi bằng --max-rows)"
            )
        positioned: list[tuple[int, int, int, Block]] = [(t.top, t.left, 0, t.table) for t in tables]
        if drawing:
            positioned += [(row, col, 1, block) for row, col, block in drawing.items]
            shape_block = _shape_block(drawing)
            if shape_block:
                positioned.append(shape_block)
        positioned.sort(key=lambda item: item[:3])
        blocks = [block for *_, block in positioned] or [Comment("sheet trống")]
        self.sections.append(Section(title=name, kind="sheet", blocks=blocks))

    def result(self, source_format: str, assets_count: int) -> ReadResult:
        metadata: dict[str, object] = {"sheets": len(self.sections), "images": assets_count}
        if self.hidden:
            metadata["hidden_sheets"] = self.hidden
            self.warn(f"Bỏ qua {len(self.hidden)} sheet ẩn: {', '.join(self.hidden)}")
        if self.truncated_total:
            metadata["truncated_rows"] = self.truncated_total
        document = Document(
            title=self.path.name,
            source_name=self.path.name,
            source_format=source_format,
            sections=self.sections,
            metadata=metadata,
        )
        warnings = [f"{m} (x{n})" if n > 1 else m for m, n in self.warnings.items()]
        return ReadResult(document, warnings)


def _shape_block(drawing: _Drawing) -> tuple[int, int, int, Block] | None:
    """Gộp chữ các shape của sheet thành một ShapeText (kèm quan hệ connector), đặt ở shape đầu."""
    if not drawing.shapes:
        return None
    ordered = sorted(drawing.shapes, key=lambda s: (s[0], s[1], s[2]))
    text_by_id = {shape_id: text for *_, shape_id, text in ordered}
    links = [(text_by_id[a], text_by_id[b]) for a, b in drawing.links if a in text_by_id and b in text_by_id]
    first = ordered[0]
    return first[0], first[1], 1, ShapeText([s[4] for s in ordered], links)


class _XlsxParser:
    def __init__(self, path: Path, assets: AssetStore, options: ReadOptions) -> None:
        self._path = path
        self._assets = assets
        self._builder = _SheetDocBuilder(path, options)
        self._formula_book = None
        self._book = None

    def parse(self) -> ReadResult:
        import openpyxl  # import trễ: chỉ có trong venv của skill

        book = openpyxl.load_workbook(self._path, data_only=True)
        self._book = book
        with zipfile.ZipFile(self._path) as zf:
            package = Package(zf)
            for name, part, state, is_chartsheet in self._sheet_parts(package):
                if state in _HIDDEN_STATES:
                    self._builder.hidden.append(name)
                    continue
                if is_chartsheet:
                    # Sheet chỉ chứa một biểu đồ: không có ô, biểu đồ nằm trong drawing của sheet
                    self._builder.add_sheet(name, {}, [], self._drawing(package, part))
                    continue
                if name not in book.sheetnames:
                    continue
                sheet = book[name]
                cells = self._cells(sheet, package, part)
                self._builder.warn_hidden(name, cells, _hidden_rows(sheet), _hidden_columns(sheet))
                merges = [Merge(r.min_row, r.min_col, r.max_row, r.max_col) for r in sheet.merged_cells.ranges]
                drawing = self._drawing(package, part)
                self._builder.add_sheet(name, cells, merges, drawing)
        book.close()
        if self._formula_book is not None:
            self._formula_book.close()
        return self._builder.result(self._path.suffix.lower().lstrip("."), self._assets.count)

    @staticmethod
    def _sheet_parts(package: Package) -> list[tuple[str, str, str, bool]]:
        """(tên sheet, part XML, trạng thái hiển thị, là chartsheet) theo thứ tự trong workbook."""
        workbook_part = next(
            (rel.target for rel in package.rels("").values() if rel.is_type("officeDocument")),
            "xl/workbook.xml",
        )
        rels = package.rels(workbook_part)
        result = []
        for sheet in package.xml(workbook_part).iter(q("s", "sheet")):
            rel = rels.get(sheet.get(q("r", "id"), ""))
            if rel is not None and (rel.is_type("worksheet") or rel.is_type("chartsheet")):
                result.append(
                    (sheet.get("name", ""), rel.target, sheet.get("state", "visible"), rel.is_type("chartsheet"))
                )
        return result

    def _cells(self, sheet, package: Package, part: str) -> dict[tuple[int, int], Cell]:
        cells: dict[tuple[int, int], Cell] = {}
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                text = format_value(cell.value, cell.number_format)
                if text.strip():
                    cells[(cell.row, cell.column)] = Cell(text, is_text=isinstance(cell.value, str))
        if package.has(part) and b"<f" in package.read(part):
            self._add_uncached_formulas(sheet.title, cells)
        return cells

    def _add_uncached_formulas(self, sheet_name: str, cells: dict[tuple[int, int], Cell]) -> None:
        """Ô công thức không có giá trị cache → hiện chuỗi công thức thay vì bỏ trống."""
        import openpyxl

        if self._formula_book is None:
            self._formula_book = openpyxl.load_workbook(self._path, data_only=False)
        missing = 0
        for row in self._formula_book[sheet_name].iter_rows():
            for cell in row:
                if cell.data_type != "f" or (cell.row, cell.column) in cells:
                    continue
                formula = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", "")
                if formula:
                    formula = formula if formula.startswith("=") else f"={formula}"
                    cells[(cell.row, cell.column)] = Cell(formula, is_text=False)
                    missing += 1
        if missing:
            self._builder.warn(
                f"Sheet '{sheet_name}': {missing} ô công thức chưa có giá trị tính sẵn "
                "(file chưa được Excel tính lại) — hiển thị công thức thay cho giá trị"
            )

    # --- Drawing ---

    def _drawing(self, package: Package, sheet_part: str) -> _Drawing | None:
        drawing_rels = [rel for rel in package.rels(sheet_part).values() if rel.is_type("drawing")]
        if not drawing_rels:
            return None
        drawing = _Drawing()
        for rel in drawing_rels:
            if rel.external or not package.has(rel.target):
                continue
            root = package.xml(rel.target)
            rels = package.rels(rel.target)
            for anchor in root:
                if anchor.tag not in _ANCHOR_TAGS:
                    continue
                row, col = _anchor_cell(anchor)
                for child in anchor:
                    self._drawing_element(child, row, col, drawing, package, rels)
        return drawing

    def _drawing_element(self, element, row: int, col: int, drawing: _Drawing, package: Package, rels) -> None:
        tag = element.tag
        if tag == q("xdr", "grpSp"):
            for child in element:
                self._drawing_element(child, row, col, drawing, package, rels)
        elif tag == q("xdr", "sp"):
            texts = paragraph_texts(element)
            if texts:
                c_nv_pr = element.find(f".//{q('xdr', 'cNvPr')}")
                shape_id = c_nv_pr.get("id", "") if c_nv_pr is not None else ""
                drawing.shapes.append((row, col, len(drawing.shapes), shape_id, "\n".join(texts)))
        elif tag == q("xdr", "cxnSp"):
            start = element.find(f".//{q('a', 'stCxn')}")
            end = element.find(f".//{q('a', 'endCxn')}")
            if start is not None and end is not None:
                drawing.links.append((start.get("id", ""), end.get("id", "")))
        elif tag == q("xdr", "pic"):
            self._picture(element, row, col, drawing, package, rels)
        elif tag == q("xdr", "graphicFrame"):
            chart_ref = element.find(f".//{q('c', 'chart')}")
            smartart_ref = element.find(f".//{q('dgm', 'relIds')}")
            if chart_ref is not None:
                drawing.items.append((row, col, self._chart(chart_ref.get(q("r", "id"), ""), package, rels)))
            elif smartart_ref is not None:
                rel = rels.get(smartart_ref.get(q("r", "dm"), ""))
                nodes = parse_smartart(package.read(rel.target)) if rel and package.has(rel.target) else []
                if nodes:
                    drawing.items.append((row, col, ShapeText(
                        [text for _, text in nodes], levels=[level for level, _ in nodes], label="SmartArt",
                    )))
                else:
                    self._builder.warn("Có SmartArt không đọc được chữ")

    def _chart(self, rel_id: str, package: Package, rels) -> Block:
        rel = rels.get(rel_id)
        if rel is None or rel.external or not package.has(rel.target):
            self._builder.warn("Không đọc được biểu đồ")
            return Comment("biểu đồ: không đọc được số liệu")
        chart, warnings = parse_chart(package.read(rel.target), resolver=self._resolve_ref)
        for message in warnings:
            self._builder.warn(message)
        return chart or Comment("biểu đồ: không đọc được số liệu")

    def _resolve_ref(self, ref: str) -> list[str] | None:
        """Giá trị hiển thị của vùng ô ``'Tên sheet'!$A$1:$A$5`` (dùng khi biểu đồ không có cache)."""
        sheet_part, _, cell_range = ref.strip().rpartition("!")
        sheet_name = sheet_part.strip("'").replace("''", "'")
        if not sheet_name or self._book is None or sheet_name not in self._book.sheetnames:
            return None
        try:
            selected = self._book[sheet_name][cell_range.replace("$", "")]
        except (ValueError, KeyError):
            return None  # vùng nhiều mảnh, tên định nghĩa... → bỏ qua
        if not isinstance(selected, tuple):
            selected = ((selected,),)
        cells = [cell for row in selected for cell in (row if isinstance(row, tuple) else (row,))]
        return [format_value(cell.value, cell.number_format) for cell in cells]

    def _picture(self, element, row: int, col: int, drawing: _Drawing, package: Package, rels) -> None:
        blip = element.find(f".//{q('a', 'blip')}")
        rel = rels.get(blip.get(q("r", "embed"), "")) if blip is not None else None
        if rel is None or rel.external or not package.has(rel.target):
            self._builder.warn("Bỏ qua ảnh liên kết tới file bên ngoài")
            return
        c_nv_pr = element.find(f".//{q('xdr', 'cNvPr')}")
        alt = (c_nv_pr.get("descr") or "").strip() if c_nv_pr is not None else ""
        ext = posixpath.splitext(rel.target)[1].lower() or ".bin"
        link = self._assets.add(package.read(rel.target), ext, key=rel.target)
        drawing.items.append((row, col, Image(link, alt)))


def _hidden_rows(sheet) -> set[int]:
    """Số hàng (1-based) bị ẩn của sheet openpyxl."""
    return {row for row, dimension in sheet.row_dimensions.items() if dimension.hidden}


def _hidden_columns(sheet) -> set[int]:
    """Số cột (1-based) bị ẩn của sheet openpyxl (một dimension có thể phủ nhiều cột ``min``–``max``)."""
    from openpyxl.utils import column_index_from_string

    columns: set[int] = set()
    for key, dimension in sheet.column_dimensions.items():
        if not dimension.hidden:
            continue
        first = dimension.min or column_index_from_string(key)
        last = dimension.max or first
        columns.update(range(first, last + 1))
    return columns


def _anchor_cell(anchor: etree._Element) -> tuple[int, int]:
    """Ô (hàng, cột 1-based) nơi drawing bắt đầu; absoluteAnchor không gắn ô → (1, 1)."""
    start = anchor.find(q("xdr", "from"))
    if start is None:
        return 1, 1
    row = start.find(q("xdr", "row"))
    col = start.find(q("xdr", "col"))
    to_int = lambda el: int(el.text) + 1 if el is not None and (el.text or "").isdigit() else 1  # noqa: E731
    return to_int(row), to_int(col)


class _XlsParser:
    """Đọc .xls (Excel 97-2003) bằng xlrd: giá trị ô, ô gộp, sheet ẩn."""

    def __init__(self, path: Path, options: ReadOptions) -> None:
        self._path = path
        self._builder = _SheetDocBuilder(path, options)

    def parse(self) -> ReadResult:
        import xlrd  # import trễ: chỉ có trong venv của skill

        book = xlrd.open_workbook(str(self._path), formatting_info=True)
        for sheet in book.sheets():
            if sheet.visibility != 0:
                self._builder.hidden.append(sheet.name)
                continue
            cells: dict[tuple[int, int], Cell] = {}
            for r in range(sheet.nrows):
                for c in range(sheet.ncols):
                    cell = sheet.cell(r, c)
                    text, is_text = self._cell_text(book, cell)
                    if text.strip():
                        cells[(r + 1, c + 1)] = Cell(text, is_text)
            self._builder.warn_hidden(
                sheet.name, cells,
                {r + 1 for r, info in sheet.rowinfo_map.items() if info.hidden},
                {c + 1 for c, info in sheet.colinfo_map.items() if info.hidden},
            )
            merges = [Merge(rlo + 1, clo + 1, rhi, chi) for rlo, rhi, clo, chi in sheet.merged_cells]
            self._builder.add_sheet(sheet.name, cells, merges)
        self._builder.warn("File .xls: chỉ đọc được giá trị ô và ô gộp (không đọc ảnh, shape, biểu đồ)")
        return self._builder.result("xls", 0)

    @staticmethod
    def _cell_text(book, cell) -> tuple[str, bool]:
        import xlrd

        if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
            return "", False
        if cell.ctype == xlrd.XL_CELL_TEXT:
            return cell.value, True
        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
            return format_value(bool(cell.value)), False
        if cell.ctype == xlrd.XL_CELL_ERROR:
            return xlrd.error_text_from_code.get(cell.value, "#ERR"), False
        if cell.ctype == xlrd.XL_CELL_DATE:
            try:
                return format_value(xlrd.xldate_as_datetime(cell.value, book.datemode)), False
            except (ValueError, OverflowError):
                return format_value(cell.value), False
        number_format = None
        try:
            xf = book.xf_list[cell.xf_index]
            number_format = book.format_map[xf.format_key].format_str
        except (IndexError, KeyError, AttributeError):
            pass
        return format_value(cell.value, number_format), False
