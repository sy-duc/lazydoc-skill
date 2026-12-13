"""Test ước lượng token."""

from lazydoc_core.markdown.stats import estimate_tokens


def test_empty() -> None:
    assert estimate_tokens("") == 0


def test_ascii_about_four_chars_per_token() -> None:
    assert estimate_tokens("a" * 400) == 100


def test_cjk_one_token_per_char() -> None:
    assert estimate_tokens("売上高") == 3


def test_vietnamese_costs_more_than_ascii_of_same_length() -> None:
    vietnamese = "Doanh thu tăng mạnh trong quý"
    ascii_text = "Revenue grew strongly this qtr"
    assert estimate_tokens(vietnamese) > estimate_tokens(ascii_text)
