# LazyDoc — repo phát triển skill

Đây là nơi **phát triển** skill [LazyDoc](SKILL_README.md) cho Claude Code: đọc, tóm tắt, dịch tài liệu Word,
Excel, PowerPoint, PDF, ảnh ngay trong Claude Code, bằng usage của gói Claude người dùng đang có.

Repo dùng để sửa lỗi, thêm tính năng, chạy test, rồi **đóng gói** skill gửi cho người dùng. Người dùng
cuối không cần repo này. Họ chỉ cần thư mục skill đã đóng gói, kèm hướng dẫn trong
[SKILL_README.md](SKILL_README.md) (khi deploy, file này trở thành `README.md` của skill).

## Cách skill hoạt động

- **Phần xác định chạy bằng Python** (`lazydoc_core/`): đọc file thành Markdown, thu thập chuỗi cần dịch,
  ghép bản dịch vào file gốc mà vẫn giữ định dạng.
- **Phần cần suy luận do Claude làm:** tóm tắt, dịch, chép chữ từ ảnh.
- **Script và Claude trao đổi qua file trên đĩa.** `SKILL.md` là bộ định tuyến; hướng dẫn chi tiết từng
  luồng nằm trong `guides/`, được phát qua lệnh `lazydoc.py guide <tên>`.

Thiết kế đầy đủ, kèm lý do của từng quyết định, nằm trong [docs/design.md](docs/design.md). Đây là
nguồn sự thật, nên đọc trước khi sửa lớn.

## Cấu trúc

| Đường dẫn | Nội dung | Được deploy |
|---|---|---|
| `SKILL.md` | Định tuyến luồng việc, quyền `allowed-tools` | ✓ |
| `SKILL_README.md` | Hướng dẫn người dùng → `README.md` của skill | ✓ |
| `scripts/lazydoc.py` | Launcher Claude gọi | ✓ |
| `guides/` | Hướng dẫn từng luồng (chuyển Markdown, tóm tắt, dịch, glossary, đọc ảnh) | ✓ |
| `lazydoc_core/` | Lõi Python: `readers/` đọc file, `markdown/` dựng `.md`, `writers/` + `translate/` dịch, `bootstrap.py` cài môi trường | ✓ |
| `requirements.lock` | Thư viện runtime (ghim version), cài vào `~/.lazydoc/venv` của người dùng | ✓ |
| `tests/` | Test pytest (mirror `lazydoc_core/`), file mẫu trong `tests/fixtures/` | |
| `tools/deploy.py` | Đóng gói phần chạy vào thư mục skill | |
| `bench/` | Thử nghiệm so sánh chất lượng tóm tắt (xem `bench/summarize/README.md`) | |
| `docs/design.md` | Tài liệu thiết kế | |
| `CLAUDE.md` | Quy ước phát triển (Claude Code tự đọc khi làm việc trong repo) | |

## Chuẩn bị môi trường dev

Cần Python 3.10+.

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock pytest markdown-it-py   # macOS/Linux: .venv/bin/python
```

## Quy trình sửa → test → deploy

1. **Sửa** code/guide trong repo, không sửa trong `~/.claude/skills/lazydoc/`, vì lần deploy sau sẽ ghi
   đè. Với lỗi đã biết: viết test tái hiện trước, sửa sau.
2. **Test:**
   ```bash
   .venv/Scripts/python.exe -m pytest            # nhanh, ~10 giây
   .venv/Scripts/python.exe -m pytest -m slow    # thêm test cài venv thật (cần mạng)
   ```
3. **Deploy** vào Claude Code trên máy mình:
   ```bash
   .venv/Scripts/python.exe tools/deploy.py      # mặc định ~/.claude/skills/lazydoc
   ```
   Lệnh này thay **toàn bộ** thư mục đích bằng phần chạy (bảng trên), và Claude Code nhận bản mới ngay.
   Dùng `--target <thư mục>/lazydoc` để deploy chỗ khác, ví dụ `<dự án>/.claude/skills/lazydoc`.
4. **Thử end-to-end** từ một thư mục *ngoài* repo, để giống điều kiện người dùng thật:
   ```bash
   MSYS_NO_PATHCONV=1 claude -p "/lazydoc tóm tắt bao-cao.docx" --output-format stream-json --verbose </dev/null > out.jsonl
   ```
   Kiểm tra `permission_denials` trong `out.jsonl` phải rỗng. `MSYS_NO_PATHCONV=1` chỉ cần khi chạy từ Git
   Bash, nếu không `/lazydoc` bị đổi thành đường dẫn Windows.

## Phát hành bản mới

1. Tăng `__version__` trong `lazydoc_core/__init__.py`.
2. Chạy test, rồi deploy.
3. Zip thư mục skill, giữ thư mục `lazydoc` ở gốc file zip:
   ```powershell
   Compress-Archive -Path "$env:USERPROFILE\.claude\skills\lazydoc" -DestinationPath lazydoc-<version>.zip
   ```
4. Gửi file zip. Người nhận giải nén vào `~/.claude/skills/` theo [SKILL_README.md](SKILL_README.md).

Đổi `requirements.lock` thì máy người dùng tự phát hiện ở lần chạy sau và hỏi cài lại thư viện.

## Quy ước chính

Chi tiết trong [CLAUDE.md](CLAUDE.md). Tóm tắt:

- Tài liệu, comment, docstring viết **tiếng Việt có dấu**; tên biến, hàm, class viết tiếng Anh.
- **Không ghi state vào thư mục skill.** Venv, log, glossary nằm ở `~/.lazydoc/`.
- `SKILL.md` gọi file của skill qua `${CLAUDE_SKILL_DIR}`. Mỗi script khai báo `allowed-tools` cho cả
  `Bash(...)` lẫn `PowerShell(...)`. Không bắt Claude Read file trong thư mục skill: dùng lệnh `guide`.
- File mới cần khi chạy mà nằm ngoài các mục được deploy → thêm vào `INCLUDE_FILES`/`INCLUDE_DIRS` của
  `tools/deploy.py`.
- Việc tốn nhiều usage (nhiều batch dịch, nhiều trang cần đọc ảnh) phải báo ước lượng và hỏi người dùng
  trước.
