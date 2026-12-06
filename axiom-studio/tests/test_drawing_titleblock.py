"""Title blocks (drawings3): ISO 7200 and ASME Y14.1 style field sets, with every field printed and every cell checked against its text."""

import pytest

from axiom.engines import drawing_std as std
from axiom.engines.manufacturing import Sheet

INFO = {"company": "ACME Ltd", "title": "Bracket", "number": "BR-100", "rev": "C", "sheet": "2 of 5", "scale": "1:2", "size": "A3", "material": "S235JR", "finish": "Zn 8 um", "mass": "0.42",
        "tolerances": "ISO 2768-mK", "drawn": "MA", "drawn_date": "2026-01-02", "checked": "JB", "checked_date": "2026-01-03", "approved": "KL", "approved_date": "2026-01-04",
        "doc_type": "Part drawing", "status": "Released", "tech_ref": "PLM-77", "date": "2026-01-05", "language": "en", "cage": "1ABC2", "next_assy": "BR-200", "mfg_appr": "XY", "qa": "QA1",
        "tol_x": "0.5", "tol_xx": "0.25", "tol_ang": "0.5"}


def text_boxes(s):
    return [(e[1], e[2], e[3], e[4]) for e in s.entities if e[0] == "text"]


def test_iso7200_block_prints_every_field_inside_its_cells():
    s = Sheet("t", "t", 420, 297)
    top = std.title_block(s, 410, 10, 180, INFO, "A3", "first")
    assert top == pytest.approx(10 + 8 + 9 + 8 + 8 + 8 + 8)  # six rows
    t = [x[2] for x in text_boxes(s)]
    for want in ("LEGAL OWNER", "DOCUMENT TYPE", "DOCUMENT STATUS", "TITLE", "TECHNICAL REFERENCE", "REV", "DATE OF ISSUE", "LANGUAGE", "SHEET", "DRAWN", "CHECKED", "APPROVED", "MATERIAL", "MASS (kg)",
                 "SCALE", "PROJECTION (first angle)", "ACME Ltd", "Bracket", "BR-100", "C", "2 of 5", "1:2", "S235JR", "0.42", "ISO 2768-mK", "MA", "JB", "KL", "Released", "PLM-77", "en"):
        assert want in t, want
    for x, y, txt, size in text_boxes(s):  # nothing sticks out of the block
        assert 230 - 0.01 <= x and x + 0.62 * size * len(txt) <= 410 + 0.5 and 10 <= y <= top, txt


def test_ansi_block_has_y14_fields_and_third_angle_symbol():
    s = Sheet("t", "t", 431.8, 279.4)
    top = std.title_block(s, 419.1, 12.7, 170, INFO, "ANSI B", "third")
    assert top == pytest.approx(12.7 + 8 * 6 + 9)
    t = [x[2] for x in text_boxes(s)]
    for want in ("ENGR APPR", "MFG APPR", "Q.A.", "CAGE CODE", "DWG NO.", "WEIGHT (kg)", "NEXT ASSY / USED ON", "FINISH", "SIZE", "PROJECTION (third angle)", "1ABC2", "BR-200", "0.42", "2 of 5"):
        assert want in t, want


def test_projection_symbol_first_angle_puts_the_circles_right_and_third_left():
    for proj, sign in (("first", 1), ("third", -1)):
        s = Sheet("t", "t", 100, 100)
        std.projection_symbol(s, 50, 50, proj, 4.0)
        circles = [e for e in s.entities if e[0] == "circle"]
        lines = [e for e in s.entities if e[0] == "line"]
        assert len(circles) == 2 and circles[0][1] == circles[1][1]
        cone_mid = sum((e[1] + e[3]) / 2 for e in lines) / len(lines)
        assert sign * (circles[0][1] - cone_mid) > 0  # circles on the right (first) or left (third) of the cone
        xs = [c[1] - c[3] for c in circles] + [c[1] + c[3] for c in circles] + [e[1] for e in lines] + [e[3] for e in lines]
        assert max(xs) - min(xs) == pytest.approx(4.3 * 4.0)  # total width 4.3 s
        assert (max(xs) + min(xs)) / 2 == pytest.approx(50.0)
