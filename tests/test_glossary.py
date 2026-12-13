"""Test glossary JSON: gộp global/project, tra cứu, thêm/xóa, import CSV/SQLite tool cũ, CLI."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from lazydoc_core import cli, glossary
from lazydoc_core.translate import job


@pytest.fixture()
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Home giả + thư mục dự án làm cwd."""
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    return home, project


def _write(path: Path, terms: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "terms": terms}, ensure_ascii=False), encoding="utf-8")


def test_merged_project_overrides_global(dirs) -> None:
    _write(glossary.global_path(), [{"vi": "máy chủ", "en": "server"}, {"vi": "hợp đồng", "en": "contract"}])
    _write(glossary.project_path(), [{"vi": "máy chủ", "en": "host", "ja": "ホスト"}])
    terms = glossary.merged()
    assert {"vi": "hợp đồng", "en": "contract"} in terms
    assert {"vi": "máy chủ", "en": "host", "ja": "ホスト"} in terms
    assert len(terms) == 2


def test_pairs_any_direction() -> None:
    terms = [{"vi": "máy chủ", "en": "server", "ja": "サーバー", "note": "CNTT"}, {"vi": "hợp đồng", "en": "contract"}]
    assert glossary.pairs_for(terms, "en") == {"máy chủ": "server", "サーバー": "server", "hợp đồng": "contract"}
    assert glossary.pairs_for(terms, "ja") == {"máy chủ": "サーバー", "server": "サーバー"}


@pytest.mark.parametrize(
    ("text", "term", "expected"),
    [
        ("Doanh Thu tăng mạnh", "doanh thu", True),
        ("He said so", "AI", False),
        ("Ứng dụng AI mới", "ai", True),
        ("bản kế hoạch", "an", False),
        ("サーバーを再起動", "サーバー", True),
        ("dữ  liệu\nlớn", "dữ liệu", True),
    ],
)
def test_contains_term(text: str, term: str, expected: bool) -> None:
    assert glossary.contains_term(text, term) is expected


def test_add_merges_and_updates() -> None:
    terms: list[dict[str, str]] = []
    assert glossary.add_entry(terms, {"vi": "máy chủ", "en": "server"}) == "added"
    assert glossary.add_entry(terms, {"en": "Server", "ja": "サーバー"}) == "updated"  # chung "server"
    assert terms == [{"vi": "máy chủ", "en": "Server", "ja": "サーバー"}]
    assert glossary.add_entry(terms, {"vi": "máy chủ", "en": "Server"}) == "unchanged"
    with pytest.raises(glossary.GlossaryError, match="hai ngôn ngữ"):
        glossary.add_entry(terms, {"vi": "một mình"})
    with pytest.raises(glossary.GlossaryError, match="không hợp lệ"):
        glossary.add_entry(terms, {"Vietnamese": "a", "en": "b"})
    glossary.add_entry(terms, {"vi": "hợp đồng", "en": "contract"})
    with pytest.raises(glossary.GlossaryError, match="nhiều thuật ngữ"):
        glossary.add_entry(terms, {"vi": "máy chủ", "en": "contract"})


def test_remove() -> None:
    terms = [{"vi": "máy chủ", "en": "server"}, {"vi": "hợp đồng", "en": "contract"}]
    assert glossary.remove_term(terms, "SERVER") == [{"vi": "máy chủ", "en": "server"}]
    assert terms == [{"vi": "hợp đồng", "en": "contract"}]


def test_import_old_csv_merges_pairs_and_reports_conflicts(tmp_path: Path) -> None:
    csv_file = tmp_path / "old.csv"
    csv_file.write_text(
        "lang_from,term_from,lang_to,term_to\n"
        "en,Machine Learning,vi,Học máy\n"
        "en,Machine Learning,ja,機械学習\n"
        "vi,Cơ sở dữ liệu,en,Database\n"
        "en,Machine Learning,vi,Máy học\n",
        encoding="utf-8-sig",
    )
    terms: list[dict[str, str]] = []
    report = glossary.merge_pairs(terms, glossary.read_pairs_csv(csv_file))
    assert {"en": "Machine Learning", "vi": "Học máy", "ja": "機械学習"} in terms
    assert {"vi": "Cơ sở dữ liệu", "en": "Database"} in terms
    assert report.added == 2 and report.updated == 1
    assert len(report.conflicts) == 1 and "Máy học" in report.conflicts[0]
    # Import lại → không đổi gì
    again = glossary.merge_pairs(terms, glossary.read_pairs_csv(csv_file))
    assert again.added == 0 and again.updated == 0 and len(terms) == 2


def test_import_table_csv_and_headerless_old_csv(tmp_path: Path) -> None:
    table = tmp_path / "table.csv"
    table.write_text("vi,en,ja,note\nmáy chủ,server,サーバー,CNTT\nhợp đồng,contract,,\n", encoding="utf-8")
    assert glossary.read_pairs_csv(table) == [
        {"vi": "máy chủ", "en": "server", "ja": "サーバー", "note": "CNTT"},
        {"vi": "hợp đồng", "en": "contract"},
    ]
    headerless = tmp_path / "headerless.csv"
    headerless.write_text("en,Machine Learning,vi,Học máy\n", encoding="utf-8")
    assert glossary.read_pairs_csv(headerless) == [{"en": "Machine Learning", "vi": "Học máy"}]
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(glossary.GlossaryError, match="không đúng định dạng"):
        glossary.read_pairs_csv(bad)


def test_import_sqlite_of_old_tool_read_only(tmp_path: Path) -> None:
    db = tmp_path / "lazydoc.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE glossary (id INTEGER PRIMARY KEY, lang_from TEXT, term_from TEXT, lang_to TEXT, "
                 "term_to TEXT, created_at TEXT, updated_at TEXT)")
    conn.executemany("INSERT INTO glossary (lang_from, term_from, lang_to, term_to) VALUES (?, ?, ?, ?)",
                     [("vi", "máy chủ", "en", "server"), ("en", "server", "ja", "サーバー")])
    conn.commit()
    conn.close()
    before = db.read_bytes()
    terms: list[dict[str, str]] = []
    glossary.merge_pairs(terms, glossary.read_pairs_sqlite(db))
    assert terms == [{"vi": "máy chủ", "en": "server", "ja": "サーバー"}]
    assert db.read_bytes() == before
    with pytest.raises(glossary.GlossaryError, match="Không tìm thấy"):
        glossary.read_pairs_sqlite(tmp_path / "none.db")


def test_export_csv_round_trip(tmp_path: Path) -> None:
    terms = [{"vi": "máy chủ", "en": "server", "note": "CNTT"}, {"vi": "hợp đồng", "ja": "契約"}]
    path = tmp_path / "out.csv"
    assert glossary.export_csv(terms, path) == 2
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert glossary.read_pairs_csv(path) == terms


def test_invalid_file_reports_error(dirs) -> None:
    glossary.global_path().parent.mkdir(parents=True)
    glossary.global_path().write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(glossary.GlossaryError, match="phải có dạng"):
        glossary.merged()


def test_cli_add_list_remove(dirs, capsys: pytest.CaptureFixture[str]) -> None:
    home, project = dirs
    assert cli.main(["glossary", "add", "vi=máy chủ", "en=server", "--note", "CNTT"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "added"
    assert cli.main(["glossary", "add", "--project", "vi=máy chủ", "en=host"]) == 0
    capsys.readouterr()
    assert (project / ".lazydoc" / "glossary.json").exists() and (home / ".lazydoc" / "glossary.json").exists()

    assert cli.main(["glossary", "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["terms"] == [{"vi": "máy chủ", "en": "host"}]
    assert cli.main(["glossary", "list", "--scope", "global", "--find", "server"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1

    assert cli.main(["glossary", "add", "máy chủ"]) == 1
    assert "sai dạng" in json.loads(capsys.readouterr().out)["error"]
    assert cli.main(["glossary", "remove", "server"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 0
    assert cli.main(["glossary", "remove", "server"]) == 1


def test_cli_import_lazydoc_app(dirs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE glossary (id INTEGER PRIMARY KEY, lang_from, term_from, lang_to, term_to)")
    conn.execute("INSERT INTO glossary (lang_from, term_from, lang_to, term_to) VALUES ('vi', 'hợp đồng', 'en', 'contract')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(glossary, "legacy_db_path", lambda: db)
    assert cli.main(["glossary", "import", "--lazydoc-app"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["added"] == 1 and result["read"] == 1


def test_prepare_applies_merged_glossary(dirs, capsys: pytest.CaptureFixture[str]) -> None:
    _, project = dirs
    _write(glossary.global_path(), [{"vi": "doanh thu", "en": "revenue", "ja": "売上"}])
    source = project / "a.txt"
    source.write_text("Doanh thu tăng.\n", encoding="utf-8")
    assert cli.main(["translate-prepare", str(source), "--to", "en"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["glossary_terms"] == 1
    batch = json.loads(Path(prepared["pending"][0]["src"]).read_text(encoding="utf-8"))
    assert batch["glossary"] == {"doanh thu": "revenue"}
    assert cli.main(["translate-prepare", str(source), "--to", "en", "--fresh", "--no-glossary"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert json.loads(Path(prepared["pending"][0]["src"]).read_text(encoding="utf-8"))["glossary"] == {}


def test_output_not_overwritten_and_clean(tmp_path: Path) -> None:
    source = tmp_path / "a.txt"
    source.write_text("Một.\n", encoding="utf-8")
    existing = tmp_path / "lazydoc-output" / "a.en.txt"
    existing.parent.mkdir()
    existing.write_text("bản người dùng đã sửa", encoding="utf-8")
    prepared = job.prepare(source, "en")
    assert prepared["output"].endswith("a.en (1).txt")
    work_dir = Path(prepared["work_dir"])
    assert job.clean(work_dir)["removed"] is True
    assert not work_dir.exists() and not work_dir.parent.exists()
    with pytest.raises(job.TranslateError, match="không xóa"):
        job.clean(tmp_path)


def test_contains_term_matches_english_word_forms() -> None:
    """Tái hiện: glossary "contract" không được gửi cho người dịch khi văn bản chỉ có "contracts"."""
    from lazydoc_core.glossary import contains_term

    assert contains_term("The contracts were signed.", "contract")
    assert contains_term("All servers restarted; the server's log", "server")
    assert contains_term("Two companies merged.", "company")
    assert contains_term("Invoices are processed and invoiced weekly", "invoice")
    assert contains_term("We are processing payments", "process")
    assert contains_term("Signed contracts", "signed contract")  # dạng từ ở từ cuối của cụm
    # Vẫn so nguyên từ
    assert not contains_term("contractor list", "contract")
    assert not contains_term("He said so", "AI")
    assert not contains_term("bản", "an")
