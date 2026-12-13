"""Test XlsxWriter — mỗi lỗi X1–X4 của writer tool cũ có một test tái hiện."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from lxml import etree  # noqa: E402
from openpyxl.cell.rich_text import CellRichText, TextBlock  # noqa: E402
from openpyxl.cell.text import InlineFont  # noqa: E402

from lazydoc_core.writers.xlsx_writer import S_NS, XlsxWriter, _sanitize_sheet_name  # noqa: E402
from tests.writers.test_docx_writer import translate_file, upper_keep_tags  # noqa: E402

EXCEL_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "excel" / "sample.xlsx"
LONG_SHEET = "Kế hoạch triển khai năm 2026"


def _s(tag: str) -> str:
    return f"{{{S_NS}}}{tag}"


def _part(path: Path, name: str) -> etree._Element:
    with zipfile.ZipFile(path) as zf:
        return etree.fromstring(zf.read(name))


def _patch_zip(path: Path, name: str, edit) -> None:
    with zipfile.ZipFile(path) as zf:
        items = {i.filename: zf.read(i.filename) for i in zf.infolist()}
    items[name] = edit(items[name].decode("utf-8")).encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item_name, content in items.items():
            zf.writestr(item_name, content)


def build_workbook(path: Path) -> Path:
    """Workbook phủ X1–X4: rich text, furigana, công thức tham chiếu sheet khác, sheet không bị tham chiếu,
    tên sheet dài, ô gộp, inline string."""
    wb = openpyxl.Workbook()
    data = wb.active
    data.title = "Dữ liệu"
    data["A1"] = "Tổng doanh thu"
    data["B1"] = 100
    data["A2"] = "売上"
    report = wb.create_sheet("Báo cáo")
    report["A1"] = "='Dữ liệu'!B1*2"
    report["A2"] = CellRichText("Doanh thu ", TextBlock(InlineFont(b=True), "tăng mạnh"), " trong quý")
    report["A3"] = "Khu vực"
    report.merge_cells("A3:B3")
    notes = wb.create_sheet("Ghi chú")
    notes["A1"] = "Ghi chú chung"
    wb.create_sheet(LONG_SHEET)["A1"] = "Kế hoạch"
    wb.save(path)

    # openpyxl ghi mọi chuỗi thành inline string (không có sharedStrings) — file Excel thật dùng
    # sharedStrings và được phủ ở test_real_workbook_shapes_and_chart.
    # Furigana cho "売上" (openpyxl không ghi rPh; chữ Nhật được ghi dạng mã ký tự) + một ô inline tay
    _patch_zip(path, "xl/worksheets/sheet1.xml", lambda xml: xml.replace(
        "<t>&#22770;&#19978;</t></is>",
        '<t>売上</t><rPh sb="0" eb="2"><t>ウリアゲ</t></rPh><phoneticPr fontId="1"/></is>'))
    _patch_zip(path, "xl/worksheets/sheet3.xml", lambda xml: xml.replace(
        "</sheetData>",
        '<row r="9"><c r="A9" t="inlineStr"><is><t>Chuỗi nội tuyến</t></is></c></row></sheetData>'))
    return path


def fake(text: str) -> str:
    return "Revenue" if text == "売上" else upper_keep_tags(text)


@pytest.fixture()
def translated(tmp_path: Path) -> tuple[Path, Path, dict]:
    source = build_workbook(tmp_path / "Bảng.xlsx")
    result = translate_file(source, fake)
    return source, Path(result["output"]), result


def _strings(output: Path, part: str = "xl/sharedStrings.xml", tag: str = "si") -> dict[str, etree._Element]:
    """Chữ hiển thị (bỏ phiên âm) → phần tử ô chữ (``si`` của sharedStrings, ``is`` của inline string)."""
    root = _part(output, part)
    return {"".join(t.text or "" for t in item.iter(_s("t")) if t.getparent().tag != _s("rPh")): item
            for item in root.iter(_s(tag))}


def test_output_opens_and_invariants(translated) -> None:
    source, output, result = translated
    assert output.name == "Bảng.en.xlsx"
    assert XlsxWriter().verify(source, output) == []
    workbook = openpyxl.load_workbook(output)  # mở lại được
    assert workbook["Dữ liệu"]["A1"].value == "TỔNG DOANH THU"


def test_x1_rich_text_one_unit_formatting_kept(translated) -> None:
    _, output, _ = translated
    si = _strings(output, "xl/worksheets/sheet2.xml", "is")["DOANH THU TĂNG MẠNH TRONG QUÝ"]
    runs = [(r.findtext(_s("t")), r.find(f"{_s('rPr')}/{_s('b')}") is not None) for r in si.iter(_s("r"))]
    assert runs == [("DOANH THU ", False), ("TĂNG MẠNH", True), (" TRONG QUÝ", False)]


def test_x2_furigana_not_translated_and_removed(translated) -> None:
    _, output, _ = translated
    si = _strings(output, "xl/worksheets/sheet1.xml", "is")["Revenue"]
    assert si.find(_s("rPh")) is None
    assert si.find(_s("phoneticPr")) is not None
    assert "ウリアゲ" not in etree.tostring(_part(output, "xl/worksheets/sheet1.xml"), encoding="unicode")


def test_x3_formula_untouched(translated) -> None:
    _, output, _ = translated
    formulas = [f.text for f in _part(output, "xl/worksheets/sheet2.xml").iter(_s("f"))]
    assert formulas == ["'Dữ liệu'!B1*2"]
    calc = _part(output, "xl/workbook.xml").find(_s("calcPr"))
    assert calc is not None and calc.get("fullCalcOnLoad") == "1"


def test_x4_sheet_names(translated) -> None:
    _, output, result = translated
    names = [s.get("name") for s in _part(output, "xl/workbook.xml").iter(_s("sheet"))]
    assert names[0] == "Dữ liệu"  # bị công thức tham chiếu → giữ nguyên
    assert any("Dữ liệu" in w for w in result["warnings"])
    assert names[1] == "BÁO CÁO" and names[2] == "GHI CHÚ"
    assert names[3] == "KẾ HOẠCH TRIỂN KHAI NĂM 2026" and len(names[3]) <= 31
    # Đồng bộ docProps/app.xml được kiểm ở file Excel thật (openpyxl không ghi TitlesOfParts)


def _titles(path: Path) -> list[str]:
    return [e.text for e in _part(path, "docProps/app.xml").iter() if str(e.tag).endswith("}lpstr")]


def test_inline_string_and_merge(translated) -> None:
    _, output, _ = translated
    sheet = _part(output, "xl/worksheets/sheet3.xml")
    assert [t.text for t in sheet.iter(_s("t"))] == ["GHI CHÚ CHUNG", "CHUỖI NỘI TUYẾN"]
    assert [m.get("ref") for m in _part(output, "xl/worksheets/sheet2.xml").iter(_s("mergeCell"))] == ["A3:B3"]


@pytest.mark.parametrize(
    ("name", "used", "expected"),
    [
        ("Báo cáo: Q1/Q2 [nháp]", set(), "Báo cáo Q1Q2 nháp"),
        ("'Ghi chú'", set(), "Ghi chú"),
        ("A" * 40, set(), "A" * 31),
        ("Data", {"data"}, "Data (2)"),
        ("[]*?", set(), ""),
    ],
)
def test_sanitize_sheet_name(name: str, used: set[str], expected: str) -> None:
    assert _sanitize_sheet_name(name, used) == expected


def test_real_workbook_shapes_and_chart(tmp_path: Path) -> None:
    if not EXCEL_SAMPLE.exists():
        pytest.skip("Chưa có file Excel mẫu")
    source = tmp_path / EXCEL_SAMPLE.name
    source.write_bytes(EXCEL_SAMPLE.read_bytes())
    result = translate_file(source)
    output = Path(result["output"])
    assert XlsxWriter().verify(source, output) == []
    shapes = [t.text for t in _part(output, "xl/drawings/drawing1.xml").iter(
        "{http://schemas.openxmlformats.org/drawingml/2006/main}t")]
    assert shapes == ["STEP 1", "STEP 2", "STEP 3"]
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
        assert before.read("xl/charts/chart1.xml") == after.read("xl/charts/chart1.xml")
    names = [s.get("name") for s in _part(output, "xl/workbook.xml").iter(_s("sheet"))]
    assert names == ["SHEET1", "Sheet2"]  # Sheet2 bị biểu đồ tham chiếu
    assert "SHEET1" in _titles(output) and "Sheet1" not in _titles(output)
    rich = _strings(output)["TEST 1 SAMPLE"]
    assert len(rich.findall(_s("r"))) == 2


# --- Chữ trong công thức / danh sách chọn / định dạng có điều kiện phải khớp với ô đã dịch ---
# Tái hiện: ô "Đạt" được dịch nhưng =COUNTIF(B2:B6,"Đạt") giữ nguyên → Excel tính lại khi mở (fullCalcOnLoad)
# ra 0, không báo; danh sách chọn vẫn là tiếng gốc.


def _status_workbook(path: Path, with_table: bool = False) -> Path:
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.worksheet.table import Table

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Kết quả"
    ws.append(["Tên", "Kết quả"])
    for i in range(5):
        ws.append([f"Nhân viên {i}", "Đạt" if i % 2 else "Không đạt"])
    ws["D1"] = "Số đạt"
    ws["D2"] = '=COUNTIF(B2:B6,"Đạt")'
    ws["D3"] = '=IF(B2="Không đạt","Cần đào tạo","")&TEXT(TODAY(),"dd/mm/yyyy")'
    validation = DataValidation(type="list", formula1='"Đạt,Không đạt,Chưa đánh giá"')
    ws.add_data_validation(validation)
    validation.add("B2:B6")
    ws.conditional_formatting.add(
        "B2:B6", CellIsRule(operator="equal", formula=['"Không đạt"'], fill=PatternFill("solid", "FFC7CE")),
    )
    if with_table:
        ws.add_table(Table(displayName="BangKQ", ref="A1:B6"))
        ws["E2"] = '=COUNTIF(BangKQ[Kết quả],"Đạt")'
        ws["E3"] = "=BangKQ[[#This Row],[Tên]]"
    wb.save(path)
    return path


def _cell_formula(output: Path, ref: str) -> str:
    sheet = _part(output, "xl/worksheets/sheet1.xml")
    cell = next(c for c in sheet.iter(_s("c")) if c.get("r") == ref)
    return cell.findtext(_s("f"))


def test_formula_literals_follow_translated_cells(tmp_path: Path) -> None:
    output = Path(translate_file(_status_workbook(tmp_path / "kq.xlsx"))["output"])
    assert _cell_formula(output, "D2") == 'COUNTIF(B2:B6,"ĐẠT")'
    # Chữ trùng ô đã dịch → dịch theo; chữ không phải giá trị ô (chuỗi định dạng, chữ hiển thị riêng) giữ nguyên
    assert _cell_formula(output, "D3") == 'IF(B2="KHÔNG ĐẠT","Cần đào tạo","")&TEXT(TODAY(),"dd/mm/yyyy")'


def test_validation_list_and_conditional_format_translated(tmp_path: Path) -> None:
    output = Path(translate_file(_status_workbook(tmp_path / "kq.xlsx"))["output"])
    sheet = _part(output, "xl/worksheets/sheet1.xml")
    # Mọi lựa chọn của danh sách đều được dịch, kể cả lựa chọn chưa có ô nào dùng
    assert sheet.findtext(f".//{_s('dataValidation')}/{_s('formula1')}") == '"ĐẠT,KHÔNG ĐẠT,CHƯA ĐÁNH GIÁ"'
    assert sheet.findtext(f".//{_s('cfRule')}/{_s('formula')}") == '"KHÔNG ĐẠT"'


def test_table_columns_renamed_with_structured_references(tmp_path: Path) -> None:
    """Tái hiện: ô tiêu đề Excel Table được dịch nhưng tên cột của bảng giữ nguyên → lệch nhau."""
    output = Path(translate_file(_status_workbook(tmp_path / "kq.xlsx", with_table=True))["output"])
    table = _part(output, "xl/tables/table1.xml")
    assert [c.get("name") for c in table.iter(_s("tableColumn"))] == ["TÊN", "KẾT QUẢ"]
    assert _cell_formula(output, "E2") == 'COUNTIF(BangKQ[KẾT QUẢ],"ĐẠT")'
    assert _cell_formula(output, "E3") == "BangKQ[[#This Row],[TÊN]]"


def test_macro_workbook_keeps_sheet_names(tmp_path: Path) -> None:
    """File có macro: VBA có thể gọi Sheets("Tên") → đổi tên sheet làm hỏng macro."""
    source = build_workbook(tmp_path / "Bảng.xlsm")
    with zipfile.ZipFile(source, "a") as zf:
        zf.writestr("xl/vbaProject.bin", b"fake-vba")
    result = translate_file(source, fake)
    names = [s.get("name") for s in _part(Path(result["output"]), "xl/workbook.xml").iter(_s("sheet"))]
    assert names == ["Dữ liệu", "Báo cáo", "Ghi chú", LONG_SHEET]
    assert any("macro" in w for w in result["warnings"])
