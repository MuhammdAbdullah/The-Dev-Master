"""Equations, global variables and design tables: safe evaluator, dependency and cycle errors, variables driving features and sketch dimensions, configurations from a table (hand-calculated results)."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

from axiom.engines import configurations as cfg  # variants
from axiom.engines import design_tables as dt  # tables
from axiom.engines import equations as eq  # equations
from axiom.engines import features as ftr  # features
from axiom.engines.sketch import Sketch  # sketches


# ---- the evaluator (no kernel needed) -------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("2+3*4", 14.0), ("(1+2)*3", 9.0), ("-2**2", -4.0), ("2**3**2", 512.0), ("2^3", 8.0), ("2**-1", 0.5),
    ("10/4", 2.5), ("10 % 4", 2.0), ("sqrt(16)+sin(pi/2)", 5.0), ("cos(0)", 1.0), ("pi*2", 2 * math.pi),
    ("10 mm + 2 cm", 30.0), ("1 in", 25.4), ("0.5 m", 500.0), ("max(1, 7, 3) - min(4, 2)", 5.0), ("radians(180)", math.pi),
    ("1e3", 1000.0), (".5", 0.5), ("hypot(3, 4)", 5.0),
])
def test_expressions_have_hand_calculated_values(text, expected):  # operators, precedence, functions, units
    assert eq.evaluate_expr(text) == pytest.approx(expected, rel=1e-12)  # exact to rounding


@pytest.mark.parametrize("text", [
    "__import__('os')", "().__class__", "1; 2", "open('x')", "a.b", "[1]", "lambda: 1", "2 3", "2 foo", "sqrt(", "sqrt(1,2)", "1/0", "sqrt(-1)",
    "(-8)**0.5", "10**1000", "", "   ", "mm", "unknown(1)", "1 +",
])
def test_unsafe_or_wrong_expressions_are_refused(text):  # nothing is executed; the error is an EquationError
    with pytest.raises(eq.EquationError):  # clear error
        eq.evaluate_expr(text, {})  # refused


def test_deep_nesting_and_length_are_limited():  # a parser bomb cannot hang or crash
    with pytest.raises(eq.EquationError, match="nested"):  # depth
        eq.evaluate_expr("(" * 100 + "1" + ")" * 100)  # too deep
    with pytest.raises(eq.EquationError, match="longer"):  # length
        eq.evaluate_expr("1+" * 300 + "1")  # too long


def test_variables_reference_each_other_in_any_order():  # hole_d = width / 10 is typed before width
    s = eq.EquationSet([eq.Variable("hole_d", "width/10"), eq.Variable("width", "40"), eq.Variable("area", "width * depth"), eq.Variable("depth", "2 cm")])  # typed out of order
    v = s.values()  # evaluate
    assert v == {"hole_d": 4.0, "width": 40.0, "area": 800.0, "depth": 20.0}  # 40/10, 40, 40*20, 2 cm = 20 mm
    assert s.order().index("width") < s.order().index("hole_d")  # dependency order
    assert s.dependents("width") == ["hole_d", "area"]  # who uses it


def test_cycles_and_undefined_names_are_reported_with_the_names():  # clear errors
    s = eq.EquationSet([eq.Variable("a", "b + 1"), eq.Variable("b", "c * 2"), eq.Variable("c", "a")])  # a -> b -> c -> a
    with pytest.raises(eq.EquationError, match=r"Circular reference: a -> b -> c -> a"):  # the loop
        s.values()  # evaluate
    with pytest.raises(eq.EquationError, match=r"Circular reference: x -> x"):  # self reference
        eq.EquationSet([eq.Variable("x", "x + 1")]).values()  # evaluate
    with pytest.raises(eq.EquationError, match=r"Variable 'w' = wdth \* 2: 'wdth' is not defined"):  # typo
        eq.EquationSet([eq.Variable("width", "1"), eq.Variable("w", "wdth * 2")]).values()  # evaluate
    with pytest.raises(eq.EquationError, match="defined twice"):  # duplicates
        eq.EquationSet([eq.Variable("a", "1"), eq.Variable("a", "2")]).check()  # check
    for bad in ("2x", "pi", "sqrt", "mm", "a b", ""):  # illegal names
        with pytest.raises(eq.EquationError):  # refused
            eq.check_name(bad)  # check


def test_save_and_load_round_trip(tmp_path):  # cad/equations.json
    s = eq.EquationSet([eq.Variable("width", "40", "plate"), eq.Variable("hole_d", "width/10")], [eq.Link("Extrude 1", "depth", "width/4")])  # set
    eq.save(tmp_path / "cad" / "equations.json", s)  # write
    t = eq.load(tmp_path / "cad" / "equations.json")  # read
    assert t.to_dict() == s.to_dict()  # same
    assert eq.load(tmp_path / "missing.json").variables == []  # missing file means none


# ---- variables driving features (needs the kernel) ---------------------------------------
ocp = pytest.importorskip("OCP")  # the kernel is optional


def block(w=40.0, d=20.0, depth=10.0) -> ftr.Feature:  # a rectangle extrude
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, w, d)  # rectangle
    return ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": depth})  # feature


def test_link_drives_extrude_depth_and_sketch_size():  # depth = width / 4, rectangle width = width
    eqs = eq.EquationSet([eq.Variable("width", "40")], [eq.Link("Extrude 1", "depth", "width/4"), eq.Link("Extrude 1", "sketch.e1.c", "width")])  # links
    base = [block(w=1.0, depth=1.0)]  # numbers in the feature are placeholders
    v = ftr.volume(ftr.build(eq.apply(base, eqs)))  # 40 x 20 x 10
    assert v == pytest.approx(40 * 20 * 10)  # 8000
    eqs.variables[0].expr = "60"  # change the global variable
    v = ftr.volume(ftr.build(eq.apply(base, eqs)))  # 60 x 20 x 15
    assert v == pytest.approx(60 * 20 * 15)  # 18000
    assert base[0].p["depth"] == 1.0 and base[0].p["sketch"]["entities"][0]["c"] == 1.0  # the stored feature is untouched


def test_link_drives_a_driving_dimension_and_resolves_the_sketch():  # circle diameter = hole_d = width / 10
    s = Sketch("S")  # sketch
    circle = s.add("circle", 0, 0, 5)  # circle radius 5
    s.add_dimension("diameter", circle, 10.0)  # driving diameter 10
    f = ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 5.0})  # feature
    eqs = eq.EquationSet([eq.Variable("width", "40"), eq.Variable("hole_d", "width/10")], [eq.Link("Extrude 1", "sketch.r0", "hole_d")])  # diameter 4
    v = ftr.volume(ftr.build(eq.apply([f], eqs)))  # cylinder
    assert v == pytest.approx(math.pi * 2.0 ** 2 * 5.0, rel=1e-4)  # r = 2, h = 5: 62.83


def test_link_errors_are_clear():  # bad targets and impossible values
    f = block()  # feature
    for link, text in ((eq.Link("Nope", "depth", "1"), "does not exist"), (eq.Link("Extrude 1", "color", "1"), "not a number parameter"),
                       (eq.Link("Extrude 1", "depth", "missing"), "Extrude 1.depth = missing"), (eq.Link("Extrude 1", "sketch.e9.c", "1"), "no entity 9")):  # cases
        with pytest.raises(eq.EquationError, match=text):  # named
            eq.apply([f], eq.EquationSet([eq.Variable("width", "1")], [link]))  # refused


def test_link_targets_lists_numbers_and_sketch_parameters():  # for the dialog
    targets = eq.link_targets(block())  # paths
    assert "depth" in targets and "sketch.e1.c" in targets and "sketch.e1.d" in targets  # numbers


# ---- design tables -----------------------------------------------------------------------
TABLE = "configuration,width,depth\nSmall,30,5\nLarge,60,width/4\n"  # two variants


def table_setup():  # equations with links, a base part and an empty configuration set
    eqs = eq.EquationSet([eq.Variable("width", "40"), eq.Variable("depth", "10")], [eq.Link("Extrude 1", "depth", "depth"), eq.Link("Extrude 1", "sketch.e1.c", "width")])  # links
    return eqs, [block(w=1.0, depth=1.0)], cfg.ConfigSet()  # parts


def test_table_creates_configurations_with_hand_calculated_volumes():  # 30x20x5, 60x20x(60/4)
    eqs, base, cs = table_setup()  # setup
    assert dt.apply_table(cs, eqs, TABLE) == ["Small", "Large"]  # created
    vol = {name: ftr.volume(ftr.build(eq.apply(base, eqs, cs.find(name).variables if cs.find(name) else None))) for name in cs.names()}  # volume per configuration
    assert vol["Default"] == pytest.approx(40 * 20 * 10)  # 8000
    assert vol["Small"] == pytest.approx(30 * 20 * 5)  # 3000
    assert vol["Large"] == pytest.approx(60 * 20 * 15)  # 18000
    shown = dt.table_values(cs, eqs)  # values for the grid
    assert shown["Large"] == {"width": 60.0, "depth": 15.0}  # the table expression refers to width in the same row


def test_table_cell_expression_uses_the_rows_own_width():  # depth cell 'width/4' in the Large row uses 60
    eqs, _base, cs = table_setup()  # setup
    dt.apply_table(cs, eqs, TABLE)  # import
    assert dt.table_values(cs, eqs)["Large"]["depth"] == pytest.approx(15.0)  # 60 / 4


def test_bad_table_changes_nothing_and_names_the_row():  # validation first
    eqs, _base, cs = table_setup()  # setup
    cs.configs.append(cfg.Configuration("Keep", variables={"width": "11"}))  # an earlier variant
    for text, match in (("configuration,wdth\nA,1\n", "Column 'wdth'"), ("configuration,width\nA,1\nA,2\n", "appears twice"), ("configuration,width\nDefault,1\n", "base part"),
                        ("configuration,width\nA,2 x\n", "Configuration 'A'"), ("configuration,width,depth\nA,depth,width\n", "Circular reference"), ("configuration,width\n", "no rows"), ("", "empty"),
                        ("configuration,width\nA,1,2,3\n", "cells but")):  # cases
        with pytest.raises(dt.TableError, match=match):  # refused
            dt.apply_table(cs, eqs, text)  # import
    assert [c.name for c in cs.configs] == ["Keep"] and cs.configs[0].variables == {"width": "11"}  # nothing changed


def test_table_round_trip_through_csv_and_saved_configurations(tmp_path):  # export, import elsewhere, save and load
    eqs, _base, cs = table_setup()  # setup
    dt.apply_table(cs, eqs, TABLE)  # import
    text = dt.to_csv(cs, eqs)  # export
    assert text.splitlines() == ["configuration,width,depth", "Small,30,5", "Large,60,width/4"]  # same grid
    cfg.save(tmp_path / "configurations.json", cs)  # save
    back = cfg.load(tmp_path / "configurations.json")  # load
    assert back.find("Large").variables == {"width": "60", "depth": "width/4"}  # kept as typed
    assert dt.apply_table(cfg.ConfigSet(), eqs, text.replace(",", ";")) == ["Small", "Large"]  # semicolon separated files work too
