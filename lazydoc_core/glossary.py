"""Bảng thuật ngữ (glossary) dạng JSON — người dùng và Claude cùng đọc/sửa được (design mục 9).

Định dạng::

    {"version": 1, "terms": [{"vi": "máy chủ", "en": "server", "ja": "サーバー", "note": "CNTT"}]}

Mỗi entry là một thuật ngữ ở nhiều ngôn ngữ (khóa = mã ngôn ngữ, ``note`` = ghi chú) → dịch chiều nào
cũng tra được. Hai vị trí: global ``~/.lazydoc/glossary.json`` và project ``./.lazydoc/glossary.json``;
khi gộp, entry project **ghi đè** entry global có chung một giá trị ở bất kỳ ngôn ngữ nào.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from lazydoc_core.fileio import atomic_write_text
from lazydoc_core.text_encoding import decode_text

GLOSSARY_VERSION = 1
GLOSSARY_DIR_NAME = ".lazydoc"
GLOSSARY_FILE_NAME = "glossary.json"
NOTE_KEY = "note"
_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
# Chữ viết không có dấu cách giữa các từ (Nhật, Trung, Hàn, Thái) → so khớp chuỗi con; còn lại so nguyên
# từ ("AI" không khớp trong "said", "an" không khớp trong "bản")
_NO_SPACE_SCRIPT_RE = re.compile("[฀-๿぀-ヿ㐀-鿿가-힯ｦ-ﾟ]")


class GlossaryError(ValueError):
    """Glossary không hợp lệ hoặc thao tác không thực hiện được (thông báo thân thiện)."""


# --- Vị trí file ---


def global_path() -> Path:
    """``~/.lazydoc/glossary.json`` — glossary dùng chung mọi dự án."""
    return Path.home() / GLOSSARY_DIR_NAME / GLOSSARY_FILE_NAME


def project_path(project_dir: Path | None = None) -> Path:
    """``<project>/.lazydoc/glossary.json`` — mặc định thư mục làm việc hiện tại."""
    return (project_dir or Path.cwd()) / GLOSSARY_DIR_NAME / GLOSSARY_FILE_NAME


def legacy_db_path() -> Path:
    """Vị trí SQLite của tool LazyDoc cũ (``platformdirs.user_data_dir("LazyDoc", "LazyDoc")``)."""
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "LazyDoc" / "LazyDoc" / "lazydoc.db"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LazyDoc" / "lazydoc.db"
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "LazyDoc" / "lazydoc.db"


# --- Đọc / ghi ---


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(value.split()))


def _key(value: str) -> str:
    """Khóa so trùng: bỏ khoảng trắng thừa, không phân biệt hoa thường."""
    return _normalize(value).casefold()


def validate_lang(lang: str) -> str:
    """Kiểm tra mã ngôn ngữ (vd ``vi``, ``en``, ``ja``, ``zh-TW``).

    Raises:
        GlossaryError: Mã không hợp lệ.
    """
    lang = lang.strip()
    if lang == NOTE_KEY or not _LANG_RE.match(lang):
        raise GlossaryError(f"Mã ngôn ngữ '{lang}' không hợp lệ (vd: vi, en, ja).")
    return lang


def _clean_entry(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise GlossaryError("Mỗi thuật ngữ phải là object JSON, vd {\"vi\": \"máy chủ\", \"en\": \"server\"}.")
    entry: dict[str, str] = {}
    for lang, value in raw.items():
        if not isinstance(value, str) or not value.strip():
            continue
        if lang == NOTE_KEY:
            entry[NOTE_KEY] = value.strip()
        else:
            entry[validate_lang(str(lang))] = _normalize(value)
    return entry


def _languages(entry: dict[str, str]) -> list[str]:
    return [lang for lang in entry if lang != NOTE_KEY]


def load(path: Path) -> list[dict[str, str]]:
    """Đọc glossary từ file; file chưa có → danh sách rỗng.

    Raises:
        GlossaryError: File không phải glossary hợp lệ.
    """
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise GlossaryError(f"Không đọc được glossary {path}: {e}") from e
    terms = data.get("terms") if isinstance(data, dict) else None
    if not isinstance(terms, list):
        raise GlossaryError(f"Glossary {path} phải có dạng {{\"version\": 1, \"terms\": [...]}}.")
    entries = [_clean_entry(raw) for raw in terms]
    return [e for e in entries if len(_languages(e)) >= 2]


def save(path: Path, terms: list[dict[str, str]]) -> None:
    """Ghi glossary (atomic, UTF-8, giữ chữ có dấu dễ đọc)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": GLOSSARY_VERSION, "terms": terms}
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _shares_value(a: dict[str, str], b: dict[str, str]) -> bool:
    return any(lang in b and _key(a[lang]) == _key(b[lang]) for lang in _languages(a))


def merged(project_dir: Path | None = None) -> list[dict[str, str]]:
    """Gộp global + project: entry project ghi đè entry global có chung một giá trị.

    Raises:
        GlossaryError: Một trong hai file không hợp lệ.
    """
    project_terms = load(project_path(project_dir))
    global_terms = [g for g in load(global_path()) if not any(_shares_value(g, p) for p in project_terms)]
    return global_terms + project_terms


# --- Tra cứu khi dịch ---


def pairs_for(terms: list[dict[str, str]], target_lang: str) -> dict[str, str]:
    """Mọi giá trị khác ngôn ngữ đích của entry → giá trị ngôn ngữ đích (ngôn ngữ nguồn không cần biết
    trước). Entry sau ghi đè entry trước khi trùng thuật ngữ nguồn."""
    pairs: dict[str, str] = {}
    for entry in terms:
        target = entry.get(target_lang)
        if not target:
            continue
        for lang in _languages(entry):
            if lang != target_lang and _key(entry[lang]) != _key(target):
                pairs[entry[lang]] = target
    return pairs


def contains_term(text: str, term: str) -> bool:
    """``term`` có trong ``text`` không (không phân biệt hoa thường; so nguyên từ trừ chữ Nhật/Trung/Hàn/Thái)."""
    text_key, term_key = _key(text), _key(term)
    if not term_key:
        return False
    if _NO_SPACE_SCRIPT_RE.search(term_key):
        return term_key in text_key
    return re.search(rf"(?<!\w){_word_forms(term_key)}(?!\w)", text_key) is not None


def _word_forms(term_key: str) -> str:
    """Regex khớp thuật ngữ và các dạng từ tiếng Anh thường gặp của từ cuối (contracts, companies,
    invoiced, processing, server's) — glossary ghi dạng gốc nhưng văn bản ít khi dùng đúng dạng đó."""
    base = re.escape(term_key)
    if not re.search(r"[a-z]$", term_key):
        return base
    forms = [base + r"(?:s|es|d|ed|ing|'s|’s)?"]
    if term_key.endswith("y"):
        forms.append(re.escape(term_key[:-1]) + "(?:ies|ied)")
    if term_key.endswith("e"):
        forms.append(re.escape(term_key[:-1]) + "ing")
    return "(?:" + "|".join(forms) + ")"


# --- Thêm / xóa ---


@dataclass
class MergeReport:
    """Kết quả gộp thuật ngữ vào một glossary."""

    added: int = 0
    updated: int = 0
    unchanged: int = 0
    conflicts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {"added": self.added, "updated": self.updated, "unchanged": self.unchanged,
                "conflicts": self.conflicts}


def _describe(entry: dict[str, str]) -> str:
    return " = ".join(f"{lang}:{entry[lang]}" for lang in _languages(entry))


def add_entry(terms: list[dict[str, str]], new: dict[str, str], replace: bool = True) -> str:
    """Thêm một entry; entry đã có chung giá trị thì gộp vào entry đó.

    Args:
        terms: Glossary (bị sửa tại chỗ).
        new: Entry mới (≥ 2 ngôn ngữ).
        replace: True (lệnh ``add``) → giá trị mới ghi đè giá trị cũ khác nhau; False (import) → giữ
            entry cũ, coi là xung đột.

    Returns:
        ``added`` | ``updated`` | ``unchanged`` | ``conflict``.

    Raises:
        GlossaryError: Entry thiếu ngôn ngữ, hoặc khớp nhiều entry khác nhau (không biết gộp vào đâu).
    """
    new = _clean_entry(new)
    if len(_languages(new)) < 2:
        raise GlossaryError("Thuật ngữ cần ít nhất hai ngôn ngữ, vd vi=máy chủ en=server.")
    matches = [entry for entry in terms if _shares_value(entry, new)]
    if not matches:
        terms.append(new)
        return "added"
    if len(matches) > 1:
        raise GlossaryError(
            f"'{_describe(new)}' trùng với nhiều thuật ngữ khác nhau: "
            + "; ".join(_describe(m) for m in matches) + ". Xóa bớt rồi thêm lại."
        )
    entry = matches[0]
    differs = [lang for lang in new if lang in entry and entry[lang] != new[lang]
               and (lang == NOTE_KEY or _key(entry[lang]) != _key(new[lang]))]
    if differs and not replace:
        return "conflict"
    before = dict(entry)
    entry.update(new)
    return "unchanged" if entry == before else "updated"


def remove_term(terms: list[dict[str, str]], term: str) -> list[dict[str, str]]:
    """Xóa mọi entry có một giá trị trùng ``term``; trả về các entry đã xóa."""
    removed = [e for e in terms if any(_key(e[lang]) == _key(term) for lang in _languages(e))]
    terms[:] = [e for e in terms if e not in removed]
    return removed


def merge_pairs(terms: list[dict[str, str]], pairs: list[dict[str, str]]) -> MergeReport:
    """Gộp các cặp thuật ngữ (từ CSV/SQLite cũ) vào glossary; cặp chung thuật ngữ thành entry đa ngôn ngữ.

    Cặp mâu thuẫn với entry đã có (cùng thuật ngữ nguồn, khác bản dịch) → giữ entry cũ, ghi vào
    ``conflicts`` để báo người dùng.
    """
    report = MergeReport()
    for pair in pairs:
        try:
            status = add_entry(terms, pair, replace=False)
        except GlossaryError as e:
            report.conflicts.append(str(e))
            continue
        if status == "conflict":
            report.conflicts.append(f"Bỏ qua '{_describe(pair)}' vì khác bản dịch đã có")
        else:
            setattr(report, status, getattr(report, status) + 1)
    return report


# --- Import / export ---


def read_pairs_csv(path: Path) -> list[dict[str, str]]:
    """Đọc CSV thuật ngữ, hai dạng:

    - Dạng tool cũ: ``lang_from,term_from,lang_to,term_to`` (header tùy chọn).
    - Dạng bảng: header là mã ngôn ngữ (+ ``note``), vd ``vi,en,ja,note`` — mỗi dòng một thuật ngữ.

    Raises:
        GlossaryError: Không đọc được file hoặc sai định dạng.
    """
    try:
        text, _ = decode_text(path.read_bytes())
    except OSError as e:
        raise GlossaryError(f"Không đọc được file {path.name}: {e}") from e
    rows = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text)) if any(c.strip() for c in row)]
    if not rows:
        return []
    header = [cell.casefold() for cell in rows[0]]
    if _is_table_header(header) and not _looks_like_pair_row(rows[0]):
        return [{header[i]: cell for i, cell in enumerate(row) if i < len(header) and header[i] and cell}
                for row in rows[1:]]
    pairs = []
    for row in rows:
        if len(row) < 4 or row[0].casefold() == "lang_from":
            continue
        lang_from, term_from, lang_to, term_to = row[:4]
        if all((lang_from, term_from, lang_to, term_to)) and lang_from != lang_to:
            pairs.append({lang_from: term_from, lang_to: term_to})
    if not pairs:
        raise GlossaryError(
            f"{path.name} không đúng định dạng: cần 'lang_from,term_from,lang_to,term_to' hoặc header mã ngôn ngữ (vi,en,ja)."
        )
    return pairs


def _is_table_header(header: list[str]) -> bool:
    """Header dạng bảng: mọi ô là mã ngôn ngữ hoặc ``note``, có ít nhất hai ngôn ngữ."""
    cells = [cell for cell in header if cell]
    langs = [cell for cell in cells if cell != NOTE_KEY]
    return len(langs) >= 2 and all(_LANG_RE.match(cell) for cell in langs)


def _looks_like_pair_row(row: list[str]) -> bool:
    """Dòng đầu dạng ``en,Machine Learning,vi,Học máy`` (CSV tool cũ không header)."""
    return len(row) >= 4 and bool(_LANG_RE.match(row[0])) and bool(_LANG_RE.match(row[2])) and not _LANG_RE.match(row[1])


def read_pairs_sqlite(path: Path) -> list[dict[str, str]]:
    """Đọc bảng ``glossary`` của tool LazyDoc cũ (chỉ đọc, không sửa DB).

    Raises:
        GlossaryError: Không mở được DB hoặc không có bảng glossary.
    """
    if not path.is_file():
        raise GlossaryError(f"Không tìm thấy database {path}.")
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT lang_from, term_from, lang_to, term_to FROM glossary ORDER BY id").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise GlossaryError(f"Không đọc được bảng glossary trong {path.name}: {e}") from e
    return [{lf: tf, lt: tt} for lf, tf, lt, tt in rows if lf and tf and lt and tt and lf != lt]


def export_csv(terms: list[dict[str, str]], path: Path) -> int:
    """Ghi glossary ra CSV dạng bảng (cột = ngôn ngữ, ``note`` cuối) — mở được bằng Excel (UTF-8 BOM)."""
    langs = sorted({lang for entry in terms for lang in _languages(entry)})
    columns = langs + [NOTE_KEY]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    for entry in terms:
        writer.writerow([entry.get(column, "") for column in columns])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, "﻿" + buffer.getvalue())
    return len(terms)
