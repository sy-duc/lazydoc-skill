"""Test chia file markdown lớn thành các phần theo khoảng dòng."""

from __future__ import annotations

from lazydoc_core.markdown.parts import plan_parts
from lazydoc_core.markdown.render import OutlineEntry


def _doc(sections: int, lines_per_section: int, line: str = "a" * 400) -> tuple[str, list[OutlineEntry]]:
    rows: list[str] = ["# Tài liệu"]
    outline = [OutlineEntry(1, "Tài liệu", 1)]
    for s in range(sections):
        rows += ["", f"## Phần {s + 1}"]
        outline.append(OutlineEntry(2, f"Phần {s + 1}", len(rows)))
        for _ in range(lines_per_section):
            rows += ["", line]
    return "\n".join(rows) + "\n", outline


def _check_cover(parts, total_lines: int) -> None:
    assert parts[0].start_line == 1
    assert parts[-1].end_line == total_lines
    for before, after in zip(parts, parts[1:]):
        assert after.start_line == before.end_line + 1


def test_small_document_single_part() -> None:
    text, outline = _doc(3, 5)
    parts = plan_parts(text, outline, max_tokens=10_000)
    assert len(parts) == 1
    _check_cover(parts, len(text.split("\n")) - 1)


def test_cuts_at_headings_and_merges_small_sections() -> None:
    text, outline = _doc(6, 10)  # mỗi phần ~1000 token
    parts = plan_parts(text, outline, max_tokens=2_500)
    _check_cover(parts, len(text.split("\n")) - 1)
    lines = text.split("\n")
    for part in parts[1:]:
        assert lines[part.start_line - 1].startswith("## ")  # bắt đầu đúng tại heading
    assert all(p.est_tokens <= 2_500 for p in parts)
    assert parts[1].heading and parts[1].heading.startswith("Phần")


def test_oversized_section_split_at_blank_lines() -> None:
    text, outline = _doc(1, 60)  # một phần ~6000 token
    parts = plan_parts(text, outline, max_tokens=1_500)
    _check_cover(parts, len(text.split("\n")) - 1)
    assert len(parts) >= 4
    lines = text.split("\n")
    for part in parts[:-1]:
        assert lines[part.end_line - 1] == ""  # cắt ngay sau dòng trống
        assert part.est_tokens <= 1_500


def test_huge_table_without_blank_lines_split_by_lines() -> None:
    rows = ["| a | b |", "| --- | --- |"] + [f"| {'x' * 300} | {i} |" for i in range(200)]
    text = "\n".join(rows) + "\n"
    parts = plan_parts(text, [], max_tokens=2_000)
    _check_cover(parts, len(rows))
    assert len(parts) > 5


def test_empty_text() -> None:
    assert plan_parts("", []) == []


# --- Kế hoạch đọc nhiều file (read_groups) ---
# Tái hiện lỗi đo ở bench/summarize s3 (2026-12-12): 12 file nhỏ, tổng ~42.000 token, không file nào có
# `parts` → guide không có luật, Claude Grep dòng có chữ số rồi đọc 1 dòng/file, bỏ sót 3/12 sự kiện và
# khẳng định sai "không có sự kiện".


def _file(name: str, tokens: int, parts: list[tuple[int, int, int]] | None = None) -> dict:
    entry: dict = {"output": name, "est_tokens": tokens}
    if parts:
        entry["parts"] = [{"start_line": s, "end_line": e, "est_tokens": t} for s, e, t in parts]
    return entry


def test_read_groups_pack_small_files_in_order() -> None:
    from lazydoc_core.markdown.parts import plan_read_groups

    groups = plan_read_groups([_file(f"f{i}.md", 4_000) for i in range(12)], max_tokens=10_000)
    assert [len(g["items"]) for g in groups] == [2, 2, 2, 2, 2, 2]
    assert [item["file"] for g in groups for item in g["items"]] == [f"f{i}.md" for i in range(12)]
    assert all(g["est_tokens"] <= 10_000 for g in groups)
    assert groups[0]["group"] == 1 and "start_line" not in groups[0]["items"][0]


def test_read_groups_use_parts_of_large_files() -> None:
    from lazydoc_core.markdown.parts import plan_read_groups

    big = _file("big.md", 50_000, [(1, 100, 24_000), (101, 220, 26_000)])
    groups = plan_read_groups([_file("a.md", 3_000), big, _file("b.md", 2_000)], max_tokens=25_000)
    items = [item for g in groups for item in g["items"]]
    assert items[1] == {"file": "big.md", "start_line": 1, "end_line": 100}
    assert items[2] == {"file": "big.md", "start_line": 101, "end_line": 220}
    # Phần vượt giới hạn vẫn được đọc — đứng riêng một nhóm
    assert any(g["est_tokens"] == 26_000 and len(g["items"]) == 1 for g in groups)
    assert {item["file"] for item in items} == {"a.md", "big.md", "b.md"}


# --- Giới hạn của tool Read: mặc định tối đa 2000 dòng mỗi lần đọc ---


def test_many_short_lines_split_by_line_limit() -> None:
    """Tái hiện: sheet hẹp 2000 hàng (~20k token, dưới ngưỡng token) dài hơn 2000 dòng → không có
    ``parts``, Read mặc định chỉ trả 2000 dòng đầu, phần đuôi bị bỏ sót."""
    from lazydoc_core.markdown.parts import needs_parts

    rows = ["| Mã | Số |", "| --- | --- |"] + [f"| M{i} | {i} |" for i in range(2500)]
    text = "\n".join(rows) + "\n"
    assert needs_parts(text, est_tokens=5_000)
    parts = plan_parts(text, [], max_tokens=100_000, max_lines=1_000)
    _check_cover(parts, len(rows))
    assert all(p.end_line - p.start_line + 1 <= 1_000 for p in parts)


def test_small_document_needs_no_parts() -> None:
    from lazydoc_core.markdown.parts import needs_parts

    assert not needs_parts("# a\n\nb\n", est_tokens=10)


def test_part_starting_inside_table_carries_header() -> None:
    rows = ["# Bảng", "", "| Mã | Số tiền |", "| --- | --- |"] + [f"| M{i} | {i} |" for i in range(300)]
    text = "\n".join(rows) + "\n"
    parts = plan_parts(text, [], max_tokens=100_000, max_lines=100)
    header = "| Mã | Số tiền |\n| --- | --- |"
    mid_table = [p for p in parts if p.start_line > 4]  # dòng 3-4 là tiêu đề cột của bảng
    assert len(mid_table) >= 2
    assert all(p.table_header == header for p in mid_table)
    assert all(p.table_header is None for p in parts if p.start_line <= 4)


def test_part_starting_at_table_header_has_no_extra_header() -> None:
    text = "a\n\n" + "\n".join(["| x | y |", "| --- | --- |", "| 1 | 2 |"]) + "\n"
    parts = plan_parts(text, [], max_tokens=100_000, max_lines=2)
    starts = {p.start_line: p.table_header for p in parts}
    assert starts[3] is None  # bắt đầu đúng tại dòng tiêu đề bảng
    assert all(header is None or header.startswith("| x |") for header in starts.values())


def test_read_group_items_carry_table_header() -> None:
    from lazydoc_core.markdown.parts import plan_read_groups

    big = _file("big.md", 30_000, [(1, 100, 15_000), (101, 220, 15_000)])
    big["parts"][1]["table_header"] = "| a |\n| --- |"
    items = [item for g in plan_read_groups([big], max_tokens=20_000) for item in g["items"]]
    assert "table_header" not in items[0]
    assert items[1]["table_header"] == "| a |\n| --- |"
