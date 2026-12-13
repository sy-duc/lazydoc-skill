"""Sinh lại file mẫu trong tests/fixtures/ từ docx_factory.

Chạy: ``python -m tests.fixtures.make_samples`` (từ thư mục plugins/lazydoc, trong venv dev).
Chỉ ghi đè file ``*-factory.*``; không bao giờ đụng tới file người dùng tạo bằng Office.
"""

from __future__ import annotations

from pathlib import Path

from tests.readers.docx_factory import build_rich_docx

FIXTURES = Path(__file__).resolve().parent


def main() -> None:
    word_dir = FIXTURES / "word"
    word_dir.mkdir(exist_ok=True)
    path = build_rich_docx(word_dir / "sample-factory.docx")
    print(f"Đã tạo {path}")


if __name__ == "__main__":
    main()
