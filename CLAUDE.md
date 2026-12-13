# LazyDoc skill — Quy ước phát triển

Repo này là **nơi phát triển** skill lazydoc. Bản chạy thật nằm ở `~/.claude/skills/lazydoc/` — chỉ là
**output** do `tools/deploy.py` sinh ra, **không sửa trực tiếp ở đó** (lần deploy sau sẽ ghi đè). Thiết kế:
xem [docs/design.md](docs/design.md) — nguồn sự thật về "làm gì, làm thế nào". Hướng dẫn người dùng:
[SKILL_README.md](SKILL_README.md) (deploy thành `README.md` của skill); [README.md](README.md) của repo là
hướng dẫn cho người phát triển.

## Ngôn ngữ
- Mọi file tài liệu (`*.md`, kể cả `SKILL.md`, guides), code comments, docstrings viết **tiếng Việt có dấu**.
- Tên biến/hàm/class, tên skill dùng tiếng Anh.
- `description` trong frontmatter `SKILL.md` có thêm từ khóa tiếng Anh để Claude chọn đúng skill.

## Quy trình sửa → deploy → chia sẻ
1. Sửa code/guide trong repo này, chạy test (`.venv/Scripts/python.exe -m pytest`).
2. Deploy: `.venv/Scripts/python.exe tools/deploy.py` → thay toàn bộ `~/.claude/skills/lazydoc/` bằng phần
   chạy (SKILL.md, SKILL_README.md → README.md, scripts/, guides/, lazydoc_core/, requirements.lock). Claude Code nhận bản mới
   ngay, không cần khởi động lại.
3. Chia sẻ: zip thư mục `~/.claude/skills/lazydoc/` (giữ thư mục `lazydoc` ở gốc zip) gửi người khác.

- **Tăng `__version__`** trong `lazydoc_core/__init__.py` mỗi lần phát hành bản mới.
- File mới cần khi chạy mà nằm ngoài các thư mục trên → thêm vào `INCLUDE_FILES`/`INCLUDE_DIRS` của
  `tools/deploy.py`.

## Đường dẫn & dữ liệu runtime
- Trong `SKILL.md` gọi file của skill qua `${CLAUDE_SKILL_DIR}`, không hardcode đường dẫn tuyệt đối.
- **Không ghi state vào thư mục skill** (người dùng cập nhật bằng cách thay cả thư mục). Venv, log setup →
  `~/.lazydoc/` (bootstrap: `--data` → `LAZYDOC_DATA_DIR` → `~/.lazydoc`). Glossary chung →
  `~/.lazydoc/glossary.json`.
- Không cài package vào Python chung của máy người dùng.

## Viết SKILL.md và guides
- `SKILL.md` chỉ là bộ định tuyến + bước môi trường; chi tiết từng luồng nằm trong `guides/<tên>.md`, phát
  qua `LAZYDOC guide <tên>`. **Không bắt Claude Read file trong thư mục skill** — nằm ngoài thư mục làm việc
  nên bị hỏi quyền.
- Guide không dùng `$ARGUMENTS` / `${CLAUDE_SKILL_DIR}` (chỉ SKILL.md được thay biến).
- Script khai báo trong `allowed-tools` cho **cả `Bash(...)` lẫn `PowerShell(...)`**, với cả `python` và `py -3`.
- Dặn Claude chạy lệnh **nguyên văn, không nối thêm** (`; echo $?`, `&&`...): lệnh ghép không khớp rule.
- Cho phép ghi file bằng rule **`Edit(...)`**, không phải `Write(...)` — Claude Code chỉ xét rule `Edit` cho
  mọi thao tác ghi. Đường dẫn tuyệt đối dạng `//**/...`.
- **`allowed-tools` chỉ có hiệu lực trong lượt trả lời đã gọi skill.** Giao việc cho subagent → gọi **mọi
  subagent trong cùng một message với `run_in_background: false`**.
- Việc tốn nhiều usage (nhiều batch, nhiều trang OCR) phải báo ước lượng và hỏi xác nhận trước.

## Kiểm thử end-to-end
- Chạy **từ một thư mục ngoài skill** (vd thư mục tạm) để giống điều kiện thật.
- Từ Git Bash phải đặt `MSYS_NO_PATHCONV=1`, nếu không `/lazydoc ...` bị đổi thành đường dẫn Windows:
  ```bash
  MSYS_NO_PATHCONV=1 claude -p "/lazydoc <yêu cầu>" --output-format stream-json --verbose </dev/null > out.jsonl
  ```
  rồi kiểm tra `permission_denials` rỗng.

## Code Quality (Python)
- Python 3.10+, PEP 8, type hints cho mọi function signature; docstrings Google style tiếng Việt.
- `lazydoc_core/` headless; `scripts/lazydoc.py` chỉ là entry mỏng; `bootstrap.py` chỉ dùng thư viện chuẩn.
- Test: pytest, `tests/` mirror `lazydoc_core/`. Chạy: `.venv/Scripts/python.exe -m pytest` (venv dev tạo
  bằng `python -m venv .venv` rồi cài `requirements.lock` + `pytest` + `markdown-it-py`).
- Lỗi đã biết → viết test tái hiện trước, sửa sau.
- Không nuốt exception; thông báo dễ hiểu cho Claude/người dùng; dừng giữa chừng giữ kết quả, ghi atomic.
- Không log mật khẩu (vd mật khẩu PDF) hay nội dung tài liệu nhạy cảm.
