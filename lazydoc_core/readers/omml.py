"""Chuyển công thức Office Math (OMML) sang dạng chữ tuyến tính dễ đọc.

Ví dụ công thức nghiệm bậc hai → ``x=(-b±√(b^2-4ac))/(2a)``. Không nhằm tái tạo đầy đủ ký pháp
toán, chỉ giữ **cấu trúc** (phân số, căn, mũ, chỉ số, tổng/tích phân, ngoặc, ma trận) để người và AI
đọc đúng nghĩa thay vì một chuỗi ký tự dính liền.
"""

from __future__ import annotations

from lxml import etree

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_DEFAULT_NARY = "∫"


def _m(tag: str) -> str:
    return f"{{{M_NS}}}{tag}"


def _val(parent: etree._Element | None, path: str, default: str) -> str:
    """Thuộc tính ``m:val`` của phần tử con theo đường dẫn tương đối (vd ``m:dPr/m:begChr``)."""
    if parent is None:
        return default
    element = parent.find("/".join(_m(p) for p in path.split("/")))
    if element is None:
        return default
    return element.get(_m("val"), default)


def _is_single_group(text: str) -> bool:
    """``(a+b)`` là một nhóm; ``(a)+(b)`` thì không dù cũng mở và đóng bằng ngoặc."""
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(text):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and i < len(text) - 1:
            return False
    return True


def _wrap(text: str) -> str:
    """Bọc ngoặc khi biểu thức có nhiều hơn một "nguyên tố" (vd ``2a``, ``n+1``)."""
    if len(text) <= 1 or text.isdigit() or _is_single_group(text):
        return text
    return f"({text})"


def _child(element: etree._Element, tag: str) -> str:
    found = element.find(_m(tag))
    return omml_to_text(found) if found is not None else ""


def _script(base: str, sub: str = "", sup: str = "") -> str:
    result = base
    if sub:
        result += f"_{_wrap(sub)}"
    if sup:
        result += f"^{_wrap(sup)}"
    return result


def omml_to_text(element: etree._Element) -> str:
    """Đệ quy chuyển một phần tử OMML thành chuỗi tuyến tính.

    Args:
        element: Phần tử ``m:oMath``, ``m:oMathPara`` hoặc phần tử con bất kỳ.

    Returns:
        Chuỗi biểu diễn công thức.
    """
    name = etree.QName(element).localname
    if name == "t":
        return element.text or ""
    if name == "r":
        return "".join(t.text or "" for t in element.iter(_m("t")))
    if name == "f":
        num, den = _child(element, "num"), _child(element, "den")
        return f"{_wrap(num)}/{_wrap(den)}"
    if name == "rad":
        body = _child(element, "e")
        degree = _child(element, "deg")
        return f"√[{degree}]({body})" if degree else f"√{_wrap(body) if len(body) > 1 else body}"
    if name == "sSup":
        return _script(_child(element, "e"), sup=_child(element, "sup"))
    if name == "sSub":
        return _script(_child(element, "e"), sub=_child(element, "sub"))
    if name == "sSubSup":
        return _script(_child(element, "e"), sub=_child(element, "sub"), sup=_child(element, "sup"))
    if name == "sPre":
        return _script("", sub=_child(element, "sub"), sup=_child(element, "sup")) + _child(element, "e")
    if name == "nary":
        symbol = _val(element, "naryPr/chr", _DEFAULT_NARY)
        return _script(symbol, sub=_child(element, "sub"), sup=_child(element, "sup")) + " " + _child(element, "e")
    if name == "d":
        begin = _val(element, "dPr/begChr", "(")
        end = _val(element, "dPr/endChr", ")")
        separator = _val(element, "dPr/sepChr", "|")
        parts = [omml_to_text(e) for e in element.findall(_m("e"))]
        return f"{begin}{separator.join(parts)}{end}"
    if name == "func":
        return f"{_child(element, 'fName')} {_child(element, 'e')}".strip()
    if name in ("limLow", "limUpp"):
        limit = _child(element, "lim")
        base = _child(element, "e")
        return _script(base, sub=limit) if name == "limLow" else _script(base, sup=limit)
    if name == "acc":
        return _child(element, "e") + _val(element, "accPr/chr", "̂")
    if name == "bar":
        return _child(element, "e") + "̅"
    if name == "m":
        rows = []
        for row in element.findall(_m("mr")):
            rows.append(", ".join(omml_to_text(e) for e in row.findall(_m("e"))))
        return "[" + "; ".join(rows) + "]"
    if name == "eqArr":
        return "; ".join(omml_to_text(e) for e in element.findall(_m("e")))
    if name.endswith("Pr") or name == "ctrlPr":
        return ""  # thuộc tính trình bày, không mang nội dung
    if name == "oMathPara":
        return "\n".join(omml_to_text(m) for m in element.findall(_m("oMath")))
    # oMath, e, num, den, sub, sup, box, borderBox, groupChr, phant... → nối nội dung con
    return "".join(omml_to_text(child) for child in element)
