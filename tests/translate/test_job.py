"""Test luồng dịch prepare → (Claude dịch) → status → apply với writer văn bản."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lazydoc_core import cli
from lazydoc_core.translate import job
from tests.readers.test_csv_reader import to_cp1258


def _translate_all(result: dict, fake=lambda s: f"[EN] {s}") -> None:
    """Giả lập Claude: dịch mọi batch còn thiếu bằng hàm ``fake``."""
    for pending in result["pending"]:
        source = json.loads(Path(pending["src"]).read_text(encoding="utf-8"))
        Path(pending["tgt"]).write_text(
            json.dumps({u["id"]: fake(u["src"]) for u in source["units"]}, ensure_ascii=False), encoding="utf-8",
        )


@pytest.fixture()
def txt(tmp_path: Path) -> Path:
    path = tmp_path / "Ghi chú.txt"
    path.write_text("Đoạn một\ndòng hai.\n\nĐoạn một\ndòng hai.\n\n12.345\n\nhttps://example.com\n\nKết thúc.\n",
                    encoding="utf-8")
    return path


def test_prepare_dedups_masks_and_batches(txt: Path) -> None:
    result = job.prepare(txt, "en", brief="Ghi chú nội bộ", batch_chars=10)
    assert result["resumed"] is False
    assert result["units"] == 4  # đoạn trùng chỉ tính 1 lần
    assert result["to_translate"] == 2 and result["skipped"] == 2
    assert result["batches_total"] == 2  # giới hạn 10 ký tự → mỗi đoạn một batch
    assert result["output"].endswith("Ghi chú.en.txt")
    first = json.loads(Path(result["pending"][0]["src"]).read_text(encoding="utf-8"))
    assert first["brief"] == "Ghi chú nội bộ" and first["target_lang"] == "en"
    assert first["units"] == [{"id": "u00001", "src": "Đoạn một\ndòng hai."}]


def test_full_flow_and_output(txt: Path) -> None:
    prepared = job.prepare(txt, "en")
    assert prepared["ready"] is False
    _translate_all(prepared)
    assert job.status(Path(prepared["work_dir"]))["ready"] is True
    applied = job.apply(Path(prepared["work_dir"]))
    assert applied["missing_units"] == 0
    output = Path(applied["output"]).read_text(encoding="utf-8")
    assert output == (
        "[EN] Đoạn một\ndòng hai.\n\n[EN] Đoạn một\ndòng hai.\n\n12.345\n\nhttps://example.com\n\n[EN] Kết thúc.\n"
    )


def test_resume_reuses_work_dir_and_fresh_resets(txt: Path) -> None:
    first = job.prepare(txt, "en", batch_chars=10)
    Path(first["pending"][0]["tgt"]).write_text(json.dumps({"u00001": "Paragraph one\nline two."}), encoding="utf-8")
    again = job.prepare(txt, "en", batch_chars=10)
    assert again["resumed"] is True and again["batches_done"] == 1
    fresh = job.prepare(txt, "en", batch_chars=10, fresh=True)
    assert fresh["batches_done"] == 0


def test_status_reports_bad_translations(tmp_path: Path) -> None:
    source = tmp_path / "a.txt"
    source.write_text("Một\n\nHai\n\nBa\n", encoding="utf-8")
    prepared = job.prepare(source, "en")
    tgt = Path(prepared["pending"][0]["tgt"])
    tgt.write_text(json.dumps({"u00001": "One", "u00002": "", "u00099": "?"}), encoding="utf-8")
    batch = job.status(Path(prepared["work_dir"]))["batches"][0]
    assert batch["state"] == "incomplete"
    assert "u00099: id không có trong batch" in batch["errors"]
    assert "u00002: thiếu bản dịch" in batch["errors"]
    assert "u00003: thiếu bản dịch" in batch["errors"]

    tgt.write_text("{hỏng", encoding="utf-8")
    assert job.status(Path(prepared["work_dir"]))["batches"][0]["state"] == "invalid"


def test_apply_requires_complete_unless_partial(txt: Path) -> None:
    prepared = job.prepare(txt, "en", batch_chars=10)
    Path(prepared["pending"][0]["tgt"]).write_text(json.dumps({"u00001": "Paragraph one\nline two."}), encoding="utf-8")
    with pytest.raises(job.TranslateError, match="chưa dịch xong"):
        job.apply(Path(prepared["work_dir"]))
    applied = job.apply(Path(prepared["work_dir"]), allow_partial=True)
    assert applied["partial"] is True and applied["missing_units"] == 1
    assert "Kết thúc." in Path(applied["output"]).read_text(encoding="utf-8")


def test_apply_refuses_changed_source(txt: Path) -> None:
    prepared = job.prepare(txt, "en")
    _translate_all(prepared)
    txt.write_text("Nội dung khác\n", encoding="utf-8")
    with pytest.raises(job.TranslateError, match="đã thay đổi"):
        job.apply(Path(prepared["work_dir"]))


def test_glossary_embedded_per_batch_and_checked(tmp_path: Path) -> None:
    source = tmp_path / "a.txt"
    source.write_text("Doanh thu tăng.\n\nHợp đồng mới.\n", encoding="utf-8")
    prepared = job.prepare(source, "en", glossary={"doanh thu": "revenue", "máy chủ": "server"}, batch_chars=5)
    batches = [json.loads(Path(p["src"]).read_text(encoding="utf-8")) for p in prepared["pending"]]
    assert batches[0]["glossary"] == {"doanh thu": "revenue"}
    assert batches[1]["glossary"] == {}
    _translate_all(prepared, fake=lambda s: "Sales went up." if "Doanh" in s else "New contract.")
    warnings = job.status(Path(prepared["work_dir"]))["batches"][0]["glossary_warnings"]
    assert warnings == ["u00001: chưa dùng thuật ngữ 'doanh thu' → 'revenue'"]


def test_glossary_word_forms_not_flagged(tmp_path: Path) -> None:
    """Thuật ngữ đích dùng ở dạng số nhiều ("companies") không bị báo là bỏ sót "company"."""
    source = tmp_path / "a.txt"
    source.write_text("Các công ty đã ký.", encoding="utf-8")
    prepared = job.prepare(source, "en", glossary={"công ty": "company"})
    _translate_all(prepared, fake=lambda s: "The companies have signed.")
    assert "glossary_warnings" not in job.status(Path(prepared["work_dir"]))["batches"][0]


def test_usage_estimate_for_pending_batches(txt: Path) -> None:
    """Guide phải hỏi xác nhận trước khi dịch nhiều batch — cần số liệu để báo người dùng (Claude không
    được tự viết script đếm ký tự)."""
    prepared = job.prepare(txt, "en", batch_chars=10)
    units = json.loads((Path(prepared["work_dir"]) / "manifest.json").read_text(encoding="utf-8"))["units"]
    assert prepared["pending_chars"] == sum(len(u["src"]) for u in units if u["translate"])
    assert prepared["est_tokens"] > 0
    _translate_all(prepared)
    done = job.status(Path(prepared["work_dir"]))
    assert done["pending_chars"] == 0 and done["est_tokens"] == 0


def test_invalid_language_and_unsupported_format(tmp_path: Path) -> None:
    source = tmp_path / "a.txt"
    source.write_text("x", encoding="utf-8")
    with pytest.raises(job.TranslateError, match="không hợp lệ"):
        job.prepare(source, "English")
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    from lazydoc_core.readers.base import UnsupportedFormatError

    with pytest.raises(UnsupportedFormatError, match="ảnh không dịch được"):
        job.prepare(image, "en")


# --- Writer văn bản ---


def test_txt_non_utf8_and_crlf_preserved(tmp_path: Path) -> None:
    source = tmp_path / "cu.txt"
    source.write_bytes(to_cp1258("Xin chào\r\n\r\nTạm biệt\r\n"))
    prepared = job.prepare(source, "en")
    first = json.loads(Path(prepared["pending"][0]["src"]).read_text(encoding="utf-8"))
    assert [u["src"] for u in first["units"]] == ["Xin chào", "Tạm biệt"]
    _translate_all(prepared, fake=lambda s: {"Xin chào": "Hello", "Tạm biệt": "Goodbye"}[s])
    output = Path(job.apply(Path(prepared["work_dir"]))["output"]).read_bytes()
    assert output == b"Hello\r\n\r\nGoodbye\r\n"


def test_csv_multiline_cell_and_delimiter(tmp_path: Path) -> None:
    source = tmp_path / "bang.csv"
    source.write_text('Tên;Ghi chú;Số\nAn;"dòng 1\ndòng 2";12\n', encoding="utf-8")
    prepared = job.prepare(source, "en")
    units = json.loads(Path(prepared["pending"][0]["src"]).read_text(encoding="utf-8"))["units"]
    assert "dòng 1\ndòng 2" in [u["src"] for u in units]
    _translate_all(prepared)
    output = Path(job.apply(Path(prepared["work_dir"]))["output"]).read_text(encoding="utf-8")
    assert output == '[EN] Tên;[EN] Ghi chú;[EN] Số\n[EN] An;"[EN] dòng 1\ndòng 2";12\n'


def test_markdown_keeps_syntax(tmp_path: Path) -> None:
    source = tmp_path / "doc.md"
    source.write_text(
        "---\ntitle: x\n---\n\n# Tiêu đề\n\nĐoạn văn\nnối dòng.\n\n- mục một\n- [ ] việc\n\n> trích dẫn\n\n"
        "| Cột | Giá |\n| --- | --- |\n| Táo | 10 |\n\n```python\nprint('giữ nguyên')\n```\n\n![ảnh](a.png)\n",
        encoding="utf-8",
    )
    prepared = job.prepare(source, "en")
    _translate_all(prepared, fake=lambda s: s.upper())
    output = Path(job.apply(Path(prepared["work_dir"]))["output"]).read_text(encoding="utf-8")
    assert output == (
        "---\ntitle: x\n---\n\n# TIÊU ĐỀ\n\nĐOẠN VĂN\nNỐI DÒNG.\n\n- MỤC MỘT\n- [ ] VIỆC\n\n> TRÍCH DẪN\n\n"
        "| CỘT | GIÁ |\n| --- | --- |\n| TÁO | 10 |\n\n```python\nprint('giữ nguyên')\n```\n\n![ảnh](a.png)\n"
    )


def test_cli_prepare_status_apply(txt: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["translate-prepare", str(txt), "--to", "ja"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["ok"] is True and prepared["exit_code"] == 0
    assert cli.main(["translate-apply", prepared["work_dir"]]) == 1
    assert "chưa dịch xong" in json.loads(capsys.readouterr().out)["error"]
    _translate_all(prepared)
    assert cli.main(["translate-status", prepared["work_dir"]]) == 0
    assert json.loads(capsys.readouterr().out)["ready"] is True
    assert cli.main(["translate-apply", prepared["work_dir"]]) == 0
    assert json.loads(capsys.readouterr().out)["output"].endswith("Ghi chú.ja.txt")


def test_cli_broken_file_reports_error_not_traceback(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = tmp_path / "hỏng.docx"
    broken.write_bytes(b"not a zip")
    assert cli.main(["translate-prepare", str(broken), "--to", "en"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["exit_code"] == 1 and result["error"].startswith("Không xử lý được file")
