"""ISO 286-1 limits and fits: tolerance grades IT01 to IT16 and the fundamental deviations of the common letters, as tables transcribed from the standard (not recomputed), plus the general rules that turn them into hole and shaft deviations. Pure Python."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # fit codes

LIMITS_ISO286 = ("ISO 286-1 values for sizes over 0 up to 3150 mm. Grades: IT01 to IT16 up to 500 mm (IT5 to IT16 are the usual ones), IT6 to IT16 from 500 to 3150 mm (IT5 and finer are not tabulated there). "  # part 1
                 "Shaft letters c d e f g h js k m n p r s and hole letters C D E F G H JS K M N P R S up to 500 mm; above 500 mm only h, H, js, JS (zero or symmetric deviation). "  # part 2
                 "Hole K, M, N use the Delta rule up to IT8 and P, R, S up to IT7; N and M above IT8 are refused. Letters a, b, j, t to zc are refused, not guessed. Tables were transcribed from memory of the standard and spot-checked, not read from a copy: check a critical fit against ISO 286-2.")  # part 3

# ---- tolerance grades (micrometres) -----------------------------------------------------------------
BOUNDS = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150)  # size ranges: over the previous bound (0 for the first), up to and including this one (mm)
N_SMALL = 13  # ranges up to 500 mm
GRADE_NAMES = {-1: "IT01", 0: "IT0"}  # grade numbers below 1
IT = {  # grade -> widths in micrometres per range (13 ranges to 500 mm, then 8 ranges to 3150 mm where tabulated here)
    -1: (0.3, 0.4, 0.4, 0.5, 0.6, 0.6, 0.8, 1, 1.2, 2, 2.5, 3, 4),
    0: (0.5, 0.6, 0.6, 0.8, 1, 1, 1.2, 1.5, 2, 3, 4, 5, 6),
    1: (0.8, 1, 1, 1.2, 1.5, 1.5, 2, 2.5, 3.5, 4.5, 6, 7, 8),
    2: (1.2, 1.5, 1.5, 2, 2.5, 2.5, 3, 4, 5, 7, 8, 9, 10),
    3: (2, 2.5, 2.5, 3, 4, 4, 5, 6, 8, 10, 12, 13, 15),
    4: (3, 4, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20),
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40, 44, 50, 56, 66, 78, 92, 110, 135),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63, 70, 80, 90, 105, 125, 150, 175, 210),
    8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97, 110, 125, 140, 165, 195, 230, 280, 330),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155, 175, 200, 230, 260, 310, 370, 440, 540),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250, 280, 320, 360, 420, 500, 600, 700, 860),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400, 440, 500, 560, 660, 780, 920, 1100, 1350),
    12: (100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630, 700, 800, 900, 1050, 1250, 1500, 1750, 2100),
    13: (140, 180, 220, 270, 330, 390, 460, 540, 630, 720, 810, 890, 970, 1100, 1250, 1400, 1650, 1950, 2300, 2800, 3300),
    14: (250, 300, 360, 430, 520, 620, 740, 870, 1000, 1150, 1300, 1400, 1550, 1750, 2000, 2300, 2600, 3100, 3700, 4400, 5400),
    15: (400, 480, 580, 700, 840, 1000, 1200, 1400, 1600, 1850, 2100, 2300, 2500, 2800, 3200, 3600, 4200, 5000, 6000, 7000, 8600),
    16: (600, 750, 900, 1100, 1300, 1600, 1900, 2200, 2500, 2900, 3200, 3600, 4000, 4400, 5000, 5600, 6600, 7800, 9200, 11000, 13500)}  # ISO 286-1 table 1

# ---- fundamental deviations (micrometres) --------------------------------------------------------------
# letters whose value changes inside a main range use the finer steps of the standard's table
FINE_BOUNDS = (3, 6, 10, 14, 18, 24, 30, 40, 50, 65, 80, 100, 120, 140, 160, 180, 200, 225, 250, 280, 315, 355, 400, 450, 500)  # 25 steps to 500 mm
SHAFT_FD = {  # letter -> value per MAIN range (es for c to h, ei for k to p)
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145, -170, -190, -210, -230), "e": (-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125, -135),
    "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68), "g": (-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20),
    "h": (0,) * 13, "k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5), "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40), "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68)}  # ISO 286-1 table 2
SHAFT_FD_FINE = {  # letter -> value per FINE step
    "c": (-60, -70, -80, -95, -95, -110, -110, -120, -130, -140, -150, -170, -180, -200, -210, -230, -240, -260, -280, -300, -330, -360, -400, -440, -480),
    "r": (10, 15, 19, 23, 23, 28, 28, 34, 34, 41, 43, 51, 54, 63, 65, 68, 77, 80, 84, 94, 98, 108, 114, 126, 132),
    "s": (14, 19, 23, 28, 28, 35, 35, 43, 43, 53, 59, 71, 79, 92, 100, 108, 122, 130, 140, 158, 170, 190, 208, 232, 252)}  # ISO 286-1 table 2 (ei for r and s)
HOLE_LETTERS = ("C", "D", "E", "F", "G", "H", "JS", "K", "M", "N", "P", "R", "S")  # supported hole letters
SHAFT_LETTERS = ("c", "d", "e", "f", "g", "h", "js", "k", "m", "n", "p", "r", "s")  # supported shaft letters
BIG_LETTERS = ("H", "JS", "h", "js")  # the only letters above 500 mm


def grade_name(g: int) -> str:  # "IT7", "IT01"
    return GRADE_NAMES.get(g, f"IT{g}")


def _check_size(size: float) -> None:
    if not 0 < size <= 3150:  # outside the table
        raise ValueError(f"ISO 286 fits are tabulated for sizes over 0 up to 3150 mm; {size:g} mm is outside")


def _range_index(size: float) -> int:  # which main size range holds this nominal size
    _check_size(size)
    return next(i for i, b in enumerate(BOUNDS) if size <= b)  # first bound that holds it


def _fine_index(size: float) -> int:  # which fine step (to 500 mm)
    if size > 500:
        raise ValueError(f"This letter is not tabulated above 500 mm ({size:g} mm)")
    return next(i for i, b in enumerate(FINE_BOUNDS) if size <= b)


def parse_fit_code(code: str) -> tuple[str, int]:  # "H7" -> ("H", 7), "js6" -> ("js", 6), "h01" -> ("h", -1)
    m = re.fullmatch(r"([A-Za-z]{1,2})(\d{1,2})", code.strip())  # letters then grade
    if not m:  # bad
        raise ValueError(f"'{code}' is not a fit code such as H7 or g6")
    return m.group(1), (-1 if m.group(2) == "01" else int(m.group(2)))


def tolerance_width(size: float, grade: int) -> float:  # IT width in micrometres
    i = _range_index(size)
    if grade not in IT:
        raise ValueError(f"Grade {grade_name(grade)} is not in the table (IT01, IT0 and IT1 to IT16 are)")
    row = IT[grade]
    if i >= len(row):
        raise ValueError(f"{grade_name(grade)} is not tabulated here above 500 mm (IT6 to IT16 are)")
    return float(row[i])


def shaft_fd(letter: str, size: float, grade: int = 7) -> float:  # fundamental deviation of a shaft letter in micrometres (es for c to h, ei for k to s)
    if letter not in SHAFT_LETTERS or letter == "js":
        raise ValueError(f"Shaft letter {letter} is not supported (use {', '.join(SHAFT_LETTERS)})")
    if size > 500 and letter != "h":
        raise ValueError(f"Shaft letter {letter} is tabulated up to 500 mm only (above that h and js are available)")
    if letter in SHAFT_FD_FINE:
        return float(SHAFT_FD_FINE[letter][_fine_index(size)])
    i = _range_index(size)
    if letter == "k" and not 4 <= grade <= 7:  # the k deviation applies to IT4 to IT7 only, zero elsewhere
        return 0.0
    return float(SHAFT_FD[letter][i])


def _delta(size: float, grade: int) -> float:  # Delta = IT(n) - IT(n-1), micrometres (zero up to 3 mm, as in the standard's table)
    if size <= 3:
        return 0.0
    return tolerance_width(size, grade) - tolerance_width(size, grade - 1)


def deviations(size: float, code: str) -> tuple[float, float]:  # (upper, lower) deviation in mm for a hole (capital letter) or shaft (lower case)
    letter, grade = parse_fit_code(code)  # parse
    width = tolerance_width(size, grade)  # tolerance width, um (also validates size and grade)
    if size > 500 and letter not in BIG_LETTERS:
        raise ValueError(f"Letter {letter} is not tabulated above 500 mm; only h, H, js and JS are")
    if letter.isupper():  # hole
        if letter not in HOLE_LETTERS:
            raise ValueError(f"Hole letter {letter} is not supported (use {', '.join(HOLE_LETTERS)})")
        if letter == "H":
            lo, up = 0.0, width
        elif letter == "JS":
            lo, up = -width / 2, width / 2
        elif letter in "CDEFG":  # EI is the mirrored shaft value
            lo = -shaft_fd(letter.lower(), size); up = lo + width
        else:  # K M N P R S: ES from the shaft's ei, with Delta for fine grades
            ei = shaft_fd(letter.lower(), size, 7 if letter == "K" else grade)
            if letter in "KMN":
                if grade <= 8:
                    up = -ei + _delta(size, grade) if grade >= 3 else -ei
                elif letter == "K":
                    up = 0.0
                else:
                    raise ValueError(f"{letter}{grade}: grades above IT8 are not tabulated here for {letter}")
            else:  # P R S
                up = -ei + (_delta(size, grade) if 3 <= grade <= 7 else 0.0)
            lo = up - width
    else:  # shaft
        if letter not in SHAFT_LETTERS:
            raise ValueError(f"Shaft letter {letter} is not supported (use {', '.join(SHAFT_LETTERS)})")
        if letter == "js":
            lo, up = -width / 2, width / 2
        elif letter in "cdefgh":  # es is the fundamental deviation
            up = shaft_fd(letter, size) if letter != "h" else 0.0; lo = up - width
        else:  # k m n p r s: ei is the fundamental deviation
            lo = shaft_fd(letter, size, grade); up = lo + width
    return round(up / 1000.0, 9), round(lo / 1000.0, 9)  # mm


def fit_limits(size: float, fit: str) -> dict:  # "H7/g6" -> hole and shaft deviations, limits and the clearance range
    hole_code, shaft_code = [t.strip() for t in fit.split("/")]  # the two codes
    hu, hl = deviations(size, hole_code)  # hole
    su, sl = deviations(size, shaft_code)  # shaft
    clr_min, clr_max = hl - su, hu - sl  # smallest and largest clearance (negative is interference)
    kind = "clearance" if clr_min >= 0 else ("interference" if clr_max <= 0 else "transition")  # fit family
    return {"hole": (hu, hl), "shaft": (su, sl), "min_clearance": clr_min, "max_clearance": clr_max, "kind": kind,
            "hole_limits": (size + hl, size + hu), "shaft_limits": (size + sl, size + su)}  # numbers in mm
