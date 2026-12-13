"""Test chuyển công thức OMML sang chữ tuyến tính."""

from __future__ import annotations

import pytest
from lxml import etree

from lazydoc_core.readers.omml import omml_to_text

M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'


def _math(inner: str) -> str:
    return omml_to_text(etree.fromstring(f"<m:oMath {M}>{inner}</m:oMath>"))


def _r(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def test_quadratic_formula_like_word() -> None:
    inner = (
        _r("x") + _r("=")
        + "<m:f><m:fPr><m:ctrlPr/></m:fPr><m:num>" + _r("-") + _r("b") + _r("±")
        + "<m:rad><m:radPr><m:degHide m:val=\"1\"/></m:radPr><m:deg/><m:e>"
        + "<m:sSup><m:e>" + _r("b") + "</m:e><m:sup>" + _r("2") + "</m:sup></m:sSup>"
        + _r("-4") + _r("ac") + "</m:e></m:rad></m:num><m:den>" + _r("2") + _r("a") + "</m:den></m:f>"
    )
    assert _math(inner) == "x=(-b±√(b^2-4ac))/(2a)"


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        ("<m:f><m:num>" + _r("1") + "</m:num><m:den>" + _r("2") + "</m:den></m:f>", "1/2"),
        ("<m:sSub><m:e>" + _r("x") + "</m:e><m:sub>" + _r("i+1") + "</m:sub></m:sSub>", "x_(i+1)"),
        (
            "<m:sSubSup><m:e>" + _r("a") + "</m:e><m:sub>" + _r("1") + "</m:sub>"
            "<m:sup>" + _r("2") + "</m:sup></m:sSubSup>",
            "a_1^2",
        ),
        ("<m:rad><m:deg>" + _r("3") + "</m:deg><m:e>" + _r("8") + "</m:e></m:rad>", "√[3](8)"),
        (
            "<m:nary><m:naryPr><m:chr m:val=\"∑\"/></m:naryPr><m:sub>" + _r("i=1") + "</m:sub>"
            "<m:sup>" + _r("n") + "</m:sup><m:e>" + _r("i") + "</m:e></m:nary>",
            "∑_(i=1)^n i",
        ),
        (
            "<m:d><m:dPr><m:begChr m:val=\"[\"/><m:endChr m:val=\"]\"/></m:dPr>"
            "<m:e>" + _r("a") + "</m:e><m:e>" + _r("b") + "</m:e></m:d>",
            "[a|b]",
        ),
        ("<m:func><m:fName>" + _r("sin") + "</m:fName><m:e>" + _r("x") + "</m:e></m:func>", "sin x"),
        (
            "<m:m><m:mr><m:e>" + _r("1") + "</m:e><m:e>" + _r("0") + "</m:e></m:mr>"
            "<m:mr><m:e>" + _r("0") + "</m:e><m:e>" + _r("1") + "</m:e></m:mr></m:m>",
            "[1, 0; 0, 1]",
        ),
    ],
)
def test_structures(inner: str, expected: str) -> None:
    assert _math(inner) == expected


def test_fraction_of_groups_wraps_non_single_group() -> None:
    num = "<m:d><m:e>" + _r("a") + "</m:e></m:d>" + _r("+") + "<m:d><m:e>" + _r("b") + "</m:e></m:d>"
    assert _math(f"<m:f><m:num>{num}</m:num><m:den>{_r('c')}</m:den></m:f>") == "((a)+(b))/c"
