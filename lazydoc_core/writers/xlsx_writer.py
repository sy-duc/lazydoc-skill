"""Writer cho Excel (.xlsx, .xlsm; .xls → .xlsx) — sửa trực tiếp part XML trong gói zip.

Sửa các lỗi của writer tool cũ (design mục 8.3):
- X1 ô rich text bị dịch từng mảnh: nay mỗi ô (``si``/inline string) là **một** chuỗi dịch, định dạng
  từng đoạn giữ bằng tag inline.
- X2 dịch cả phiên âm furigana ``<rPh>``: không dịch, và xóa ``rPh`` của ô đã dịch (phiên âm cũ không còn
  khớp chữ mới).
- X3 nhánh openpyxl đưa công thức vào hàm dịch: bỏ nhánh openpyxl; công thức nằm trong ``<f>`` nên không
  bao giờ bị đụng tới.
- X4 đổi tên sheet làm hỏng tham chiếu: chỉ dịch tên sheet **không** bị tham chiếu (công thức, defined
  name, biểu đồ, hyperlink nội bộ, data validation...); có tham chiếu → giữ tên + cảnh báo.
Shape trong drawing và SmartArt dịch qua ``drawingml``; biểu đồ không dịch (spec 4.3).
"""

from __future__ import annotations

import copy
import re
import zipfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

from lxml import etree

from lazydoc_core.readers.libreoffice import converted_copy
from lazydoc_core.readers.ooxml import Package
from lazydoc_core.translate import tags
from lazydoc_core.writers.base import FileWriter, TranslateFn
from lazydoc_core.writers.drawingml import translate_tree
from lazydoc_core.writers.package import count_tags

S_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


def _s(tag: str) -> str:
    return f"{{{S_NS}}}{tag}"


_SHAPE_PART_RE = re.compile(r"^xl/(drawings/drawing\d+|diagrams/(data|drawing)\d+)\.xml$")
_SHEET_PART_RE = re.compile(r"^xl/worksheets/sheet\d+\.xml$")
# Nơi có thể tham chiếu tên sheet
_REFERENCE_PART_RE = re.compile(
    r"^xl/(workbook|worksheets/sheet\d+|charts/chart\d+|pivotCache/pivotCacheDefinition\d+|tables/table\d+)\.xml$"
)
_TABLE_PART_RE = re.compile(r"^xl/tables/table\d+\.xml$")
# Phần tử chứa công thức: ô (f, x14 xm:f), data validation, định dạng có điều kiện, defined name, cột tính
_FORMULA_TAGS = {"f", "formula", "formula1", "formula2", "definedName", "calculatedColumnFormula",
                 "totalsRowFormula"}
_STRING_LITERAL_RE = re.compile(r'("(?:[^"]|"")*")')
_LIST_LITERAL_RE = re.compile(r'\s*"((?:[^"]|"")*)"\s*')
_LIST_MAX_CHARS = 255
# Tên bảng ngay trước "[" (tham chiếu cột Excel Table); "'" trong tham chiếu escape ký tự kế tiếp
_TABLE_REF_RE = re.compile(r"(?<![\w.\\])([^\W\d][\w.]*)\[")
_STRUCTURED_ITEM_RE = re.compile(r"\[((?:'.|[^\]'\[])*)\]")
_STRUCTURED_UNESCAPE_RE = re.compile(r"'(.)")
_STRUCTURED_ESCAPE_RE = re.compile(r"([\[\]#'])")
_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_SHEET_NAME_MAX = 31
_VERIFY_PART_RE = re.compile(r"^/xl/(workbook|worksheets/sheet\d+|drawings/drawing\d+)\.xml$")
_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_INVARIANT_TAGS = {
    "công thức": _s("f"),
    "ô gộp": _s("mergeCell"),
    "sheet": _s("sheet"),
    "hyperlink": _s("hyperlink"),
    "đối tượng vẽ (ảnh/shape/biểu đồ)": f"{{{_XDR}}}twoCellAnchor",
    "đối tượng vẽ neo một ô": f"{{{_XDR}}}oneCellAnchor",
    "ảnh": f"{{{_XDR}}}pic",
}


class XlsxWriter(FileWriter):
    """Writer cho Excel."""

    extensions = (".xlsx", ".xlsm", ".xls")

    def output_suffix(self, source: Path) -> str:
        return ".xlsx" if source.suffix.lower() == ".xls" else source.suffix.lower()

    def write_translated(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        if source.suffix.lower() != ".xls":
            self._write_xlsx(source, output, translate_fn)
            return
        with ExitStack() as stack:
            try:
                xlsx_path = stack.enter_context(converted_copy(source, "xlsx"))
            except RuntimeError:
                # Không có LibreOffice (hoặc chuyển đổi lỗi) → xlrd, ghi lại chỉ giá trị (mất định dạng)
                self._write_xls_values(source, output, translate_fn)
                return
            self._write_xlsx(xlsx_path, output, translate_fn)

    # --- .xlsx ---

    def _write_xlsx(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        with zipfile.ZipFile(source) as zf:
            infos = zf.infolist()
            data = {info.filename: zf.read(info.filename) for info in infos}
            package = Package(zf)
            workbook_part = next(
                (rel.target for rel in package.rels("").values() if rel.is_type("officeDocument")),
                "xl/workbook.xml",
            )
            sheet_parts = [
                rel.target for rel in package.rels(workbook_part).values() if rel.is_type("worksheet")
            ]
        changed: dict[str, etree._Element] = {}

        def parsed(name: str) -> etree._Element:
            if name not in changed:
                changed[name] = etree.fromstring(data[name], _PARSER)
            return changed[name]

        # Chữ hiển thị của mọi ô chữ: chuỗi trong công thức trùng giá trị ô phải được dịch theo ô
        self._cell_texts: set[str] = set()
        touched = False
        if "xl/sharedStrings.xml" in data:
            for si in parsed("xl/sharedStrings.xml").iter(_s("si")):
                touched |= self._translate_string_item(si, translate_fn)
        ordered_sheets = [p for p in sheet_parts if p in data] + sorted(
            n for n in data if _SHEET_PART_RE.match(n) and n not in sheet_parts
        )
        for name in ordered_sheets:
            for inline in parsed(name).iter(_s("is")):
                touched |= self._translate_string_item(inline, translate_fn)
        for name in sorted(n for n in data if _SHAPE_PART_RE.match(n)):
            before = len(self.warnings)
            root = parsed(name)
            snapshot = etree.tostring(root)
            translate_tree(root, translate_fn, self.warnings)
            touched |= etree.tostring(root) != snapshot or len(self.warnings) != before
        # Tên cột Excel Table phải khớp ô tiêu đề đã dịch; công thức tham chiếu cột theo tên mới
        column_renames: dict[str, dict[str, str]] = {}
        for name in sorted(n for n in data if _TABLE_PART_RE.match(n)):
            touched |= self._translate_table(parsed(name), translate_fn, column_renames)
        formula_parts = [workbook_part, *ordered_sheets, *sorted(n for n in data if _TABLE_PART_RE.match(n))]
        for name in formula_parts:
            touched |= self._translate_formulas(parsed(name), translate_fn, column_renames)
        if any(n.lower().endswith("vbaproject.bin") for n in data):
            self.warnings.append("Giữ nguyên tên sheet vì file có macro (VBA có thể gọi sheet theo tên)")
        else:
            touched |= self._translate_sheet_names(parsed(workbook_part), data, sheet_parts, translate_fn)
        if touched:
            self._enable_full_recalc(parsed(workbook_part))
            self._sync_app_titles(data, parsed, workbook_part)

        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as out:
            for info in infos:
                content = data[info.filename]
                if info.filename in changed:
                    content = etree.tostring(
                        changed[info.filename], xml_declaration=True, encoding="UTF-8", standalone=True,
                    )
                out.writestr(info, content)

    def _translate_string_item(self, item: etree._Element, translate_fn: TranslateFn) -> bool:
        """Dịch một ô chữ (``si`` của sharedStrings hoặc ``is`` của inline string). Trả về True nếu đổi."""
        runs: list[tuple[str, etree._Element | None]] = []
        direct = item.find(_s("t"))
        if direct is not None:
            runs.append((direct.text or "", None))
        for run in item.findall(_s("r")):
            runs.append((run.findtext(_s("t")) or "", run.find(_s("rPr"))))
        if not any(text.strip() for text, _ in runs):
            return False
        self._cell_texts.add("".join(text for text, _ in runs).strip())
        unit, formats = _encode_runs(runs)
        translated = translate_fn(unit)
        if translated == unit:
            return False
        if tags.validate(unit, translated):
            self.warnings.append("Giữ nguyên ô vì bản dịch sai tag: " + tags.strip_tags(unit)[:60])
            return False
        _rebuild_string_item(item, translated, formats)
        return True

    # --- Excel Table, công thức ---

    def _translate_table(
        self, table: etree._Element, translate_fn: TranslateFn, renames: dict[str, dict[str, str]],
    ) -> bool:
        """Đổi tên cột của Excel Table theo bản dịch ô tiêu đề (Excel yêu cầu hai bên khớp nhau)."""
        if table.get("headerRowCount", "1") == "0":
            return False
        columns = table.findall(f"{_s('tableColumns')}/{_s('tableColumn')}")
        old_names = [column.get("name", "") for column in columns]
        new_names = [
            (" ".join(tags.strip_tags(translate_fn(name)).split()) or name)
            if name.strip() in self._cell_texts else name
            for name in old_names
        ]
        if new_names == old_names:
            return False
        if len({name.casefold() for name in new_names}) != len(new_names):
            self.warnings.append(
                f"Giữ nguyên tên cột bảng '{table.get('displayName', '')}' vì bản dịch làm trùng tên cột — "
                "mở file kiểm tra lại bảng này"
            )
            return False
        for column, new_name in zip(columns, new_names):
            column.set("name", new_name)
        table_name = (table.get("displayName") or table.get("name") or "").casefold()
        renames[table_name] = {old.casefold(): new for old, new in zip(old_names, new_names) if old != new}
        return True

    def _translate_formulas(
        self, root: etree._Element, translate_fn: TranslateFn, renames: dict[str, dict[str, str]],
    ) -> bool:
        """Chữ trong công thức, danh sách chọn, định dạng có điều kiện đi theo bản dịch của ô.

        Chỉ dịch chuỗi ``"..."`` **trùng giá trị một ô chữ** (vd ``COUNTIF(B:B,"Đạt")``) — chuỗi khác (định
        dạng ``"dd/mm/yyyy"``, đơn vị của hàm) giữ nguyên. Danh sách chọn ``"a,b,c"`` dịch mọi lựa chọn.
        Tham chiếu cột Excel Table (``Bảng[Cột]``) đổi theo tên cột mới.
        """
        changed = False
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            local = etree.QName(element).localname
            if local in _FORMULA_TAGS and element.text:
                new_text = self._translate_formula(element.text, _is_list_validation(element), translate_fn, renames)
                if new_text != element.text:
                    element.text = new_text
                    changed = True
            elif local == "cfRule" and element.get("text", "").strip() in self._cell_texts:
                text = element.get("text", "")
                new_text = tags.strip_tags(translate_fn(text))
                if new_text.strip() and new_text != text:
                    element.set("text", new_text)
                    changed = True
        return changed

    def _translate_formula(
        self, formula: str, is_list: bool, translate_fn: TranslateFn, renames: dict[str, dict[str, str]],
    ) -> str:
        if is_list:
            literal = _LIST_LITERAL_RE.fullmatch(formula)
            if literal:
                return self._translate_list(formula, literal.group(1).replace('""', '"'), translate_fn)
        parts = []
        for part in _STRING_LITERAL_RE.split(formula):
            if len(part) >= 2 and part.startswith('"') and part.endswith('"'):
                value = part[1:-1].replace('""', '"')
                if value.strip() in self._cell_texts:
                    translated = tags.strip_tags(translate_fn(value))
                    if translated.strip():
                        part = '"' + translated.replace('"', '""') + '"'
            else:
                part = _rename_structured_refs(part, renames)
            parts.append(part)
        return "".join(parts)

    def _translate_list(self, formula: str, items_text: str, translate_fn: TranslateFn) -> str:
        """Danh sách chọn ``"Đạt,Không đạt"``: dịch từng lựa chọn (giá trị ô dùng cùng bản dịch)."""
        items = []
        for item in items_text.split(","):
            translated = tags.strip_tags(translate_fn(item)) if item.strip() else item
            if "," in translated or not translated.strip():
                self.warnings.append(f"Giữ nguyên danh sách chọn {formula[:60]} vì bản dịch có dấu phẩy")
                return formula
            items.append(translated)
        joined = ",".join(items)
        if len(joined) > _LIST_MAX_CHARS:
            self.warnings.append(f"Giữ nguyên danh sách chọn {formula[:60]} vì bản dịch quá 255 ký tự")
            return formula
        return '"' + joined.replace('"', '""') + '"'

    # --- Tên sheet ---

    def _translate_sheet_names(
        self,
        workbook: etree._Element,
        data: dict[str, bytes],
        sheet_parts: list[str],
        translate_fn: TranslateFn,
    ) -> bool:
        corpus = _reference_corpus(data)
        sheets = workbook.findall(f"{_s('sheets')}/{_s('sheet')}")
        used = {s.get("name", "").casefold() for s in sheets}
        changed = False
        for sheet in sheets:
            name = sheet.get("name", "")
            if not name.strip():
                continue
            if _is_referenced(name, corpus):
                # Không gửi đi dịch (prepare và apply cùng quyết định này vì cùng file gốc)
                self.warnings.append(
                    f"Giữ nguyên tên sheet '{name}' vì công thức/biểu đồ/liên kết đang tham chiếu tới nó"
                )
                continue
            translated = translate_fn(name)
            if translated == name:
                continue
            new_name = _sanitize_sheet_name(tags.strip_tags(translated), used - {name.casefold()})
            if new_name and new_name != name:
                used.discard(name.casefold())
                used.add(new_name.casefold())
                sheet.set("name", new_name)
                changed = True
        return changed

    @staticmethod
    def _enable_full_recalc(workbook: etree._Element) -> None:
        """Bắt Excel tính lại công thức khi mở (giá trị phụ thuộc chuỗi đã đổi)."""
        calc = workbook.find(_s("calcPr"))
        if calc is None:
            # Thứ tự theo schema: calcPr đứng sau definedNames / externalReferences / sheets
            calc = etree.Element(_s("calcPr"))
            anchor = None
            for tag in ("sheets", "functionGroups", "externalReferences", "definedNames"):
                found = workbook.find(_s(tag))
                anchor = found if found is not None else anchor
            if anchor is not None:
                anchor.addnext(calc)
            else:
                workbook.append(calc)
        calc.set("fullCalcOnLoad", "1")

    @staticmethod
    def _sync_app_titles(data: dict[str, bytes], parsed, workbook_part: str) -> None:
        """docProps/app.xml liệt kê tên sheet — cập nhật theo tên mới cho đồng bộ."""
        if "docProps/app.xml" not in data:
            return
        original = etree.fromstring(data[workbook_part], _PARSER)
        renames = {
            old.get("name"): new.get("name")
            for old, new in zip(original.iter(_s("sheet")), parsed(workbook_part).iter(_s("sheet")))
            if old.get("name") != new.get("name")
        }
        if not renames:
            return
        app = parsed("docProps/app.xml")
        for element in app.iter():
            if isinstance(element.tag, str) and element.tag.endswith("}lpstr") and element.text in renames:
                element.text = renames[element.text]

    # --- .xls không có LibreOffice ---

    def _write_xls_values(self, source: Path, output: Path, translate_fn: TranslateFn) -> None:
        import openpyxl
        import xlrd

        book = xlrd.open_workbook(str(source), formatting_info=True)
        workbook = openpyxl.Workbook()
        workbook.remove(workbook.active)
        used: set[str] = set()
        for sheet in book.sheets():
            title = _sanitize_sheet_name(tags.strip_tags(translate_fn(sheet.name)), used) or sheet.name
            used.add(title.casefold())
            target = workbook.create_sheet(title)
            for r in range(sheet.nrows):
                for c in range(sheet.ncols):
                    cell = sheet.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_TEXT and cell.value.strip():
                        target.cell(r + 1, c + 1, translate_fn(cell.value))
                    elif cell.ctype not in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        target.cell(r + 1, c + 1, cell.value)
            for rlo, rhi, clo, chi in sheet.merged_cells:
                target.merge_cells(start_row=rlo + 1, start_column=clo + 1, end_row=rhi, end_column=chi)
        workbook.save(str(output))
        self.warnings.append(
            "File .xls: máy không có LibreOffice nên chỉ giữ được giá trị ô và ô gộp (mất định dạng, công thức, ảnh)"
        )

    # --- Kiểm tra ---

    def verify(self, source: Path, output: Path) -> list[str]:
        """So số công thức, ô gộp, sheet, hyperlink, đối tượng vẽ giữa file gốc và file đích."""
        if source.suffix.lower() == ".xls":
            return []
        before = count_tags(source, _VERIFY_PART_RE, _INVARIANT_TAGS)
        after = count_tags(output, _VERIFY_PART_RE, _INVARIANT_TAGS)
        return [f"Số {label} thay đổi: {before[label]} → {after[label]}" for label in _INVARIANT_TAGS
                if before[label] != after[label]]


# --- Hàm phụ ---


def _rpr_key(rpr: etree._Element | None) -> str:
    return etree.tostring(rpr, method="c14n").decode() if rpr is not None and len(rpr) else ""


def _encode_runs(runs: list[tuple[str, etree._Element | None]]) -> tuple[str, dict[str, etree._Element | None]]:
    """Chuỗi có tag của một ô rich text: đoạn có định dạng khác định dạng nền → ``⟦n⟧…⟦/n⟧``."""
    weights: Counter[str] = Counter()
    sample: dict[str, etree._Element | None] = {}
    for text, rpr in runs:
        if text.strip():
            weights[_rpr_key(rpr)] += len(text)
            sample.setdefault(_rpr_key(rpr), rpr)
    base = weights.most_common(1)[0][0]
    formats: dict[str, etree._Element | None] = {"": sample[base]}
    out: list[str] = []
    open_key: str | None = None
    for text, rpr in runs:
        key = _rpr_key(rpr)
        escaped = tags.escape_literal(text)
        if not text.strip():
            out.append(escaped)
            continue
        if key == base:
            if open_key is not None:
                out.append(f"⟦/{len(formats) - 1}⟧")
                open_key = None
            out.append(escaped)
            continue
        if key != open_key:
            if open_key is not None:
                out.append(f"⟦/{len(formats) - 1}⟧")
            formats[str(len(formats))] = rpr
            out.append(f"⟦{len(formats) - 1}⟧")
            open_key = key
        out.append(escaped)
    if open_key is not None:
        out.append(f"⟦/{len(formats) - 1}⟧")
    return "".join(out), formats


def _text_element(text: str) -> etree._Element:
    element = etree.Element(_s("t"))
    element.text = text
    if text != text.strip():
        element.set(_XML_SPACE, "preserve")
    return element


def _rebuild_string_item(item: etree._Element, translated: str, formats: dict[str, etree._Element | None]) -> None:
    """Ghi bản dịch vào ``si``/``is``: xóa chữ cũ và phiên âm ``rPh``, giữ ``phoneticPr``."""
    phonetic_pr = item.find(_s("phoneticPr"))
    for child in list(item):
        item.remove(child)
    tokens = tags.tokenize(translated)
    plain = all(t.kind == "text" for t in tokens) and formats.get("") is None
    if plain:
        text = "".join(t.value for t in tokens).replace("〚", tags.TAG_OPEN).replace("〛", tags.TAG_CLOSE)
        item.append(_text_element(text))
    else:
        stack: list[etree._Element | None] = [formats.get("")]
        for token in tokens:
            if token.kind == "open":
                stack.append(formats.get(token.value))
            elif token.kind == "close":
                stack.pop()
            elif token.kind == "text" and token.value:
                run = etree.SubElement(item, _s("r"))
                if stack[-1] is not None:
                    run.append(copy.deepcopy(stack[-1]))
                text = token.value.replace("〚", tags.TAG_OPEN).replace("〛", tags.TAG_CLOSE)
                run.append(_text_element(text))
    if phonetic_pr is not None:
        item.append(phonetic_pr)


def _reference_corpus(data: dict[str, bytes]) -> str:
    """Text và giá trị thuộc tính (đã giải mã entity) của các part có thể chứa tham chiếu tới sheet.

    Không tìm trên XML thô: chữ có dấu trong công thức có thể được ghi dạng ``&#7919;``.
    """
    chunks: list[str] = []
    for name, content in data.items():
        if not _REFERENCE_PART_RE.match(name):
            continue
        try:
            root = etree.fromstring(content)
        except etree.XMLSyntaxError:
            chunks.append(content.decode("utf-8", errors="replace"))
            continue
        for element in root.iter():
            if element.text:
                chunks.append(element.text)
            chunks.extend(element.attrib.values())
    return "\n".join(chunks).casefold()


def _is_referenced(name: str, corpus: str) -> bool:
    """Tên sheet có xuất hiện dạng tham chiếu (``Tên!A1`` hoặc ``'Tên'!A1``) trong các part liên quan."""
    lowered = name.casefold()
    quoted = "'" + lowered.replace("'", "''") + "'!"
    return f"{lowered}!" in corpus or quoted in corpus


def _is_list_validation(element: etree._Element) -> bool:
    """Phần tử công thức thuộc ``formula1`` của data validation kiểu danh sách (kể cả nhánh x14)."""
    local = etree.QName(element).localname
    parent = element.getparent()
    if local != "formula1" and not (local == "f" and parent is not None and etree.QName(parent).localname == "formula1"):
        return False
    node = parent
    while node is not None:
        if etree.QName(node).localname == "dataValidation":
            return node.get("type") == "list"
        node = node.getparent()
    return False


def _matching_bracket(text: str, start: int) -> int | None:
    """Vị trí ``]`` đóng ngoặc mở tại ``start`` (``'`` escape ký tự kế tiếp trong tham chiếu bảng)."""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "'":
            index += 2
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _rename_structured_refs(text: str, renames: dict[str, dict[str, str]]) -> str:
    """Đổi tên cột trong tham chiếu Excel Table: ``Bảng[Cột]``, ``Bảng[[#This Row],[Cột]]``, ``Bảng[[A]:[B]]``."""
    if not renames:
        return text

    def rename(spec: str, mapping: dict[str, str]) -> str:
        name = _STRUCTURED_UNESCAPE_RE.sub(r"\1", spec)
        new = mapping.get(name.casefold())
        return _STRUCTURED_ESCAPE_RE.sub(r"'\1", new) if new is not None and not name.startswith("#") else spec

    out: list[str] = []
    position = 0
    for match in _TABLE_REF_RE.finditer(text):
        mapping = renames.get(match.group(1).casefold())
        if match.start() < position or mapping is None:
            continue
        start = match.end() - 1
        end = _matching_bracket(text, start)
        if end is None:
            continue
        inner = text[start + 1:end]
        if inner.startswith("["):
            inner = _STRUCTURED_ITEM_RE.sub(lambda m: "[" + rename(m.group(1), mapping) + "]", inner)
        else:
            inner = rename(inner, mapping)
        out.append(text[position:start + 1] + inner)
        position = end
    out.append(text[position:])
    return "".join(out)


def _sanitize_sheet_name(name: str, used: set[str]) -> str:
    """Tên sheet hợp lệ với Excel: bỏ ký tự cấm, ≤ 31 ký tự, không bắt đầu/kết thúc bằng ``'``,
    không trùng (không phân biệt hoa thường) với ``used``."""
    cleaned = _INVALID_SHEET_CHARS.sub("", " ".join(name.split())).strip("'").strip()
    cleaned = cleaned[:_SHEET_NAME_MAX].strip()
    if not cleaned:
        return ""
    candidate, counter = cleaned, 2
    while candidate.casefold() in used:
        suffix = f" ({counter})"
        candidate = cleaned[: _SHEET_NAME_MAX - len(suffix)].rstrip() + suffix
        counter += 1
    return candidate
