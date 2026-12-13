# LazyDoc (skill) — Tài liệu thiết kế

> Bản chuyển hướng LazyDoc từ **ứng dụng desktop tự gọi API** sang **bộ Agent Skills**
> chạy bằng chính gói AI mà người dùng đã đăng ký. Giai đoạn đầu nhắm tới **Claude Code**.
>
> Tool cũ (repo `lazydoc`, thư mục `src/`, PySide6) **giữ nguyên, không sửa**. Skill này nằm ở
> `~/.claude/skills/lazydoc/` (mục 3). Code được port từ tool cũ sang và các lỗi đã biết được sửa
> **trong skill** (mục 8.3). Đường dẫn `src/...` trong tài liệu này là của tool cũ.

---

## 1. Mục tiêu & lý do pivot

Sau thời gian dùng tool, có ba pain point rõ:
1. Người dùng không muốn tự tạo API key AI.
2. Phần đông muốn tận dụng usage của gói đã đăng ký (Claude Pro/Max, Copilot...).
3. Tự gọi API có rủi ro bảo mật (lưu key, mã hóa key, rò key qua log).

Hướng giải quyết: đóng gói **logic extract/reinject có sẵn** (IP thật của tool) thành các
**script deterministic**, còn phần **suy luận** (tóm tắt, dịch, OCR) giao cho AI host thực thi
bằng usage của người dùng. Không còn API key, không encryption key, không cost tracking.

> **Lưu ý về dữ liệu:** pivot loại bỏ rủi ro *quản lý key*, nhưng nội dung tài liệu **vẫn được gửi
> tới AI host** (Anthropic) như mọi hội thoại Claude Code khác. Tài liệu mật vẫn phải tuân theo
> chính sách dữ liệu của gói người dùng đang dùng.

### Được và mất

**Được:** bỏ toàn bộ bề mặt bảo mật liên quan key; dùng usage đã trả tiền; thêm artifact `.md`
cấu trúc; xử lý theo folder linh hoạt; kết quả dở dang được lưu bền trên đĩa; composable với
việc khác trong Claude Code; **Q&A trên tài liệu có sẵn miễn phí** (thay `qa_module` — người dùng
hỏi thẳng Claude trên file `.md` đã convert); **OCR bằng chính Claude** cho PDF scan (Claude
đọc ảnh như trong chat, không cài công cụ OCR nào); sửa được các lỗi fidelity của writer cũ; codebase nhỏ hơn nhiều.

**Mất / bị giới hạn (chấp nhận):**
- Toàn bộ GUI: hoạt ảnh máy xay, typing effect, bảng file, widget cost, drag & drop.
- Pipeline xác định lặp-lại-được → agent-in-the-loop, kết quả có độ biến thiên.
- Chọn provider (Gemini/OpenAI) → bị buộc vào AI của host (Claude).
- Luồng một-nút tự động → hội thoại nhiều bước; file lớn cần lặp qua nhiều batch.
- Phân phối self-contained → phụ thuộc Python trên máy người dùng (deps tự cài vào venv riêng).
- **Bỏ hẳn** chế độ dịch offline Argos (không còn model 1-2GB).
- File lớn / PDF scan nhiều trang **ăn nhiều usage/rate limit** của gói (xem mục 12).

---

## 2. Nguyên tắc kiến trúc

1. **Tách phần xác định khỏi phần AI.**
   - *Deterministic (lõi, code thuần):* file → markdown; render trang PDF cần OCR; thu thập chuỗi
     cần dịch → manifest; ghép bản dịch → file gốc giữ format.
   - *Reasoning (giao cho AI host):* tóm tắt; dịch các chuỗi trong manifest; chép lại nội dung
     trang ảnh (OCR).
2. **File trên đĩa là interface giữa script và AI.** Script không "gọi" AI; nó chuẩn bị input
   và nhận output qua file.
3. **Giữ giao thức writer của tool cũ, port kèm sửa lỗi.** Giữ interface
   `write_translated(source, output, translate_fn)` và cơ chế collect → lookup theo chuỗi (mục 8.2);
   phần duyệt/ghép bên trong writer được port và **sửa các lỗi đã tái hiện** (mục 8.3). Fidelity
   mục tiêu: **≥ tool hiện tại**, được bảo vệ bằng test hồi quy và kiểm tra bất biến.
4. **Progressive disclosure:** `SKILL.md` gọn, chi tiết dùng chung phát qua `LAZYDOC guide <tên>` (không Read file trong thư mục skill — nằm ngoài thư mục làm việc nên bị hỏi quyền), logic đẩy sang script.
5. **An toàn ghi file:** ghi atomic (temp cùng thư mục → `os.replace`); không bao giờ ghi đè file
   gốc; manifest + file batch là checkpoint bền.

---

## 3. Cấu trúc dự án & phân phối

### Quyết định: một skill cá nhân tự chứa, phân phối bằng file zip

Ban đầu dự án là một Claude Code plugin (5 skill trong marketplace `syd-skills`). Đã chuyển sang **một
skill duy nhất `lazydoc`**, tách hai nơi song song:

- **Repo phát triển** `C:\Project\lazydoc-skill` — code, test, tài liệu, venv dev; sửa skill tại đây.
- **Bản chạy** `~/.claude/skills/lazydoc/` — output do `tools/deploy.py` sinh ra (thay toàn bộ mỗi lần
  deploy), chỉ chứa phần chạy, giống hệt bản người khác nhận. Chia sẻ = zip thư mục này.

| Tiêu chí | Plugin (bỏ) | Skill cá nhân tự chứa (chọn) |
|---|---|---|
| Cài | Thêm marketplace + `/plugin install` | Giải nén zip vào `~/.claude/skills/` (hoặc `<dự án>/.claude/skills/` cho cả nhóm) |
| Cập nhật | Theo `version` trong `plugin.json` | Xóa thư mục cũ, giải nén bản mới; `doctor` tự phát hiện `requirements.lock` đổi |
| Lõi Python dùng chung | `${CLAUDE_PLUGIN_ROOT}` | Một skill nên lõi nằm ngay trong thư mục skill, launcher dùng `parents[1]` |
| Venv | `${CLAUDE_PLUGIN_DATA}` | `~/.lazydoc/venv` (cạnh glossary chung) — không nằm trong thư mục skill vì cập nhật = thay cả thư mục |
| Tên lệnh | `/lazydoc:translate-docs`... | `/lazydoc <yêu cầu>` hoặc nói thường; SKILL.md định tuyến tới guide |
| Agent khác (Phase 4) | Định dạng riêng của Claude Code | Gần chuẩn mở Agent Skills hơn (thư mục có `SKILL.md` + script) |

Lý do: người dùng không phải dev thấy marketplace phiền; một thư mục tự chứa dễ chia sẻ và dễ đưa sang agent
khác. Gộp 5 skill thành 1 vì skill cá nhân không có namespace (`help`, `setup` dễ trùng tên skill khác) và
lõi Python chỉ cần một bản. Mất: tự cập nhật theo version, `model: haiku` riêng cho setup/help,
`disable-model-invocation` cho setup — chấp nhận được.

### Bố cục

```
lazydoc-skill/                     # repo phát triển; phần trên vạch được deploy thành ~/.claude/skills/lazydoc/ (= ${CLAUDE_SKILL_DIR})
├── SKILL.md                       # bộ định tuyến: chọn luồng → `LAZYDOC guide <luồng>`; bước môi trường dùng chung
├── SKILL_README.md                # hướng dẫn người dùng → deploy thành README.md (in qua `LAZYDOC guide readme`)
├── scripts/lazydoc.py             # launcher ~10 dòng
├── guides/                        # hướng dẫn phát qua `LAZYDOC guide <tên>`
│   ├── to-markdown.md             # luồng chuyển Markdown
│   ├── summarize.md               # luồng tóm tắt (template báo cáo)
│   ├── translate.md               # luồng dịch
│   ├── glossary.md                # quản lý glossary
│   ├── convert.md                 # các bước convert dùng chung (chọn file, convert, đọc ảnh)
│   ├── vision.md                  # cách chép chữ trang ảnh / mô tả ảnh nhúng
│   └── translate-batch.md         # quy tắc dịch một batch, giữ tag inline (cho cả subagent)
├── lazydoc_core/                  # package Python — lõi, headless, không AI/API
│   ├── bootstrap.py               # chỉ stdlib: doctor, setup, guide, chuyển tiếp lệnh sang venv
│   ├── cli.py                     # chạy trong venv: check-imports, scan, convert, translate-*, glossary
│   ├── readers/                   # port từ src/processors/, mở rộng chart data + phân loại trang PDF
│   ├── writers/                   # port từ src/writers/ + sửa lỗi (mục 8.3)
│   ├── markdown/                  # dựng .md cấu trúc (fidelity)
│   ├── translate/                 # collect/mask/tag inline/batch/lookup, job prepare/status/apply
│   ├── content_filter.py          # port từ src/core/content_filter.py
│   ├── fileio.py                  # ghi atomic, sanitize tên file
│   └── glossary.py                # đọc/ghi/merge glossary.json, import CSV + SQLite cũ
├── requirements.lock              # deps ghim version
│   --- phần dưới chỉ có trong repo phát triển, không deploy ---
├── tests/                         # mirror lazydoc_core/ + bộ file mẫu thật (golden files)
├── tools/deploy.py                # copy phần chạy → ~/.claude/skills/lazydoc/ (thay toàn bộ)
├── docs/design.md
├── README.md                      # hướng dẫn cho người phát triển (repo dùng để làm gì, test, deploy, phát hành)
├── CLAUDE.md                      # quy ước phát triển skill
├── pyproject.toml                 # cấu hình pytest
└── .venv/                         # venv dev (deps + pytest) — skill không dùng, skill chạy bằng ~/.lazydoc/venv
```

Version phát hành lấy từ `lazydoc_core/__init__.py` (`__version__`). `deploy.py` dựng bản mới trong thư mục
tạm rồi mới tráo vào; từ chối đích không tên `lazydoc`, đích lồng với repo, hoặc đích đã có mà không phải
skill. Zip để chia sẻ giữ thư mục `lazydoc/` ở gốc để người nhận giải nén thẳng vào `~/.claude/skills/`.

### Cách SKILL.md gọi script

- `SKILL.md` gọi (giữ nguyên ngoặc kép): `python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" <lệnh> ...`.
  `scripts/lazydoc.py` thêm gốc skill vào `sys.path` rồi gọi `lazydoc_core.bootstrap.main`. `bootstrap.py`
  chỉ dùng thư viện chuẩn (có test kiểm tra import): tự xử lý `doctor`/`setup`/`guide`, lệnh khác chuyển
  sang `python -m lazydoc_core.cli` bằng Python của venv (ép UTF-8 cho console Windows).
- Frontmatter khai báo cùng pattern để chạy **không bị hỏi quyền** (Claude Code thay `${CLAUDE_SKILL_DIR}`
  cả trong thân SKILL.md lẫn rule Bash của `allowed-tools`):
  ```yaml
  allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) Bash(py -3 "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) PowerShell(python "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) PowerShell(py -3 "${CLAUDE_SKILL_DIR}/scripts/lazydoc.py" *) ...
  ```
  Trên Windows Claude Code có cả tool Bash lẫn PowerShell → phải cho phép cả hai (`tests/test_skills.py`).
  Một skill nên `allowed-tools` là hợp của mọi luồng (đọc ảnh, ghi vision, ghi summary, đọc batch, ghi `.tgt.json`).
- **Guide thay cho Read file:** thư mục skill nằm ngoài thư mục làm việc → Read file trong đó bị hỏi quyền;
  lệnh `LAZYDOC guide <tên>` đã được phép nên dùng để phát hướng dẫn. Guide không dùng `$ARGUMENTS` (chỉ
  SKILL.md được thay biến).
- Mọi lệnh in **JSON có trường `exit_code`**: `0` ok, `1` lỗi, `2` sai tham số, `3` cần setup,
  `4` Python quá cũ. `SKILL.md` dặn Claude chạy lệnh **nguyên văn, không nối thêm** (`; echo $?`,
  `&&`...) — lệnh ghép không khớp `allowed-tools` và bị chặn quyền.

**Đã kiểm chứng end-to-end (Windows, Claude Code 2.1.226, `claude -p` từ thư mục tạm ngoài skill,
2026-12-10):** ba luồng chuyển Markdown (docx), dịch (xlsx → en), tóm tắt (docx) — `permission_denials`
rỗng ở mọi lệnh launcher và Read/Write. Lưu ý khi chạy thử từ Git Bash:
- Phải đặt `MSYS_NO_PATHCONV=1`: Git Bash đổi tham số `/lazydoc ...` thành `C:/Program Files/Git/lazydoc ...`
  → prompt không còn là lệnh skill, model tự gọi tool Skill và bị hỏi quyền "Execute skill: lazydoc".
- Người dùng thật: lần đầu Claude tự gọi skill (không qua `/lazydoc`) sẽ hiện hộp thoại cho phép skill.

---

## 4. Cơ chế deps

### Quyết định: venv riêng trong `~/.lazydoc/venv`, tạo một lần sau khi người dùng đồng ý

Người dùng chỉ cần **Python ≥ 3.10**. Mọi thư viện cài vào `~/.lazydoc/venv` (đổi được bằng `--data` hoặc biến môi trường `LAZYDOC_DATA_DIR`).

| Phương án | Đánh giá |
|---|---|
| `pip install` vào Python chung của máy | **Loại.** Làm bẩn môi trường, xung đột version với project khác của người dùng; Python từ Homebrew/Linux mới chặn luôn (`externally-managed-environment`). |
| Bắt buộc cài `uv` | **Không bắt buộc.** Thêm một bước cài cho người không phải dev. |
| **venv riêng trong `~/.lazydoc/venv` (chọn)** | Cô lập hoàn toàn; bền qua các lần thay thư mục skill; gỡ = xóa `~/.lazydoc/venv`; version ghim trong `requirements.lock` nên ai cũng chạy cùng bộ thư viện đã test. |

Luồng:
1. Mỗi `SKILL.md` chạy `lazydoc.py doctor` đầu tiên. Nếu `python` không có hoặc là alias giả của
   Microsoft Store, thử `py -3`; không có → hướng dẫn cài Python, dừng. (Không dùng `python3` trên
   Windows — thường chính là alias giả đó.)
2. `doctor` báo venv `missing` / `outdated` (hash `requirements.lock` khác stamp) / `broken` (thiếu
   interpreter, cài dở, hoặc thư viện không import được) → Claude **hỏi người dùng một lần**:
   "Cần cài thư viện (~130 MB) vào thư mục riêng `~/.lazydoc`, không ảnh hưởng Python của máy.
   Đồng ý?" → chạy `lazydoc.py setup`. Có thể gọi tay bất cứ lúc nào qua `/lazydoc setup`.
   Venv đủ bộ đo thực tế: **~125 MB**, cài bằng pip mất khoảng 20 giây (khi pip đã có cache).
3. `setup` dùng `uv` nếu máy có sẵn (nhanh hơn nhiều), không có thì dùng `python -m venv` + `pip`.
   Cả hai cho ra **cùng một venv** ở cùng chỗ nên chỉ khác tốc độ, không khác hành vi.
4. Bản skill mới làm đổi `requirements.lock` → lần chạy sau `doctor` phát hiện và hỏi lại.

Công cụ ngoài Python, chỉ báo khi cần:
- `.doc` / `.ppt` → cần **LibreOffice** (`soffice`) để chuyển sang `.docx`/`.pptx`.
- **Không** dùng công cụ OCR ngoài (Tesseract...) — OCR do Claude tự đọc ảnh (mục 6.3), người dùng
  không phải cài thêm gì.

---

## 5. Quy ước UX dùng chung mọi skill

Trong `SKILL.md`, hướng dẫn Claude:
1. Nhận đường dẫn file/thư mục từ hội thoại.
2. Nếu là thư mục hoặc glob nhiều file → **liệt kê danh sách đánh số** (tên + size + định dạng),
   bỏ qua file không hỗ trợ và file tạm Office (`~$*.xlsx`).
3. **Hỏi người dùng chọn** file nào; hỗ trợ nhập nhiều số, khoảng (`1-3`) hoặc **"tất cả"**.
4. Nếu chỉ có đúng 1 file phù hợp → bỏ qua bước hỏi.
5. Suốt quá trình, Claude **tường thuật trạng thái từng file bằng text** (✓ / ✗ kèm lý do /
   đang xử lý) — không cần bảng trạng thái.
6. **Vị trí output mặc định:** thư mục `lazydoc-output/` cạnh file gốc; người dùng có thể chỉ định
   khác. Không bao giờ ghi đè file gốc; trùng tên → thêm hậu tố ` (1)`, ` (2)`.
7. Lỗi một file không dừng cả lô — báo ✗ + lý do, xử lý tiếp file sau.
8. Trước việc tốn usage lớn (PDF scan nhiều trang, file dịch nhiều batch) → báo ước lượng số
   trang/batch và hỏi xác nhận.

---

## 6. Skill: `doc-to-markdown`

**Vai trò:** chuyển tài liệu phức tạp thành `.md` **bảo toàn cấu trúc**, vừa cho người đọc vừa
làm **context chất lượng cao** cho AI. Đây là kiểu extract MỚI: `ExtractedContent` của tool cũ
chỉ gom text phẳng theo section làm nguyên liệu cho prompt, `markdown/` phải dựng lại cấu trúc.

**Cơ chế:** deterministic (`convert`) + bước OCR do Claude làm cho các trang ảnh của PDF (mục 6.3).

### 6.1. Spec fidelity

| Thành phần | Cách xử lý trong `.md` |
|---|---|
| Heading / cấu trúc | Giữ phân cấp gốc: Word headings; tên sheet; tiêu đề slide → `#`, `##`... |
| Bảng | → markdown table. **Merged cells:** điền giá trị ô gộp vào các ô liên quan. Hàng/cột rỗng lọc bằng `content_filter`. |
| Nhiều sheet (Excel) | Mỗi sheet hiển thị một section riêng, có tiêu đề; sheet ẩn bỏ qua + cảnh báo. Chartsheet (sheet chỉ chứa biểu đồ) → section với số liệu biểu đồ. Hàng/cột ẩn (kể cả hàng đang bị lọc) có dữ liệu vẫn đưa vào + cảnh báo (`.xlsx` và `.xls`). |
| Vùng dữ liệu (Excel/CSV) | Mỗi vùng ô liền kề (cho phép cách 1 hàng/cột trống) thành **một bảng riêng**; hàng/cột rỗng bị lọc; bảng, ảnh, shape, biểu đồ xếp theo vị trí hàng. Hàng đầu chỉ có một ô chữ (vd tiêu đề gộp A1:H1) và ngay sau là hàng nhiều ô → tiêu đề bảng (tối đa 3 hàng), không lấy làm hàng tiêu đề cột. Hàng đầu toàn chữ → hàng tiêu đề, ngược lại dùng nhãn cột Excel (B, C...). |
| Giá trị ô (Excel) | Giá trị đã tính của công thức, định dạng số/ngày cơ bản (`12.34%`, `1,234,568`, ngày ISO). File chưa được Excel tính lại → hiện chuỗi công thức + cảnh báo. |
| Sheet lớn | Mặc định tối đa **2000 hàng có dữ liệu/sheet** (`--max-rows N`, `0` = không giới hạn); phần bị cắt được báo trong cảnh báo và front matter (`truncated_rows`). Hàng bị cắt vẫn giữ trong `Table.omitted_rows` (không render) để `table_stats` tính trên toàn bộ dữ liệu. |
| Danh sách đánh số (Word) | Nhãn thật theo `numbering.xml` (`lvlText` như `Điều %1.`, `%1.%2`, định dạng decimal/chữ/La Mã, `start`, `startOverride`; bộ đếm theo `abstractNum` nên danh sách chen đoạn vẫn đánh số tiếp), kể cả heading đánh số (`Chương I ...`) và đoạn đánh số trong ô bảng. `ListItem.label` giữ nhãn gốc; renderer dùng nhãn số thuần (`3.`) làm ký hiệu danh sách, nhãn khác thành `- a) ...`. Ký hiệu `w:sym` Wingdings/Symbol (☐ ☑ ✓) → ký tự Unicode. |
| Shape + connector (Excel) | Chữ các shape + quan hệ mũi tên nối (`stCxn`/`endCxn`) gộp thành chuỗi `Step 1 → Step 2 → Step 3`. |
| CSV/TSV | Tự nhận encoding (UTF-8/BOM, UTF-16, Shift-JIS, Windows tiếng Việt cp1258 — chuẩn hóa NFC) và dấu phân cách (`,` `;` tab `\|`). |
| `.xls` | xlrd: chỉ giá trị ô và ô gộp (không ảnh/shape/biểu đồ). |
| Slide (PPT) | Mỗi slide một section `Slide N: <tiêu đề>`; slide ẩn vẫn đưa vào, tiêu đề thêm `(ẩn)`. Khối trên slide sắp theo vị trí đọc. Placeholder/textbox → đoạn văn hoặc bullet nhiều cấp (bullet tường minh `buChar`/`buAutoNum`/`buNone`, còn lại theo loại placeholder); shape hình học có chữ → khối "Hình khối" + connector. Bỏ footer/số slide/ngày của master. Video/âm thanh chỉ ghi vị trí. |
| Speaker notes (PPT) | Khối riêng "Ghi chú" dưới mỗi slide. |
| Metadata | Khối đầu file: nguồn, số trang/sheet/slide, ngày convert, ước lượng token, trang nào lấy từ OCR. |
| **Shapes/sơ đồ/biểu đồ** | **Phân lớp** (mục 6.2). |
| **Ảnh** | Xuất ra thư mục assets (mục 6.4) + chèn link `![...](...)` ngay sau đoạn chứa ảnh; Claude viết mô tả nội dung ngay dưới ảnh (mục 6.3). |
| PDF | Theo loại từng trang (mục 6.3). |
| File ảnh (`.png/.jpg/...`) | Không convert — Claude đọc ảnh trực tiếp (thay AI vision của tool cũ). |
| Công thức (OMML) | Chuyển sang chữ tuyến tính giữ cấu trúc: `x=(-b±√(b^2-4ac))/(2a)`, `x_(i+1)`, `∑_(i=1)^n i`. |
| Textbox / shape (Word) | Gộp các shape cùng đoạn thành một khối "Hình khối", sắp theo **vị trí đọc** (trên→dưới, trái→phải) vì Word lưu theo thứ tự vẽ. |
| Chú thích cuối trang | `[^1]` trong đoạn + `[^1]: nội dung` ở cuối file (cú pháp footnote GFM). |
| **Bỏ qua (có chủ đích)** | Comment của người duyệt, header/footer, mục lục tự động (trùng heading), nội dung đã xóa trong tracked changes (còn tracked changes chưa chấp nhận → cảnh báo, vì `.md` là bản "chấp nhận hết"). |

### 6.2. Shapes / biểu đồ — chiến lược phân lớp

1. **Shape có text** (textbox, SmartArt, bảng): extract text **và quan hệ** — connector dạng
   `A → B → C` (`readers/xlsx_reader.py`), SmartArt theo cấp cha–con từ data model
   `diagrams/dataN.xml` (`readers/smartart.py`), hiển thị danh sách lồng trong khối "SmartArt".
2. **Biểu đồ Office** (`readers/charts.py`, dùng chung Word/Excel/PowerPoint): đọc **cache số liệu**
   trong XML (`c:cat`, `c:val`, `c:xVal`/`c:yVal`, tên series, tiêu đề, tiêu đề trục theo vị trí trục)
   → bảng markdown. Hỗ trợ cột/thanh/đường/tròn/vùng/scatter/biểu đồ kết hợp, danh mục nhiều cấp.
   Biểu đồ không có cache (vd sinh bằng code) → Excel lấy giá trị từ ô theo tham chiếu `c:f`; Word chưa
   làm (dữ liệu nằm trong workbook nhúng) → chỉ có tiêu đề/tên series + cảnh báo.
3. **Ảnh raster / sơ đồ không có lớp text:** xuất ảnh + link tham chiếu.
4. **Kèm ảnh export khi có sẵn** để AI đối chiếu. Shape/chart vector không có sẵn ảnh; render cần
   LibreOffice → để phase sau.

Lý do không "để ảnh hết cho gọn": `.md` là artifact tái dùng — text grep/diff được, nhẹ, mang nghĩa
mà không bắt buộc gọi vision (tốn token/latency). Ảnh tham chiếu là fallback.

### 6.3. PDF — phủ đủ mọi loại

"Không copy được" thực tế có 3 nguyên nhân khác nhau, cần xử lý khác nhau. `convert` **phân loại
từng trang** (một file có thể lẫn nhiều loại):

| Loại trang | Dấu hiệu (deterministic) | Xử lý |
|---|---|---|
| **Text** | ≥ 25 ký tự lớp chữ, không có dấu hiệu lỗi | Dựng cấu trúc bằng PyMuPDF (chi tiết dưới). |
| **Scan / ảnh** | < 25 ký tự và ảnh phủ ≥ 50% trang; **hoặc** ảnh phủ ≥ 85% trang mà lớp chữ phủ < 10% diện tích (vd scan có dòng "Ký bởi..." của phần mềm ký số — trước đây ảnh nền bị bỏ, mất cả trang) | **OCR** (dưới). |
| **Chỉ có nét vẽ** | < 25 ký tự, ≥ 200 nét vẽ (chữ đã chuyển thành đường vẽ khi xuất từ Canva/Illustrator, hình vẽ dày đặc) — trước đây thành "trang trống", mất cả trang | **OCR**. Trang text dựng ra rỗng (trang trống thật, chỉ có header/footer) → cảnh báo kèm số trang. |
| **Text lỗi font** | ≥ 8% ký tự lỗi (`U+FFFD`, vùng private-use trừ bullet Symbol/Wingdings), **hoặc** ≥ 5% ký hiệu đặc trưng TCVN3 (`§ ® ¸ µ ¶`...), **hoặc** ≥ 12% chữ Latin-1 không thuộc tiếng Việt (bắt VNI; tiếng Đức/Pháp thật < 8%) | Coi như scan → **OCR**. (Tùy chọn sau: bộ chuyển mã TCVN3/VNI → Unicode, rẻ hơn OCR.) |
| **Hỗn hợp** | Có text + ảnh lớn chứa chữ (ảnh chụp bảng, sơ đồ) | Extract text + xuất ảnh; Claude đọc ảnh bổ sung khi cần. |

Dựng cấu trúc trang có chữ (`readers/pdf_reader.py`, chỉ dùng PyMuPDF — đã bỏ pdfplumber):
- **Một mạch liên tục**, không tách section theo trang (heading không bị ngắt); mốc `<!-- trang N -->`,
  trang cần OCR: `<!-- trang N: cần OCR (lý do) -->` + `ocr_pages` trong front matter.
- **Header/footer:** dòng ở 10% trên/dưới trang lặp lại (bỏ khác biệt số, vd số trang) ở ≥ 50% số trang
  → bỏ.
- **Heading:** cỡ chữ ≥ 115% cỡ chữ thường (trung vị theo số ký tự, **không tính chữ trong bảng/hình
  vẽ**), tối đa 3 cấp theo cỡ; dòng đơn in đậm ngắn không kết thúc bằng dấu câu → cấp kế tiếp. Xét
  **từng dòng**, không cả khối.
- **Đoạn / danh sách:** nối dòng, bỏ gạch nối cuối dòng khi từ bị ngắt; bullet (gồm bullet PUA của font
  Symbol ``, `·`) và số thứ tự → danh sách, cấp theo thụt lề. Nhãn gốc (`4.`, `a)`, `II.`) giữ trong
  `ListItem.label` — không đánh lại từ 1 (danh sách sang trang mới từng bị reset).
- **Nhiều cột:** tìm đường phân cột dọc; tách dòng của từng khối theo đường này (PyMuPDF có thể gộp
  dòng hai cột cùng tung độ), đọc hết cột trái rồi cột phải giữa các khối chạy ngang trang.
- **Bảng:** `page.find_tables()`. **Ảnh nhúng:** xuất (bỏ icon < 30pt và ảnh nền ≥ 85% trang).
- **Hình vẽ vector** (biểu đồ, SmartArt đã "in" ra PDF): gom cụm nét vẽ (`cluster_drawings`, gộp lặp
  các cụm cách nhau ≤ 15pt), vùng ≥ 1.5% trang → **render thành ảnh** + nhãn chữ bên trong vào khối
  "Chữ trong hình". PDF không còn số liệu biểu đồ → ảnh là nguồn để Claude đọc khi cần.
- **Chuẩn hóa chữ:** chữ toán học Unicode (`𝑥`) → `x`, ligature → chữ rời, bỏ soft hyphen.
- PyMuPDF in gợi ý ra stdout → tắt (`no_recommend_layout`, `PYMUPDF_SUGGEST_LAYOUT_ANALYZER=0`) để
  không làm hỏng JSON.

Trường hợp đặc biệt:
- **Cần mật khẩu để mở** → hỏi người dùng mật khẩu (không lưu, không log).
- **Chỉ khóa quyền copy** (có owner password, không cần mật khẩu mở): lớp text vẫn đọc được bằng
  thư viện. Claude **báo cho người dùng biết file hạn chế sao chép** và chỉ tiếp tục khi họ xác
  nhận có quyền dùng nội dung.

**Claude đọc ảnh** (như trong chat — không công cụ OCR ngoài), hai loại việc dùng chung một cơ chế:
- **Chép chữ trang**: trang PDF scan / lỗi font và **file ảnh** (`.png .jpg .gif .webp .bmp .tif` —
  TIFF nhiều trang = nhiều trang). Chữ chép thay cho trang, **ngay trên ảnh gốc của trang**.
- **Mô tả ảnh nhúng** (Word/Excel/PPT/PDF, cả hình vẽ vector render từ PDF): 1–3 câu ý chính ảnh muốn
  truyền tải, viết bằng ngôn ngữ người dùng đang chat + chữ trong ảnh chép nguyên văn; hiển thị
  **ngay dưới ảnh** dạng `> **Mô tả ảnh:** ...`. Bỏ ảnh cạnh dài < 100px (icon, logo), ảnh trùng, ảnh
  EMF/WMF (Claude không đọc được — chỉ tham chiếu), ảnh trang scan (đã chép chữ).

Luồng:
1. `convert` render trang cần chép thành PNG cạnh dài 1568px (mức Claude đọc tốt; lớn hơn bị thu nhỏ).
   File ảnh Claude đọc được và không quá lớn giữ nguyên; BMP/TIFF/ảnh lớn → PNG.
   `convert` ghi `<tên>.vision/vision.json` (hash file gốc + danh sách việc) và trả về `vision` gồm
   `pending_pages` / `pending_images`, mỗi việc có `image` (ảnh cần xem) và `write_to` (file cần ghi:
   `page_007.md`, `image_image001.md`) với đường dẫn tuyệt đối.
2. **Mặc định làm hết.** ≤ 10 việc → làm luôn; > 10 việc → báo usage ước lượng (~3.000 token/trang,
   ~1.500 token/ảnh) và hỏi: làm hết / chỉ chép chữ trang / bỏ qua (chỉ giữ ảnh tham chiếu).
3. Claude làm theo hướng dẫn `LAZYDOC guide vision` (A: chép nguyên văn, không tóm tắt/dịch, bảng markdown,
   `[?]` chỗ không chắc, bỏ header/footer; B: mô tả ý chính + chữ trong ảnh). > 5 việc → chia nhóm 5
   việc cho **subagent song song**.
4. Chạy lại `convert` → ghép vào `.md`; luôn giữ ảnh gốc để đối chiếu khi Claude đọc sai; front matter
   `ocr_pages[].status` = `done`/`pending`.
5. Kết quả dùng lại khi **hash file gốc khớp** (tóm tắt rồi hỏi đáp không phải đọc ảnh lần 2); file gốc
   đổi → bỏ kết quả cũ, làm lại. Mô tả ảnh nhúng gắn với **hash nội dung ảnh** (`sha256` trong
   `vision.json`), không với tên `image00N`: tên là số thứ tự xuất ảnh, có thể dời khi bản skill mới đổi
   cách đọc dù file gốc không đổi → ghép theo tên sẽ gắn mô tả vào nhầm ảnh. File mô tả được đổi theo tên
   ảnh hiện tại; manifest cũ chưa có hash → bỏ mô tả cũ, Claude mô tả lại.
6. Ảnh Claude không đọc được → ghi `[không đọc được ảnh]`, `.md` chỉ còn tham chiếu ảnh.

Quyền trong `allowed-tools`: `Read(//**/*.assets/*)` (xem ảnh) + `Edit(//**/*.vision/*.md)` (ghi kết quả
— Claude Code chỉ xét rule `Edit` cho thao tác ghi, rule `Write(...)` bị bỏ qua). Đã kiểm chứng
end-to-end: PDF scan 2 trang (biên bản tiếng Việt có bảng + trang có biểu đồ) chép đúng; ảnh nhúng
trong Word/PowerPoint mẫu được mô tả đúng; không bị hỏi quyền.

**Không dùng OCR offline** (Tesseract...) để người dùng không phải cài thêm công cụ.

### 6.4. Output

- Mặc định trong `lazydoc-output/` cạnh file gốc: `<tên file gốc kèm đuôi>.md` +
  `<tên file gốc kèm đuôi>.assets/` (vd `Báo cáo.docx.md`) — giữ đuôi để `a.docx` và `a.xlsx` không
  đè nhau; tách thư mục ảnh theo file. Chạy lại ghi đè output cũ của chính file đó (atomic: ảnh ghi vào
  thư mục tạm rồi mới thay).
- Đầu file là front matter YAML (`source`, `format`, `pages`/`tables`/`images`..., `converted_at`).
- `convert` in JSON thống kê: số ký tự, **ước lượng token** (heuristic theo ký tự), outline (heading
  kèm số dòng), cảnh báo, số trang cần OCR → Claude quyết định đọc cả file hay theo đoạn.
- **`table_stats`** (`markdown/table_stats.py`): bảng ≥ 50 hàng dữ liệu được thống kê sẵn trong JSON — cột
  số (tổng/min/max/trung bình), cột phân loại (đếm từng giá trị, giá trị hiếm ở cuối), tổng cột số theo
  nhóm. Lý do (đo ở `bench/summarize`, 2026-12-11): gặp sheet 1600 hàng, Claude tự viết script
  (`python3 -c`, awk) để đếm/cộng → bị chặn quyền 4 lần mỗi lượt, `python3` trên Windows mở Microsoft Store,
  và hàng ngoại lệ duy nhất bị bỏ sót. `SKILL.md` cấm tự viết script, chỉ tới `table_stats` + Grep.
  Tính trên toàn bộ dữ liệu kể cả hàng bị `--max-rows` cắt (`rows_in_markdown` báo số hàng có trong `.md`).
  Dấu phân cách số: giá trị Excel luôn `.` thập phân (`Table.decimal_separator`); CSV/bảng khác nhận theo
  cả cột (`1.500.000` → kiểu VN). Cột mơ hồ (`1.500` đọc được cả hai cách) được phân xử nhờ số trơn trong
  cột (số trơn đều < 1000 → dấu là phân cách nghìn); vẫn mơ hồ → `number_ambiguous` báo cả hai bộ số,
  không đoán (đoán sai lệch 1000 lần).
- `scan` liệt kê file tài liệu trong thư mục (bỏ file tạm `~$`, file ẩn, `lazydoc-output/`) để người
  dùng chọn theo số.
- File không đọc hết được trong **một lần Read** (`est_tokens` > 20.000 hoặc > 1.800 dòng) có thêm `parts`:
  khoảng dòng chia sẵn tại heading, **không tạo file trung gian** (mục 7). Lý do: tool Read của Claude Code
  mặc định trả tối đa 2000 dòng và từ chối nội dung quá ~25.000 token — ngưỡng cũ (30.000 token) để lọt
  sheet 1600 hàng ~28.000 token (bench s1) và sheet hẹp 2000 hàng < 20.000 token nhưng > 2000 dòng; đọc một
  lần thì sót phần đuôi. Read không cắt dòng dài (đã kiểm chứng dòng 6.000 ký tự, Claude Code 2026-12). Ngoài `results`, JSON có `total_est_tokens` và — khi tổng > 60.000 — `read_groups`
  (mục 7). `convert` nhận cả thư mục (`--recursive` cho thư mục con) để bỏ lượt `scan` khi người dùng đã
  chọn "tất cả".

---

## 7. Skill: `summarize-docs`

**Vai trò:** tóm tắt một hoặc nhiều tài liệu bằng usage của AI host.

**Luồng:**
1. Chọn file, convert, đọc ảnh — cùng các bước với `doc-to-markdown` (`guides/convert.md`, được gộp vào
   `guide summarize` / `guide to-markdown` qua dòng `<!-- include: convert -->` để chỉ tốn một lượt gọi guide)
   (skill có launcher và `allowed-tools` riêng; **không** gọi lồng `doc-to-markdown` qua tool Skill vì
   quyền của skill được gọi lồng không có hiệu lực).
2. **Claude tự đọc `.md` và tóm tắt** (không gọi API riêng).
3. **File lớn** (`est_tokens` > 20.000 hoặc > 1.800 dòng): `convert` trả `parts` — khoảng dòng chia sẵn
   tại heading (cấp ≤ 3; phần quá lớn cắt tại dòng trống, cuối cùng theo dòng), mỗi phần ≤ 20.000 token
   và ≤ 1.800 dòng, **không tạo file trung gian** (`markdown/parts.py`). Phần bắt đầu giữa bảng kèm
   `table_header` (dòng tiêu đề cột) để người đọc phần đó biết cột nào là gì. Mỗi phần giao một subagent (Read với offset/limit) trả **ghi chú
   chi tiết** → Claude gộp; ghi chú vẫn quá lớn → tóm lược theo nhóm (thay chunking cũ, spec 3.4).
   Subagent bị chặn quyền đọc → Claude tự đọc tuần tự từng phần.
   **Nhiều file nhỏ có tổng lớn** (từng file không có `parts`): `convert` trả `read_groups` khi
   tổng > 60.000 token — gom file nhỏ và phần của file lớn thành nhóm ≤ 20.000 token, mỗi nhóm một
   subagent; tổng nhỏ hơn → Claude tự đọc hết từng file (file có `parts` thì đọc theo từng phần). Guide cấm dùng Grep thay cho đọc. Lý do (đo ở
   `bench/summarize` s3, 2026-12-12): 12 file, tổng ~42.000 token, guide cũ không có luật → Claude Grep
   dòng có chữ số rồi đọc 1 dòng/file, bỏ sót 3/12 sự kiện và khẳng định sai "không có sự kiện".
4. Mô tả ảnh / chữ chép từ trang scan đã nằm trong `.md`; chỉ mở ảnh gốc khi chữ không đủ nghĩa.
5. Báo cáo viết bằng **ngôn ngữ người dùng đang chat**, theo template chuyển từ
   `docs/summary_output_template.md` của tool cũ (giữ triết lý: hiểu mà không cần đọc file gốc; phân
   tích, bổ sung kiến thức, đề xuất hành động). Lưu cạnh `.md` output: 1 file → `<tên>.summary.md`,
   nhiều file → `summary-<YYYYMMDD-HHmm>.md`. Chat hiển thị bản ngắn + đường dẫn báo cáo.
6. Báo cáo dùng lại làm ngữ cảnh cho `translate-docs` (mục 8.6).

Đã kiểm chứng end-to-end **từ thư mục ngoài plugin/skill** (như khi cài thật): 2 file Word + Excel → convert,
mô tả ảnh, báo cáo đúng template, không bị hỏi quyền. Chưa chạy thật nhánh chia phần bằng subagent.

**Khác tool:** không typing effect / cost widget; không auto-lưu Downloads.

---

## 8. Skill: `translate-docs`

**Vai trò:** dịch tài liệu **giữ nguyên định dạng gốc**, bằng usage của AI host.

### 8.1. Định dạng hỗ trợ

| Đầu vào | Đầu ra | Ghi chú |
|---|---|---|
| `.xlsx` / `.xlsm` | cùng đuôi | Đã làm (T4, `writers/xlsx_writer.py`): một nhánh XML (mục 8.3) — `sharedStrings` và inline string (mỗi ô = 1 đơn vị, rich text theo tag, bỏ và xóa furigana `rPh` khi ô đã dịch), shape/SmartArt trong drawing qua `drawingml.py`; không dịch công thức, biểu đồ; tên sheet chỉ dịch khi không bị tham chiếu (tìm trên XML đã giải mã entity), làm sạch theo luật Excel (≤ 31 ký tự, bỏ `[]:*?/\`, tránh trùng), đồng bộ `docProps/app.xml`; bật `fullCalcOnLoad`; kiểm tra bất biến (công thức, ô gộp, sheet, hyperlink, anchor, ảnh). **Chữ trong công thức đi theo ô:** chuỗi `"..."` trong công thức / định dạng có điều kiện / defined name **trùng giá trị một ô chữ** được dịch cùng bản dịch của ô (vd `COUNTIF(B:B,"Đạt")` — không dịch thì `fullCalcOnLoad` làm kết quả thành 0 mà không báo); chuỗi khác (`"dd/mm/yyyy"`) giữ nguyên. Danh sách chọn (data validation `"a,b,c"`) dịch mọi lựa chọn (bản dịch có dấu phẩy / > 255 ký tự → giữ nguyên + cảnh báo). **Excel Table:** tên cột (`tableColumn@name`) đổi theo bản dịch ô tiêu đề (Excel yêu cầu khớp), tham chiếu cột `Bảng[Cột]`, `Bảng[[#This Row],[Cột]]` trong công thức đổi theo; bản dịch làm trùng tên cột → giữ tên + cảnh báo. File có macro (`vbaProject.bin`) → không đổi tên sheet (VBA gọi sheet theo tên). |
| `.xls` | `.xlsx` | Chuyển sang `.xlsx` bằng LibreOffice rồi dịch như trên. Không có LibreOffice → ghi mới từ giá trị (xlrd → openpyxl), **mất phần lớn formatting**, có cảnh báo. |
| `.docx` / `.doc` | `.docx` | Đã làm (T2, `writers/docx_writer.py`): sửa W1–W5 bằng tag inline + duyệt XML mọi `w:p` (thân, header, footer, footnote, endnote, bảng lồng, textbox); field nằm trọn trong đoạn = 1 placeholder; bookmark ôm trọn đoạn; đoạn không đổi giữ nguyên XML; tag hỏng → giữ nguyên đoạn + cảnh báo; kiểm tra bất biến khi apply. Content control trong đoạn (`w:sdt` inline — template, biểu mẫu, trang bìa) là khối bọc `⟦aN⟧` như hyperlink (lồng nhau được): chữ bên trong được dịch, `sdtPr` giữ nguyên, bỏ `dataBinding` (Word sẽ nạp lại giá trị gốc từ thuộc tính tài liệu). Có field REF/STYLEREF (kết quả là chữ gốc) → bật `w:updateFields` để Word hỏi cập nhật field khi mở (không dùng cho DOCPROPERTY — cập nhật nạp lại thuộc tính chưa dịch). SmartArt dịch qua `drawingml.py` (T3). `.doc` cần LibreOffice; không kiểm tra bất biến được với `.doc`/`.ppt` (gốc là file nhị phân). |
| `.pptx` / `.ppt` | `.pptx` | Đã làm (T3, `writers/pptx_writer.py` + `writers/drawingml.py` dùng chung): shape, nhóm, textbox, bảng, speaker notes, slide ẩn, SmartArt (data model + bản vẽ cache); sửa P1 (`a:br` → `\n`, run giữ định dạng bằng tag); field số slide/ngày = placeholder; không dịch layout/master và biểu đồ; kiểm tra bất biến (ảnh, khung đồ họa, shape, connector, field, link). `.ppt` cần LibreOffice. |
| `.csv`, `.tsv`, `.txt`, `.md` | cùng định dạng (UTF-8) | Đã làm (T1). Sửa lỗi writer cũ: đọc bằng bộ nhận diện encoding thay vì rơi về latin-1 (hỏng cp1258/Shift-JIS); CSV parse cả file (ô nhiều dòng không bị cắt), giữ dấu phân cách, thêm BOM khi gốc không phải UTF-8 thuần; TXT giữ kiểu xuống dòng; Markdown không dịch front matter, code block, cú pháp heading/danh sách/bảng. |
| `.pdf` | — | **TODO — chưa hỗ trợ** (hoãn, mục 8.4). `prepare` báo "chưa được hỗ trợ ở phiên bản này"; skill gợi ý luồng chuyển Markdown để đọc nội dung. |
| Ảnh | — | Không dịch (spec 4.3) — báo người dùng không dịch được file này. |

### 8.2. Luồng 3 bước & cơ chế ghép

```
1. prepare : chạy writer ở chế độ COLLECT → danh sách chuỗi (dedup) → mask → chia batch
2. AI      : đọc từng batch_XX.src.json → ghi batch_XX.tgt.json (id → bản dịch)
   status  : kiểm tra batch nào thiếu/lỗi → biết tiếp tục từ đâu
3. apply   : ghép lookup từ mọi .tgt → chạy writer ở chế độ LOOKUP → kiểm tra bất biến → ghi atomic
```

Writer không có khái niệm id vị trí: nó tự duyệt file và gọi `translate_fn(text) -> str` cho mỗi
đơn vị text. Tool cũ chạy writer **hai lần** (collect rồi lookup theo `text.strip()`). Skill giữ
nguyên giao thức này, chỉ tách hai lần chạy ra `prepare` / `apply` với dict lookup lưu trên đĩa:
- `id` trong manifest chỉ là số thứ tự chuỗi duy nhất (`u0001`...) để AI tham chiếu; khóa ghép thật
  là **chuỗi nguồn** (đã gồm tag inline, mục 8.3).
- Tính đúng dựa trên: writer duyệt deterministic + manifest lưu **SHA-256 file gốc**; `apply` từ chối
  chạy nếu file gốc đã đổi sau `prepare`.
- Cùng một chuỗi nguồn ở nhiều vị trí → cùng một bản dịch (giống tool cũ).
- `apply` giữ lại khoảng trắng đầu/cuối của chuỗi gốc khi thay.

### 8.3. Lỗi của writer cũ — sửa khi port sang `lazydoc_core/writers/`

Các lỗi dưới đây **đã được tái hiện** bằng cách chạy writer của tool cũ trên file mẫu. Chúng được
sửa trong dự án mới; tool cũ giữ nguyên.

| # | Định dạng | Lỗi | Hậu quả |
|---|---|---|---|
| W1 | docx | Gộp text mọi run vào run đầu tiên | Mất đậm/nghiêng/màu xen giữa đoạn |
| W2 | docx | `Run.text = ...` của python-docx xóa **mọi phần tử con** của run (trừ `rPr`) | **Ảnh inline** trong đoạn có chữ bị xóa |
| W3 | docx | Cùng nguyên nhân W2 | **Field** (số trang, mục lục, tham chiếu chéo) mất `fldChar`/`instrText` → thành chữ tĩnh; footnote/comment reference cũng bị xóa |
| W4 | docx | `paragraph.runs` bỏ qua run nằm trong `w:hyperlink` | Chữ trong link không được dịch và bị đẩy xuống cuối đoạn |
| W5 | docx | Chỉ duyệt bảng cấp 1 | Bảng lồng trong ô không được dịch |
| P1 | pptx | Gộp run qua ngắt dòng `a:br` | Toàn bộ chữ dồn lên trước ngắt dòng, dòng sau trống; mất định dạng |
| X1 | xlsx (ZIP) | Mỗi `<t>` của ô rich text dịch riêng | Câu bị cắt mảnh, dịch sai nghĩa |
| X2 | xlsx (ZIP) | Dịch cả phiên âm furigana `<rPh>` | Phiên âm tiếng Nhật thành rác |
| X3 | xlsx (openpyxl) | Ô công thức có value `"=SUM(...)"` kiểu str → đưa vào `translate_fn` | AI có thể sửa công thức |
| X4 | xlsx | Đổi tên sheet không cập nhật tham chiếu | Công thức ra `#REF!` |

**Cách sửa:**

1. **Đơn vị dịch = một đoạn** (`w:p` / `a:p` / `si`), text mang **tag inline** để giữ định dạng và
   phần tử không phải chữ (giải quyết W1–W4, P1, X1):
   - `⟦1⟧…⟦/1⟧`: nhóm run có định dạng khác định dạng nền. Định dạng nền = định dạng phủ nhiều ký
     tự nhất → **phần lớn đoạn văn không có tag nào**, AI dịch như text thường.
   - `⟦a1⟧…⟦/a1⟧`: hyperlink (giữ nguyên `r:id` / `hlinkClick`).
   - `⟦x1⟧`: placeholder cho phần tử không phải chữ — ảnh, **nguyên khối field** (begin → end),
     footnote/comment reference. Phần tử gốc được giữ nguyên, chỉ đổi vị trí theo bản dịch.
   - Ngắt dòng / tab: `\n`, `\t` (Word `w:br`/`w:tab`, PPT `a:br`).
   - Ký tự `⟦ ⟧` có sẵn trong văn bản được escape (như tool cũ).
   - Ghép lại: parse bản dịch → kiểm tra đủ tag, mỗi tag đúng một lần, lồng hợp lệ → tạo run mới
     clone `rPr` của run nguồn; placeholder chèn lại đúng phần tử gốc.
   - **Tag hỏng → fallback an toàn:** bỏ tag, đặt chữ vào một run định dạng nền, các phần tử
     placeholder giữ nguyên theo thứ tự gốc; ghi cảnh báo vào báo cáo. **Không bao giờ xóa phần tử
     không phải chữ.**
2. **Duyệt ở tầng XML** thay vì API cấp cao: mọi `w:p` trong body, header, footer, footnotes,
   endnotes → tự phủ bảng lồng (W5), textbox (cả nhánh `mc:Choice` lẫn `mc:Fallback`), content
   control. Bỏ qua text đã xóa trong tracked changes (`w:delText`). PPT: mọi `a:p` trong shape,
   group, bảng, notes; SmartArt (`ppt/diagrams/`) cần xác minh bằng file mẫu.
3. **XLSX: bỏ nhánh openpyxl, dùng một nhánh XML** (lxml; không dùng `xml.etree` vì đổi prefix
   namespace): `sharedStrings` (mỗi `si` = 1 đơn vị, rich text theo tag; bỏ qua và xóa `rPh` của
   chuỗi đã dịch — X2), inline string, drawings, tên sheet. Công thức nằm trong `<f>` nên không bao
   giờ bị chạm (X3 tự hết). Bật `fullCalcOnLoad` để Excel tính lại giá trị phụ thuộc chuỗi.
4. **Tên sheet (X4):** nếu công thức / defined name / chart có tham chiếu tên sheet → mặc định
   **không dịch tên sheet** và báo người dùng.
5. **Kiểm tra bất biến trong `apply`:** số lượng ảnh, field, hyperlink, footnote reference, shape ở file
   đích phải **bằng** file gốc; lệch → file đó ✗, không xuất output hỏng. Số tab / ngắt dòng được kiểm
   tra theo từng chuỗi ngay ở `status` (`tags.validate`): bản dịch thiếu/thừa `\t`, `\n` bị báo lỗi như
   sai tag (mất căn cột biểu mẫu, dòng ký tên).
6. **Test hồi quy:** mỗi lỗi trên thành một test với file mẫu nhỏ (golden file) trong `tests/writers/`.

### 8.4. Dịch PDF — TODO (hoãn)

**Trạng thái:** người dùng quyết định tạm thời **không hỗ trợ dịch PDF**, để phát triển sau. Writer
`.pdf` nằm trong `PLANNED_EXTENSIONS` (`writers/__init__.py`). Phần dưới là thiết kế + kết quả thử
nghiệm để làm tiếp sau này.

PDF là định dạng hiển thị, không phải chỉnh sửa → fidelity **thấp hơn Office**; báo rõ cho người
dùng trước khi dịch. Tool cũ không có writer PDF thật (chỉ trích chữ ra `.txt`) → không có lỗi cũ cần
port, làm mới hoàn toàn.

- **Trang text:** `PdfLayoutWriter` mới (cùng interface `write_translated`) dịch **tại chỗ** bằng
  PyMuPDF: đơn vị = khối chữ (`get_text("dict")` block ≈ đoạn văn / ô bảng, nối dòng, bỏ gạch nối cuối
  dòng, tag đậm/nghiêng); xóa text gốc bằng redaction theo từng dòng
  (`apply_redactions(images=PDF_REDACT_IMAGE_NONE, graphics=PDF_REDACT_LINE_ART_NONE)` — ảnh và hình
  vẽ vector giữ nguyên); chèn bản dịch bằng `insert_htmlbox` (cỡ chữ chủ đạo, màu, căn lề). Khối không
  đổi (lúc collect) không đụng tới. Giữ nguyên chữ xoay/dọc, công thức toán; dịch cả bookmark.

**Kết quả thử nghiệm (PyMuPDF 1.27.2, 2026-10-04):**

| Phát hiện | Hướng xử lý |
|---|---|
| Redaction **xóa luôn link** (annotation) trong vùng | Lưu `page.get_links()` trước, `insert_link` lại sau |
| `insert_htmlbox` trả `spare = -1` khi không vừa khung → **không chèn gì** (mất chữ); khối 1 dòng gần như luôn không vừa khi bản dịch dài hơn | Nới khung sang phải/xuống dưới tới khối kế bên → thu nhỏ (`scale_low`) tối thiểu ~70% → vẫn không vừa thì `scale_low=0` + cảnh báo; không bao giờ để mất chữ |
| Font sẵn có của MuPDF (Nimbus Sans, Charis SIL) **thiếu ơ/ư và chữ có dấu chồng** (ợ ỗ ặ...) → glyph lấy từ Noto Serif Regular, một từ lẫn 2 font, chữ đậm/sans lẫn nét serif | Gói `pymupdf-fonts` (OFL, wheel ~4 MB, cài qua `requirements.lock`): Noto Sans 4 kiểu phủ đủ tiếng Việt, nạp qua `@font-face` + `pymupdf.Archive`. Không có serif phủ tiếng Việt → mọi chữ Latin thành sans |
| Chữ Nhật/Trung tự fallback sang Droid Sans Fallback có sẵn trong MuPDF | Không cần font thêm |
| Dung lượng: `doc.subset_fonts()` giảm mạnh (trang thử có CJK ~120 KB) | Luôn subset trước khi lưu |

- **Kiểm tra bất biến:** số trang, ảnh, hình vẽ vector, link mỗi trang bằng file gốc.
- **Mật khẩu:** `--password` cho cả `prepare` và `apply`, không lưu vào manifest/log; file dịch mã hóa
  lại bằng cùng mật khẩu. PDF hạn chế sao chép → hỏi xác nhận quyền như convert.
- **Không dịch nội dung ảnh** (quyết định của người dùng: dịch ảnh không có ý nghĩa). Chữ Claude chép
  từ ảnh chỉ phục vụ làm giàu `.md` và tóm tắt.
  - PDF mà **mọi trang** chỉ đọc được bằng ảnh (scan / lỗi font) và file ảnh → báo người dùng **không
    dịch được file này**.
  - PDF hỗn hợp → chỉ dịch trang có lớp chữ, giữ nguyên trang ảnh, báo rõ các trang bỏ qua.
  - Ảnh nhúng trong Office/PDF → giữ nguyên (spec 4.3).
- **Output:** `<tên gốc>.<lang>.pdf`. Đề xuất bỏ `.md` toàn văn kèm theo: PDF dịch đã có lớp chữ, cần
  `.md` thì chạy `doc-to-markdown` trên file đã dịch (chưa chốt — chốt khi làm).
- Giới hạn chấp nhận: font khác bản gốc, bảng chật có thể tràn, định dạng xen giữa dòng có thể mất.

### 8.5. Định dạng file làm việc

Đã implement ở `lazydoc_core/translate/` (T1). Lệnh CLI: `translate-prepare <file> --to <lang>
[--out] [--brief] [--batch-chars 8000] [--fresh]`, `translate-status <work_dir>`,
`translate-apply <work_dir> [--allow-partial]` — đều in JSON có `exit_code`.

- **File đích:** giữ tên gốc + hậu tố ngôn ngữ, vd `Báo cáo.en.docx` (quyết định: dễ tìm, không đè,
  nằm cạnh file gốc khi sắp theo tên) → **bỏ bước dịch tên file** của tool cũ. Đã có file cùng tên (vd
  bản người dùng sửa tay) → `Báo cáo.en (1).docx`; tên được chốt lúc `prepare`, `apply` lại trên cùng
  thư mục làm việc ghi đè đúng file đó.
- **Batch mặc định 8000 ký tự** (tool cũ 3500 vì mỗi batch là một lần gọi API; ở đây batch lớn hơn = ít
  lượt đọc/ghi hơn).

Thư mục làm việc: `lazydoc-output/.lazydoc-work/<tên file>-<ngôn ngữ>-<8 ký tự hash>/` — cùng file,
cùng ngôn ngữ, nội dung không đổi → `prepare` dùng lại (tiếp tục dịch dở); `--fresh` làm lại từ đầu.

- `manifest.json` (script sở hữu, AI không sửa): đường dẫn + SHA-256 file gốc, ngôn ngữ đích, brief
  (domain/văn phong/ghi chú), file đích, danh sách unit `{id, src, translate}`, danh sách batch.
- `batch_XX.src.json` (**chỉ đọc** với AI):
  ```json
  { "batch": 3, "of": 12, "target_lang": "en",
    "brief": "Báo cáo tài chính Q3. Văn phong: báo cáo, trang trọng.",
    "glossary": { "doanh thu": "revenue" },
    "units": [ { "id": "u0042", "src": "Doanh thu ⟦1⟧tăng mạnh⟦/1⟧ trong quý ⟦x1⟧" } ] }
  ```
  `glossary` chỉ chứa thuật ngữ **xuất hiện trong batch đó** (so khớp trên text đã bỏ tag).
- `batch_XX.tgt.json` (AI tạo mới, chỉ id → bản dịch):
  ```json
  { "u0042": "Revenue ⟦1⟧grew strongly⟦/1⟧ this quarter ⟦x1⟧" }
  ```
  Hướng dẫn dịch batch (`LAZYDOC guide translate-batch`) quy định: giữ nguyên mọi tag, được đổi vị trí tag theo ngữ pháp đích,
  không dịch/không thêm tag.
- **Mask chuỗi không dịch** (`translate:false`, không vào batch, lookup trả nguyên gốc): số, ngày,
  phần trăm, URL, email, đường dẫn, mã định danh (`INV-2024-001`), chuỗi chỉ gồm ký hiệu.
- **Chia batch:** giữ thứ tự duyệt của writer, cắt theo giới hạn ký tự (cấu hình được). (Cắt ưu tiên
  tại ranh giới sheet/slide/section: **chưa làm** — writer chưa báo ranh giới cho `Collector`.)
- **`status`:** liệt kê batch đã xong / thiếu / lỗi (JSON hỏng, thiếu id, id lạ, bản dịch rỗng, tag
  không khớp, số tab/ngắt dòng khác gốc, glossary không được áp) → Claude chỉ làm lại batch lỗi. Kèm
  `pending_chars` và `est_tokens` (≈ 2 × token nguồn + 1.500/batch) của phần còn phải dịch: guide **hỏi
  xác nhận** khi > 3 batch (quy ước việc tốn usage), dùng số này để báo người dùng.
- **Checkpoint:** mỗi batch xong có ngay `.tgt.json` → dừng giữa chừng vẫn giữ phần đã dịch; chạy lại
  skill trên cùng file → phát hiện thư mục làm việc (khớp hash) và hỏi tiếp tục hay làm lại.
- `apply`: unit thiếu bản dịch giữ nguyên gốc và được liệt kê trong báo cáo cuối.
- **File lớn:** > 3 batch → chia nhóm ≤ 3 batch, mỗi nhóm một **subagent**, nhận nguyên văn
  `guides/translate-batch.md` trong prompt, chỉ ghi `.tgt.json`. Agent chính chạy `status` → `apply`.
  Subagent phải chạy **foreground** (`run_in_background: false`, gọi cùng một message để song song):
  chạy thử cho thấy subagent chạy nền làm agent chính kết thúc lượt → quyền `allowed-tools` của skill
  hết hiệu lực, subagent còn lại và cả agent chính bị chặn ghi/chạy lệnh. Subagent bị chặn quyền → agent
  chính tự dịch tuần tự.
- Lỗi khác ngoài dự kiến (file hỏng, file đích đang mở trong Office, thiếu LibreOffice) → JSON có
  `error` thân thiện, không traceback.

### 8.6. Glossary, domain, văn phong

- **Glossary tự động áp** (không hỏi) — mục 9.
- **Domain / văn phong / yêu cầu thêm:** Claude **hỏi confirm một lần ở đầu**. Nếu có báo cáo summary
  của file (mục 7) → **đề xuất sẵn** domain + brief suy ra từ báo cáo (thay spec 4.7).
- Ngôn ngữ nguồn: Claude tự nhận diện.
- Ngôn ngữ đích: Việt / Anh / Nhật là bộ **được kiểm thử**; ngôn ngữ khác chạy được nhưng không cam
  kết chất lượng.

### 8.7. An toàn dừng giữa chừng

- Checkpoint giữ phần đã dịch (mục 8.5).
- **Ghi atomic:** `apply` ghi file tạm **cùng thư mục** với đích rồi `os.replace` → dừng lúc ghi chỉ
  mất file tạm.
- Thư mục làm việc chỉ xóa khi `apply` thành công và người dùng đồng ý (mặc định giữ để sửa bản
  dịch rồi apply lại).

---

## 9. Bảng thuật ngữ (glossary)

Thay SQLite + dialog CRUD bằng **một file JSON** cả người dùng lẫn Claude đọc/sửa.

```json
{
  "version": 1,
  "terms": [
    { "vi": "máy chủ", "en": "server", "ja": "サーバー", "note": "CNTT" },
    { "vi": "hợp đồng", "en": "contract", "ja": "契約" }
  ]
}
```
Entry có thể thiếu ngôn ngữ; chỉ áp khi entry có đủ cả ngôn ngữ nguồn và đích.

Đã làm (T5, `lazydoc_core/glossary.py`, lệnh `LAZYDOC glossary list|add|remove|import|export`).

**Tra cứu:** không cần biết trước ngôn ngữ nguồn — `prepare` tìm mọi giá trị của entry xuất hiện
trong chuỗi nguồn của batch (không phân biệt hoa thường), lấy giá trị ngôn ngữ đích. So **nguyên từ**
("AI" không khớp trong "said", "an" không khớp trong "bản"); riêng chữ Nhật/Trung/Hàn/Thái (không có dấu
cách giữa từ) so chuỗi con. Từ cuối dạng Latin khớp cả dạng từ tiếng Anh thường gặp (contract →
contracts, company → companies, invoice → invoiced/invoicing, server's) — văn bản ít khi dùng đúng dạng
gốc ghi trong glossary; cảnh báo "chưa dùng thuật ngữ" ở `status` dùng cùng cách so khớp. `translate-prepare` tự nạp glossary đã gộp (`--no-glossary` để tắt).

**Vị trí:** global `~/.lazydoc/glossary.json` + project `./.lazydoc/glossary.json`. Merge: entry
project **ghi đè** entry global khi trùng giá trị ở bất kỳ ngôn ngữ nào. (Glossary là dữ liệu của
người dùng nên tách khỏi venv — gỡ skill / xóa venv không được làm mất glossary.)

| Thao tác cũ (dialog) | Cơ chế mới |
|---|---|
| Thêm/sửa/xóa | Người dùng sửa file, **hoặc** nói "thêm thuật ngữ X=Y" → `glossary add "vi=X" "en=Y" [--note] [--project]` (gộp vào entry có chung giá trị; khớp nhiều entry → báo lỗi) / `glossary remove "<từ>"`. Mặc định ghi glossary chung, `--project` ghi glossary dự án. |
| Tìm kiếm | `glossary list [--find] [--scope merged\|global\|project]`. |
| Import/Export CSV | `glossary import <file.csv>`: dạng 4 cột của tool cũ (có/không header) hoặc dạng bảng (header `vi,en,ja,note`). `glossary export <file.csv>`: dạng bảng, UTF-8 BOM để mở bằng Excel. |
| Chuyển từ tool cũ | `glossary import <lazydoc.db>` hoặc `glossary import --lazydoc-app` (vị trí mặc định của app cũ): đọc bảng `glossary` chỉ-đọc, gộp các cặp chung một thuật ngữ thành entry đa ngôn ngữ; cặp mâu thuẫn bản dịch đã có → bỏ qua + báo trong `conflicts`. Import lại không tạo trùng. |
| Hai chiều | Mỗi entry chứa mọi ngôn ngữ → dịch chiều nào cũng tra đúng cặp. |
| Mã hóa | Bỏ (glossary không phải dữ liệu nhạy cảm). |

---

## 10. Mapping code cũ → dự án mới

| Từ tool cũ | Xử lý |
|---|---|
| `src/processors/`, `xml_shapes.py` | **Không port nguyên khối.** `ExtractedContent` (dict phẳng, bảng tách riêng) mất thứ tự nội dung → thay bằng mô hình tài liệu có thứ tự `lazydoc_core/model.py` + renderer `markdown/`. Mỗi định dạng viết lại bộ đọc trả về `model.Document`, chỉ lấy lại phần dùng được (`xml_shapes`, logic ô gộp, chuyển `.doc/.ppt` bằng LibreOffice); mở rộng chart data, quan hệ shape, phân loại trang PDF + render trang cho OCR. |
| `src/writers/` | **Port + sửa lỗi** (mục 8.3): giữ interface, viết lại phần duyệt/ghép ở tầng XML. |
| `src/writers/pdf_writer.py` | **Thay** bằng `PdfLayoutWriter` (mục 8.4). |
| `src/core/content_filter.py` | **Port** nguyên. |
| `src/core/config.py` (`ConfigManager`) | **Bỏ**; processors đang gọi `ConfigManager().get("filtering.enabled")` → đổi thành tham số (mặc định bật). |
| `src/core/logging_config.py` (`safe_file_label`, `sanitize_error`) | **Port** phần helper. |
| `src/core/error_messages.py` (`format_file_error`) | **Port** phần lỗi file; bỏ phần lỗi API. |
| `AIEngine` collect/lookup | **Refactor** → `segments/`: giữ collect + dedup + chia batch + lookup; bỏ gọi provider/retry/parse `⟦N⟧`. |
| `TranslateWorker._sanitize_filename` | **Port** → `fileio.py`. |
| `summary_worker` (chunking) | **Bỏ phần gọi AI**; chia chunk → `parts` / `read_groups` của `convert`. |
| `qa_module` / `qa_worker` | **Bỏ** — hỏi đáp trực tiếp với Claude trên `.md`. |
| `glossary_manager` (SQLite) | **Refactor** → `glossary.py` + JSON; thêm import từ SQLite cũ. |
| `providers/`, `encryption`, cost/token, `provider_manager`, `database` | **Bỏ.** |
| `argos_engine` | **Bỏ.** |
| UI (PySide6), i18n, updater | **Bỏ.** |

---

## 11. Lộ trình

- **Phase 0** — Khung plugin (sau chuyển thành skill, mục 3) + launcher + `doctor`/`setup`. Port
  processors + helper. Dựng bộ file mẫu thật + test tái hiện các lỗi mục 8.3.
- **Phase 1** — Skill `doc-to-markdown`: Office + PDF text trước; **1b:** phân loại trang PDF + OCR
  bằng Claude; **1c:** chart data + quan hệ shape.
- **Phase 2** — Skill `summarize-docs` (split + map-reduce qua subagent).
- **Phase 3** — Skill `translate-docs` cho Office: writer đã sửa lỗi + tag inline + prepare/status/apply
  + mask + glossary + kiểm tra bất biến. **Đã làm** (T1 text, T2 Word, T3 PowerPoint, T4 Excel, T5 skill
  + glossary; chạy thử end-to-end cả nhánh tự dịch lẫn nhánh subagent). Chưa làm: cắt batch ưu tiên tại
  ranh giới sheet/slide/section (mục 8.5).
- **Phase 3b** — *TODO, hoãn theo quyết định người dùng* — Dịch PDF tại chỗ (`PdfLayoutWriter`, mục 8.4).
- **Phase 4** *(sau)* — Mở rộng agent khác. Claude Code skills theo chuẩn mở Agent Skills, nhưng
  `${CLAUDE_*}` và `allowed-tools` là phần mở rộng riêng của Claude Code → cần lớp tương thích;
  cân nhắc MCP server bọc cùng lõi.

---

## 12. Rủi ro & câu hỏi mở

1. **Tràn layout khi text đổi độ dài** (textbox, merged cell, khung PDF) — validate trên bộ file thật;
   cảnh báo chỗ tràn.
2. **Tốn usage/rate limit** — file dịch nhiều batch, PDF scan nhiều trang (OCR bằng vision tốn hơn
   đọc text). Giảm nhẹ: dedup + mask, cache OCR, subagent model rẻ, checkpoint để làm tiếp sau khi hết
   giới hạn, báo ước lượng trước khi chạy.
3. **AI làm hỏng tag inline** — `status` phát hiện để dịch lại batch; `apply` có fallback không mất
   phần tử. Cần đo tỉ lệ fallback trên file thật.
4. **Độ chính xác OCR** (chữ viết tay, bảng phức tạp, số liệu) — chép nguyên văn, đánh dấu `[?]`,
   đánh dấu trang OCR trong `.md`.
5. **Dịch tên sheet phá công thức** — mặc định không dịch khi có tham chiếu (mục 8.3).
6. **Deps trên máy người dùng** — Python bắt buộc; LibreOffice cho `.doc/.ppt`; venv nặng.
7. **Chart data không phải lúc nào cũng có** trong XML (chart dán dạng ảnh) → rơi về ảnh tham chiếu.
8. **Biến thiên kết quả** giữa các lần chạy — glossary + brief cố định giúp ổn định thuật ngữ.

---

## 13. Quyết định đã chốt

| # | Chủ đề | Quyết định | Lý do tóm tắt |
|---|---|---|---|
| 1 | Phân phối | ~~Claude Code plugin~~ → **một skill cá nhân `~/.claude/skills/lazydoc/`, chia sẻ bằng zip** (2026-12-10) | Người dùng ngại marketplace; thư mục tự chứa dễ chia sẻ, gần chuẩn Agent Skills (mục 3). |
| 2 | Deps | venv riêng trong `~/.lazydoc/venv`, tạo sau khi người dùng đồng ý; dùng `uv` nếu có, không bắt buộc | Không đụng Python của máy, version ghim, gỡ là sạch (mục 4). |
| 3 | PDF | Đọc/convert phủ đủ: text / scan / lỗi font / hỗn hợp; OCR bằng vision của Claude. **Dịch PDF: hoãn (TODO)** — chỉ dịch Office/text | Mục 6.3, 8.4. |
| 4 | Lỗi writer cũ | Sửa trong dự án mới khi port (tag inline, duyệt XML, kiểm tra bất biến); tool cũ không sửa | Mục 8.3. |
