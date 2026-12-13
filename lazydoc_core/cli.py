"""CLI chính của lazydoc_core — chạy bên trong venv của skill (được bootstrap chuyển tiếp tới)."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from importlib import metadata
from pathlib import Path

from lazydoc_core.readers.base import DEFAULT_MAX_ROWS

# Tên distribution trên PyPI → tên module để import thử
REQUIRED_PACKAGES: dict[str, str] = {
    "lxml": "lxml",
    "openpyxl": "openpyxl",
    "Pillow": "PIL",
    "PyMuPDF": "pymupdf",
    "python-docx": "docx",
    "python-pptx": "pptx",
    "xlrd": "xlrd",
}


def cmd_check_imports(_args: argparse.Namespace) -> int:
    """Import thử từng thư viện bắt buộc, in version hoặc lỗi dạng JSON."""
    packages: dict[str, str] = {}
    errors: dict[str, str] = {}
    for dist_name, module_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(module_name)
            packages[dist_name] = metadata.version(dist_name)
        except Exception as e:  # noqa: BLE001 — báo mọi lỗi import cho doctor
            errors[dist_name] = f"{type(e).__name__}: {e}"
    print(json.dumps({"ok": not errors, "packages": packages, "errors": errors}, ensure_ascii=False))
    return 0 if not errors else 1


def _print_json(data: dict[str, object]) -> None:
    # Một dòng, không thụt lề: Claude đọc JSON này vào ngữ cảnh mỗi lần chạy — bản thụt lề dài gấp đôi
    print(json.dumps(data, ensure_ascii=False))


def cmd_scan(args: argparse.Namespace) -> int:
    """Liệt kê file tài liệu trong các đường dẫn để người dùng chọn."""
    from lazydoc_core.convert import scan_paths
    from lazydoc_core.readers import supported_extensions

    files = scan_paths([Path(p) for p in args.paths], recursive=args.recursive)
    _print_json(
        {
            "files": files,
            "count": len(files),
            "supported_formats": [e.lstrip(".") for e in supported_extensions()],
            "exit_code": 0,
        }
    )
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    """Chuyển từng file sang markdown; lỗi một file không dừng các file còn lại."""
    from lazydoc_core.convert import convert_file, scan_paths
    from lazydoc_core.markdown import parts as md_parts
    from lazydoc_core.readers import ReadOptions

    out_dir = Path(args.out) if args.out else None
    options = ReadOptions(max_rows=args.max_rows if args.max_rows > 0 else None, password=args.password)
    files: list[Path] = []
    for item in map(Path, args.files):
        if item.is_dir():
            # Thư mục → mọi file đọc được bên trong (bỏ file tạm/ẩn, lazydoc-output), như ``scan``
            files += [Path(str(f["path"])) for f in scan_paths([item], args.recursive) if f["supported"]]
        else:
            files.append(item)
    results = [convert_file(f, out_dir, options) for f in files]
    converted = [r for r in results if r["ok"]]
    failed = len(results) - len(converted)
    exit_code = 0 if failed == 0 else 1
    total_tokens = sum(int(r["est_tokens"]) for r in converted)
    report: dict[str, object] = {
        "results": results,
        "ok_count": len(converted),
        "fail_count": failed,
        "total_est_tokens": total_tokens,
    }
    if total_tokens > md_parts.READ_ALONE_MAX_TOKENS:
        # Nhiều nội dung (kể cả khi từng file nhỏ): kế hoạch đọc theo nhóm để không bỏ file/phần nào
        report["read_groups"] = md_parts.plan_read_groups(converted)
    report["exit_code"] = exit_code
    _print_json(report)
    return exit_code


def _run_translate(action) -> int:
    """Chạy một bước dịch/glossary, in JSON; lỗi có thông báo thân thiện → ``exit_code`` 1."""
    from lazydoc_core.errors import format_file_error
    from lazydoc_core.glossary import GlossaryError
    from lazydoc_core.logging_utils import sanitize_error
    from lazydoc_core.readers.base import MissingToolError, UnsupportedFormatError
    from lazydoc_core.translate.job import TranslateError

    try:
        result = action()
    except (TranslateError, UnsupportedFormatError, GlossaryError, MissingToolError) as e:
        error = str(e)
    except OSError as e:
        # File bị khóa (đang mở trong Office), không có quyền...
        friendly = format_file_error(e)
        error = friendly if friendly != str(e) else f"Không xử lý được file: {sanitize_error(e)}"
    except Exception as e:  # noqa: BLE001 — file hỏng/định dạng lạ: báo lỗi thay vì traceback
        error = f"Không xử lý được file: {sanitize_error(e)}"
    else:
        result.update({"ok": True, "exit_code": 0})
        _print_json(result)
        return 0
    _print_json({"ok": False, "error": error, "exit_code": 1})
    return 1


def cmd_translate_prepare(args: argparse.Namespace) -> int:
    """Thu thập chuỗi cần dịch, chia batch cho Claude (tự áp glossary global + project)."""
    from lazydoc_core import glossary
    from lazydoc_core.translate import job

    def action() -> dict[str, object]:
        terms = {} if args.no_glossary else glossary.pairs_for(glossary.merged(), args.to)
        return job.prepare(
            Path(args.file),
            args.to,
            out_dir=Path(args.out) if args.out else None,
            brief=args.brief or "",
            glossary=terms,
            batch_chars=args.batch_chars,
            fresh=args.fresh,
        )

    return _run_translate(action)


def cmd_translate_status(args: argparse.Namespace) -> int:
    """Tình trạng các batch dịch."""
    from lazydoc_core.translate import job

    return _run_translate(lambda: job.status(Path(args.work_dir)))


def cmd_translate_apply(args: argparse.Namespace) -> int:
    """Ghép bản dịch vào file gốc → file đích."""
    from lazydoc_core.translate import job

    return _run_translate(lambda: job.apply(Path(args.work_dir), allow_partial=args.allow_partial))


def cmd_translate_clean(args: argparse.Namespace) -> int:
    """Xóa thư mục làm việc sau khi dịch xong."""
    from lazydoc_core.translate import job

    return _run_translate(lambda: job.clean(Path(args.work_dir)))


def _glossary_target(args: argparse.Namespace) -> Path:
    from lazydoc_core import glossary

    return glossary.project_path() if args.project else glossary.global_path()


def _parse_term_args(items: list[str], note: str | None) -> dict[str, str]:
    """``["vi=máy chủ", "en=server"]`` → ``{"vi": "máy chủ", "en": "server"}``."""
    from lazydoc_core.glossary import GlossaryError

    entry: dict[str, str] = {}
    for item in items:
        lang, sep, term = item.partition("=")
        if not sep or not term.strip():
            raise GlossaryError(f"'{item}' sai dạng — cần <mã ngôn ngữ>=<thuật ngữ>, vd en=server.")
        entry[lang.strip()] = term
    if note:
        entry["note"] = note
    return entry


def cmd_glossary(args: argparse.Namespace) -> int:
    """Xem / thêm / xóa / import / export glossary."""
    from lazydoc_core import glossary

    def action() -> dict[str, object]:
        if args.glossary_command == "list":
            if args.scope == "merged":
                terms = glossary.merged()
            else:
                terms = glossary.load(glossary.project_path() if args.scope == "project" else glossary.global_path())
            if args.find:
                terms = [t for t in terms if any(glossary.contains_term(v, args.find) for v in t.values())]
            return {"global_path": str(glossary.global_path()), "project_path": str(glossary.project_path()),
                    "scope": args.scope, "count": len(terms), "terms": terms}

        path = _glossary_target(args)
        if args.glossary_command == "export":
            terms = glossary.load(path)
            count = glossary.export_csv(terms, Path(args.file))
            return {"glossary": str(path), "output": str(Path(args.file).resolve()), "count": count}

        terms = glossary.load(path)
        if args.glossary_command == "add":
            status = glossary.add_entry(terms, _parse_term_args(args.terms, args.note))
            result: dict[str, object] = {"status": status}
        elif args.glossary_command == "remove":
            removed = glossary.remove_term(terms, args.term)
            if not removed:
                raise glossary.GlossaryError(f"Không có thuật ngữ '{args.term}' trong {path}.")
            result = {"removed": removed}
        else:  # import
            if args.lazydoc_app:
                pairs = glossary.read_pairs_sqlite(glossary.legacy_db_path())
            elif not args.file:
                raise glossary.GlossaryError("Cần đường dẫn file CSV/SQLite, hoặc --lazydoc-app.")
            elif Path(args.file).suffix.lower() in (".db", ".sqlite", ".sqlite3"):
                pairs = glossary.read_pairs_sqlite(Path(args.file))
            else:
                pairs = glossary.read_pairs_csv(Path(args.file))
            result = glossary.merge_pairs(terms, pairs).as_dict()
            result["read"] = len(pairs)
        glossary.save(path, terms)
        result.update({"glossary": str(path), "count": len(terms)})
        return result

    return _run_translate(action)


def _add_glossary_parser(sub: argparse._SubParsersAction) -> None:
    glossary = sub.add_parser("glossary", help="Bảng thuật ngữ: list / add / remove / import / export.")
    gsub = glossary.add_subparsers(dest="glossary_command", required=True)

    listing = gsub.add_parser("list", help="Liệt kê thuật ngữ.")
    listing.add_argument("--scope", choices=("merged", "global", "project"), default="merged",
                         help="merged (mặc định) = global + project, project ghi đè.")
    listing.add_argument("--find", default=None, help="Chỉ lấy thuật ngữ chứa từ này.")

    add = gsub.add_parser("add", help="Thêm/sửa thuật ngữ: add vi=máy chủ en=server [ja=サーバー].")
    add.add_argument("terms", nargs="+", help="<mã ngôn ngữ>=<thuật ngữ> (≥ 2 ngôn ngữ).")
    add.add_argument("--note", default=None, help="Ghi chú (lĩnh vực, ngữ cảnh).")

    remove = gsub.add_parser("remove", help="Xóa thuật ngữ có một giá trị trùng từ này.")
    remove.add_argument("term")

    imp = gsub.add_parser("import", help="Import CSV (dạng tool cũ hoặc dạng bảng) / SQLite của tool LazyDoc cũ.")
    imp.add_argument("file", nargs="?", default=None, help="File .csv hoặc .db.")
    imp.add_argument("--lazydoc-app", action="store_true", help="Đọc database của app LazyDoc cũ ở vị trí mặc định.")

    export = gsub.add_parser("export", help="Xuất glossary ra CSV dạng bảng (mở bằng Excel).")
    export.add_argument("file", help="File .csv đích.")

    for parser in (add, remove, imp, export):
        parser.add_argument("--project", action="store_true",
                            help="Dùng glossary của dự án (./.lazydoc/glossary.json) thay vì glossary chung.")
    glossary.set_defaults(func=cmd_glossary)


def build_parser() -> argparse.ArgumentParser:
    """Parser cho các lệnh chạy trong venv."""
    parser = argparse.ArgumentParser(prog="lazydoc")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check-imports", help="Kiểm tra các thư viện bắt buộc import được.")
    check.set_defaults(func=cmd_check_imports)

    scan = sub.add_parser("scan", help="Liệt kê file tài liệu trong file/thư mục.")
    scan.add_argument("paths", nargs="+", help="File hoặc thư mục.")
    scan.add_argument("--recursive", action="store_true", help="Duyệt cả thư mục con.")
    scan.set_defaults(func=cmd_scan)

    convert = sub.add_parser("convert", help="Chuyển file tài liệu sang markdown.")
    convert.add_argument(
        "files", nargs="+", help="Các file (hoặc thư mục: mọi file đọc được bên trong) cần chuyển."
    )
    convert.add_argument("--recursive", action="store_true", help="Với thư mục: lấy cả thư mục con.")
    convert.add_argument("--out", default=None, help="Thư mục output (mặc định lazydoc-output/ cạnh file gốc).")
    convert.add_argument(
        "--max-rows", type=int, default=DEFAULT_MAX_ROWS,
        help=f"Số hàng có dữ liệu tối đa mỗi sheet (mặc định {DEFAULT_MAX_ROWS}; 0 = không giới hạn).",
    )
    convert.add_argument("--password", default=None, help="Mật khẩu mở PDF (không được ghi ra output/log).")
    convert.set_defaults(func=cmd_convert)

    prepare = sub.add_parser("translate-prepare", help="Chuẩn bị dịch: thu thập chuỗi, chia batch.")
    prepare.add_argument("file", help="File cần dịch.")
    prepare.add_argument("--to", required=True, help="Mã ngôn ngữ đích (vi, en, ja...).")
    prepare.add_argument("--out", default=None, help="Thư mục output (mặc định lazydoc-output/ cạnh file gốc).")
    prepare.add_argument("--brief", default="", help="Bối cảnh cho người dịch: domain, văn phong, yêu cầu thêm.")
    prepare.add_argument("--batch-chars", type=int, default=8000, help="Giới hạn ký tự mỗi batch.")
    prepare.add_argument("--fresh", action="store_true", help="Bỏ bản dịch dở dang, làm lại từ đầu.")
    prepare.add_argument("--no-glossary", action="store_true", help="Không áp glossary.")
    prepare.set_defaults(func=cmd_translate_prepare)

    status = sub.add_parser("translate-status", help="Tình trạng các batch dịch.")
    status.add_argument("work_dir", help="Thư mục làm việc từ translate-prepare.")
    status.set_defaults(func=cmd_translate_status)

    apply = sub.add_parser("translate-apply", help="Ghép bản dịch → file đích giữ định dạng.")
    apply.add_argument("work_dir", help="Thư mục làm việc từ translate-prepare.")
    apply.add_argument("--allow-partial", action="store_true", help="Ghép dù còn batch chưa dịch xong.")
    apply.set_defaults(func=cmd_translate_apply)

    clean = sub.add_parser("translate-clean", help="Xóa thư mục làm việc sau khi dịch xong.")
    clean.add_argument("work_dir", help="Thư mục làm việc từ translate-prepare.")
    clean.set_defaults(func=cmd_translate_clean)

    _add_glossary_parser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Điểm vào CLI.

    Args:
        argv: Tham số dòng lệnh (không gồm tên chương trình).

    Returns:
        Mã thoát.
    """
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
