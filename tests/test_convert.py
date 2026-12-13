"""Test điều phối convert/scan và CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("docx")

from lazydoc_core import cli  # noqa: E402
from lazydoc_core.convert import convert_file, output_paths, scan_paths  # noqa: E402
from tests.readers.docx_factory import build_rich_docx  # noqa: E402


@pytest.fixture()
def source(tmp_path: Path) -> Path:
    return build_rich_docx(tmp_path / "Báo cáo Q3.docx")


def test_convert_writes_md_and_assets_next_to_source(source: Path) -> None:
    result = convert_file(source)
    assert result["ok"] is True, result
    md_path = source.parent / "lazydoc-output" / "Báo cáo Q3.docx.md"
    assert result["output"] == str(md_path)
    text = md_path.read_text(encoding="utf-8")
    assert text.startswith('---\nsource: "Báo cáo Q3.docx"\nformat: "docx"\npages:') or text.startswith(
        '---\nsource: "Báo cáo Q3.docx"\nformat: "docx"\ntables:'
    )
    assert "## Chương 1: Tổng quan" in text
    assert "[trang chủ](https://example.com/bao-cao)" in text
    assert "![](<Báo cáo Q3.docx.assets/image001.png>)" in text
    assert "[^1]: Số liệu chưa kiểm toán." in text
    assert (md_path.parent / "Báo cáo Q3.docx.assets" / "image001.png").exists()
    assert result["images"] == 1
    assert result["est_tokens"] > 0
    assert {"level": 2, "title": "Chương 1: Tổng quan"}.items() <= result["outline"][2].items()


def test_parts_plan_only_for_large_documents(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lazydoc_core.markdown import parts

    assert "parts" not in convert_file(source)
    monkeypatch.setattr(parts, "PARTS_THRESHOLD_TOKENS", 10)
    monkeypatch.setattr(parts, "PART_MAX_TOKENS", 60)
    monkeypatch.setattr(parts.plan_parts, "__defaults__", (60, parts.PART_MAX_LINES))
    result = convert_file(source)
    plan = result["parts"]
    assert len(plan) > 1
    assert plan[0]["part"] == 1 and plan[0]["start_line"] == 1
    total_lines = Path(str(result["output"])).read_text(encoding="utf-8").count("\n")
    assert plan[-1]["end_line"] == total_lines


def test_long_narrow_sheet_split_by_lines(tmp_path: Path) -> None:
    """Tái hiện: CSV 2000 hàng ngắn (< ngưỡng token) dài hơn 2000 dòng → trước đây không có ``parts``,
    Read mặc định chỉ đọc 2000 dòng đầu."""
    from lazydoc_core.markdown import parts

    path = tmp_path / "dai.csv"
    path.write_text("Mã,Số\n" + "".join(f"M{i},{i}\n" for i in range(2000)), encoding="utf-8")
    result = convert_file(path)
    assert result["est_tokens"] < parts.PART_MAX_TOKENS
    plan = result["parts"]
    assert len(plan) >= 2
    assert all(p["end_line"] - p["start_line"] + 1 <= parts.PART_MAX_LINES for p in plan)
    assert plan[-1]["table_header"] == "| Mã | Số |\n| --- | --- |"


def test_large_sheet_gets_table_stats(tmp_path: Path) -> None:
    """Bảng lớn kèm thống kê để Claude không phải tự viết script đếm/cộng (bị chặn quyền)."""
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "hop-dong.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Hợp đồng"
    sheet.append(["Mã", "Giá trị", "Trạng thái"])
    for i in range(1, 101):
        sheet.append([f"HD-{i:03d}", i, "Hủy" if i == 42 else "Đang thực hiện"])
    workbook.save(path)

    result = convert_file(path)
    assert result["ok"] is True, result
    stats = result["table_stats"]
    assert stats[0]["section"] == "Hợp đồng" and stats[0]["rows"] == 100
    status = next(c for c in stats[0]["columns"] if c["name"] == "Trạng thái")
    assert status["counts"] == [["Đang thực hiện", 99], ["Hủy", 1]]
    assert "table_stats" not in convert_file(build_rich_docx(tmp_path / "nho.docx"))


def test_convert_twice_overwrites_without_leftovers(source: Path) -> None:
    convert_file(source)
    second = convert_file(source)
    assert second["ok"] is True
    out_dir = source.parent / "lazydoc-output"
    assert sorted(p.name for p in out_dir.iterdir()) == ["Báo cáo Q3.docx.assets", "Báo cáo Q3.docx.md"]


def test_convert_custom_out_dir(source: Path, tmp_path: Path) -> None:
    result = convert_file(source, tmp_path / "ra")
    assert Path(str(result["output"])).parent == (tmp_path / "ra").resolve()


def test_convert_unsupported_and_missing(tmp_path: Path) -> None:
    txt = tmp_path / "a.txt"
    txt.write_bytes(b"x")
    assert "chưa được hỗ trợ" in str(convert_file(txt)["error"])
    assert convert_file(tmp_path / "khong-co.docx")["error"] == "Không tìm thấy file."


def test_convert_corrupt_file_reports_error_and_cleans_staging(tmp_path: Path) -> None:
    broken = tmp_path / "hong.docx"
    broken.write_bytes(b"khong phai zip")
    result = convert_file(broken)
    assert result["ok"] is False
    assert str(result["error"]).startswith("Không đọc được file")
    out_dir = tmp_path / "lazydoc-output"
    assert not out_dir.exists() or not any(out_dir.iterdir())


def test_output_names_keep_extension_to_avoid_collision(tmp_path: Path) -> None:
    md_a, _ = output_paths(tmp_path / "a.docx", tmp_path)
    md_b, _ = output_paths(tmp_path / "a.xlsx", tmp_path)
    assert md_a != md_b


def test_scan_lists_documents_and_skips_noise(tmp_path: Path) -> None:
    for name in ("b.docx", "a.txt", "~$b.docx", "ghi-chu.png", ".an.docx"):  # txt: chưa hỗ trợ
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "lazydoc-output").mkdir()
    (tmp_path / "lazydoc-output" / "b.docx.md").write_text("x", encoding="utf-8")
    (tmp_path / "thu-muc-con").mkdir()
    (tmp_path / "thu-muc-con" / "c.docx").write_bytes(b"x")

    names = [f["name"] for f in scan_paths([tmp_path])]
    assert names == ["a.txt", "b.docx", "ghi-chu.png"]
    assert [f["supported"] for f in scan_paths([tmp_path])] == [False, True, True]
    assert [f["name"] for f in scan_paths([tmp_path], recursive=True)] == ["a.txt", "b.docx", "ghi-chu.png", "c.docx"]


def test_cli_convert_json(source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["convert", str(source), str(tmp_path / "thieu.docx"), "--out", str(tmp_path / "ra")])
    out = capsys.readouterr().out
    report = json.loads(out)
    assert code == 1
    assert report["ok_count"] == 1 and report["fail_count"] == 1 and report["exit_code"] == 1
    # JSON một dòng: bản thụt lề dài gấp đôi, đọc vào ngữ cảnh Claude mỗi lần chạy (bench/summarize)
    assert len(out.strip().splitlines()) == 1


def test_cli_convert_read_groups_only_for_large_total(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tổng nội dung lớn (dù từng file nhỏ) → kế hoạch đọc ``read_groups`` để không bỏ file nào."""
    from lazydoc_core.markdown import parts

    other = build_rich_docx(tmp_path / "khac.docx")
    assert cli.main(["convert", str(source), str(other)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total_est_tokens"] == sum(r["est_tokens"] for r in report["results"])
    assert "read_groups" not in report

    monkeypatch.setattr(parts, "READ_ALONE_MAX_TOKENS", 10)
    assert cli.main(["convert", str(source), str(other)]) == 0
    report = json.loads(capsys.readouterr().out)
    files = [item["file"] for group in report["read_groups"] for item in group["items"]]
    assert files == [r["output"] for r in report["results"]]


def test_cli_convert_accepts_directory(source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Người dùng nói "tất cả file trong thư mục" → convert thẳng thư mục, không cần lượt ``scan`` riêng."""
    folder = source.parent
    (folder / "bang.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (folder / "~$tam.docx").write_bytes(b"x")
    (folder / "ghi-chu.xyz").write_text("x", encoding="utf-8")
    sub = folder / "thu-muc-con"
    sub.mkdir()
    (sub / "khac.csv").write_text("c\n3\n", encoding="utf-8")

    assert cli.main(["convert", str(folder)]) == 0
    names = sorted(Path(r["source"]).name for r in json.loads(capsys.readouterr().out)["results"])
    assert names == ["Báo cáo Q3.docx", "bang.csv"]

    assert cli.main(["convert", str(folder), "--recursive"]) == 0
    names = sorted(Path(r["source"]).name for r in json.loads(capsys.readouterr().out)["results"])
    assert names == ["Báo cáo Q3.docx", "bang.csv", "khac.csv"]


def test_bootstrap_forwards_args_in_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Tham số sau tên lệnh (file, --out) phải tới CLI đúng thứ tự."""
    from lazydoc_core import bootstrap

    captured: dict[str, list[str]] = {}
    monkeypatch.setattr(bootstrap, "cmd_forward", lambda data_dir, args: captured.setdefault("args", args) and 0)
    bootstrap.main(["--data", str(tmp_path), "convert", "a b.docx", "c.docx", "--out", "ra"])
    assert captured["args"] == ["convert", "a b.docx", "c.docx", "--out", "ra"]
