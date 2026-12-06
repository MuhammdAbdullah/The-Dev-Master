"""ISO 286-1 range check (drawings3): grades IT01 to IT16, sizes to 3150 mm, letters c to s. Ten combinations are compared with values known from the standard's tables; the rest are consistency checks against the standard-tolerance-unit formula."""

import math

import pytest

from axiom.engines import drawing_iso286 as iso
from axiom.engines import drawing_std as std


# (size mm, code, upper um, lower um): values printed in ISO 286-2 / every machinery handbook
KNOWN = [
    (25, "K7", 6, -15), (25, "N7", -7, -28), (25, "P7", -14, -35), (25, "R7", -20, -41), (25, "S7", -27, -48),
    (25, "C11", 240, 110), (50, "c11", -130, -290), (100, "H7", 35, 0), (25, "H12", 210, 0), (50, "s6", 59, 43),
    (1000, "H7", 90, 0), (600, "H8", 110, 0), (25, "H14", 520, 0), (5, "K7", 3, -9), (3, "K7", 0, -10), (25, "M7", 0, -21)]


@pytest.mark.parametrize("size, code, up, lo", KNOWN)
def test_known_values(size, code, up, lo):
    u, l = std.deviations(size, code)
    assert (u * 1000, l * 1000) == pytest.approx((up, lo), abs=1e-6)


def test_tables_are_complete_and_monotonic():
    for g, row in iso.IT.items():
        assert len(row) == (13 if g <= 5 else 21), g
        assert list(row) == sorted(row), g  # wider for larger sizes
    for g in range(1, 16):  # a coarser grade is never finer
        assert all(a < b for a, b in zip(iso.IT[g][:13], iso.IT[g + 1][:13])), g
    for letter, row in iso.SHAFT_FD_FINE.items():
        assert len(row) == len(iso.FINE_BOUNDS) == 25, letter


def test_it_widths_follow_the_standard_tolerance_unit():
    # i = 0.45 D^(1/3) + 0.001 D (um) up to 500 mm; IT6 = 10 i, IT7 = 16 i, IT8 = 25 i, ... within the standard's rounding (about 12 %)
    lo = 0
    for k, hi in enumerate(iso.BOUNDS[:13]):
        if k == 0:  # the first step (up to 3 mm) has its own rounding
            lo = hi
            continue
        D = math.sqrt(lo * hi)
        i = 0.45 * D ** (1 / 3) + 0.001 * D
        for g, mult in ((6, 10), (7, 16), (8, 25), (9, 40), (10, 64), (11, 100), (12, 160), (13, 250), (14, 400), (15, 640), (16, 1000)):
            assert iso.IT[g][k] == pytest.approx(mult * i, rel=0.12), (g, hi)
        lo = hi
    lo = 500  # above 500 mm: i = 0.004 D + 2.1
    for k, hi in enumerate(iso.BOUNDS[13:], start=13):
        D = math.sqrt(lo * hi)
        i = 0.004 * D + 2.1
        for g, mult in ((6, 10), (7, 16), (8, 25), (9, 40), (10, 64), (11, 100), (12, 160), (13, 250), (14, 400), (15, 640), (16, 1000)):
            assert iso.IT[g][k] == pytest.approx(mult * i, rel=0.04), (g, hi)
        lo = hi


def test_holes_and_shafts_mirror_each_other():
    for size in (4, 12, 25, 70, 150, 300):
        for letter in "cdefg":  # EI of the hole is minus es of the shaft of the same grade
            hu, hl = std.deviations(size, letter.upper() + "8")
            su, sl = std.deviations(size, letter + "8")
            assert (hl, hu) == pytest.approx((-su, -sl))
        for g in (5, 6, 7):  # js symmetric, h zero
            u, l = std.deviations(size, f"js{g}")
            assert u == pytest.approx(-l)
            assert std.deviations(size, f"h{g}")[0] == 0.0 and std.deviations(size, f"H{g}")[1] == 0.0


def test_fits_across_the_range():
    f = std.fit_limits(25, "H7/s6")
    assert f["kind"] == "interference" and f["max_clearance"] * 1000 == pytest.approx(21 - 35) and f["min_clearance"] * 1000 == pytest.approx(0 - 48)
    f = std.fit_limits(25, "C11/h11")
    assert f["kind"] == "clearance" and f["min_clearance"] * 1000 == pytest.approx(110)
    f = std.fit_limits(1000, "H7/h6")  # above 500 mm
    assert f["kind"] == "clearance" and f["min_clearance"] == 0 and f["max_clearance"] * 1000 == pytest.approx(90 + 56)
    assert std.deviations(25, "H01")[0] * 1000 == pytest.approx(0.6)  # IT01 = 0.6 um at 18 to 30 mm
    assert std.deviations(3150, "JS16")[0] * 1000 == pytest.approx(13500 / 2)


def test_unsupported_things_are_refused():
    for size, code in ((1000, "g6"), (1000, "K7"), (25, "t6"), (25, "A11"), (3151, "H7"), (0, "H7"), (25, "N10")):
        with pytest.raises(ValueError):
            std.deviations(size, code)
