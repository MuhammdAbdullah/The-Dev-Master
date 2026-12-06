"""Units and dimension checks, conditionals, lookup tables and suppress-when rules of the CAD equations (hand-calculated results)."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

from axiom.engines import configurations as cfg  # variants
from axiom.engines import design_tables as dt  # tables
from axiom.engines import equations as eq  # equations
from axiom.engines import features as ftr  # features
from axiom.engines.sketch import Sketch  # sketches

needs_ocp = pytest.mark.skipif(__import__("importlib").util.find_spec("OCP") is None, reason="the CAD kernel is not installed")  # the checks below build solids


# ---- units and dimensions ----------------------------------------------------------------
@pytest.mark.parametrize("text,value,unit", [
    ("2 in + 1 cm", 60.8, "mm"),  # 50.8 + 10
    ("1 m / 4", 250.0, "mm"),  # 1000 / 4
    ("pi rad", 180.0, "deg"),  # half a turn
    ("90 deg + 0.5 rad", 90.0 + 0.5 * 180 / math.pi, "deg"),  # 118.6479
    ("3 mm * 4 mm", 12.0, "mm^2"),  # area
    ("sqrt(2 mm * 8 mm)", 4.0, "mm"),  # square root of 16 mm^2
    ("10 mm * sin(30 deg)", 5.0, "mm"),  # sin(30 deg) = 0.5
    ("2 kg + 500 g", 2500.0, "g"),  # mass in grams
    ("10 mm / 2 mm", 5.0, ""),  # a ratio has no unit
    ("40 + 2 cm", 60.0, "mm"),  # a bare number takes the length unit
])
def test_units_convert_and_carry_dimensions(text, value, unit):  # base units are mm, degrees and grams
    v, d = eq.evaluate_q(text)  # value and dimension
    assert v == pytest.approx(value) and eq.dim_unit(d) == unit  # hand-calculated


@pytest.mark.parametrize("text,words", [
    ("10 mm + 5 deg", ["add", "length", "angle"]),  # the headline case
    ("2 mm - 1 kg", ["subtract", "length", "mass"]),
    ("5 deg > 3 mm", ["compare"]),
    ("sin(10 mm)", ["needs an angle", "length"]),
    ("2 ** 3 mm", ["exponent"]),
    ("min(1 mm, 2 deg)", ["min", "length", "angle"]),
])
def test_mixing_units_gives_a_clear_error(text, words):  # no silent adding of unlike things
    with pytest.raises(eq.EquationError) as e:  # refused
        eq.evaluate_q(text)  # evaluate
    assert all(w in str(e.value) for w in words)  # message names both kinds


def test_variable_dimensions_follow_into_other_variables():  # width = 2 in is a length of 50.8 mm
    es = eq.EquationSet([eq.Variable("width", "2 in"), eq.Variable("turn", "90 deg"), eq.Variable("half", "width / 2"), eq.Variable("bad", "width + turn")])  # variables
    with pytest.raises(eq.EquationError, match="Variable 'bad'.*Cannot add length"):  # named variable and reason
        es.check()  # refuses
    es.variables.pop()  # remove it
    assert es.values() == pytest.approx({"width": 50.8, "turn": 90.0, "half": 25.4})  # numbers in mm and degrees
    assert [eq.dim_unit(es.dims()[n]) for n in ("width", "turn", "half")] == ["mm", "deg", "mm"]  # units shown in the dialog


def test_link_checks_the_unit_against_the_parameter():  # an angle cannot drive a depth; a length cannot drive a revolve angle
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, 40, 20)  # rectangle
    f = ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 10.0})  # feature
    es = eq.EquationSet([eq.Variable("a", "45 deg"), eq.Variable("w", "1 in")], [eq.Link("Extrude 1", "depth", "a")])  # wrong kind
    with pytest.raises(eq.EquationError, match="depth.*takes a length.*is an angle"):  # clear
        eq.apply([f], es)  # refuses
    es.links = [eq.Link("Extrude 1", "depth", "w")]  # a length in inches
    out = eq.apply([f], es)  # applied
    assert out[0].p["depth"] == pytest.approx(25.4)  # 1 in
    rev = ftr.Feature("revolve", "Revolve 1", {"sketch": s.to_dict(), "angle": 360.0})  # feature
    es.links = [eq.Link("Revolve 1", "angle", "2 cm")]  # a length into an angle
    with pytest.raises(eq.EquationError, match="takes an angle"):  # clear
        eq.apply([rev], es)  # refuses


# ---- conditionals and functions ------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("if(5 > 3, 10, 20)", 10.0), ("if(2 > 3, 10, 20)", 20.0), ("if(3 >= 3, 1, 0)", 1.0), ("if(3 != 3, 1, 0)", 0.0),
    ("if(1 > 2 or 2 > 1, 7, 8)", 7.0), ("if(1 > 2 and 2 > 1, 7, 8)", 8.0), ("if(not 0, 1, 2)", 1.0),
    ("if(2 > 1, 4, 1 / 0)", 4.0),  # the other branch is never evaluated
    ("min(3, 7, 1)", 1.0), ("max(2 mm, 5 mm)", 5.0), ("abs(-4.5)", 4.5), ("round(2.6)", 3.0), ("floor(-2.5)", -3.0), ("ceil(2.1)", 3.0),
    ("if(2 in > 50 mm, 1, 0)", 1.0),  # 50.8 > 50
])
def test_conditionals_and_rounding_functions(text, expected):  # hand-calculated
    assert eq.evaluate_expr(text) == pytest.approx(expected)  # value


def test_conditional_errors():  # wrong argument count
    with pytest.raises(eq.EquationError, match="if\\(\\) takes 3"):  # clear
        eq.evaluate_expr("if(1, 2)")  # refuses
    with pytest.raises(eq.EquationError, match="reserved"):  # keywords are not names
        eq.check_name("if")  # refuses


@needs_ocp
def test_if_drives_a_feature_by_a_variable():  # depth = if(width > 50, 5, 10)
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, 40, 20)  # rectangle
    f = ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 1.0})  # feature
    es = eq.EquationSet([eq.Variable("width", "40")], [eq.Link("Extrude 1", "depth", "if(width > 50, 5, 10)")])  # conditional
    assert ftr.volume(ftr.build(eq.apply([f], es))) == pytest.approx(40 * 20 * 10)  # 8000
    es.variables[0].expr = "60"  # wider
    assert ftr.volume(ftr.build(eq.apply([f], es))) == pytest.approx(40 * 20 * 5)  # 4000


# ---- lookup tables ------------------------------------------------------------------------
def test_inline_interpolation():  # interp(x, x0, y0, x1, y1, ...)
    assert eq.evaluate_expr("interp(5, 0, 0, 10, 100)") == pytest.approx(50.0)  # halfway
    assert eq.evaluate_expr("interp(2, 0, 0, 1, 10, 3, 40)") == pytest.approx(25.0)  # 10 + 30 * (2 - 1) / (3 - 1)
    assert eq.evaluate_expr("interp(3, 0, 0, 1, 10, 3, 40)") == pytest.approx(40.0)  # the last point
    with pytest.raises(eq.EquationError, match="outside the table range 0 to 10"):  # no extrapolation
        eq.evaluate_expr("interp(11, 0, 0, 10, 100)")  # refuses


def test_design_table_lookup_gives_interpolated_values_per_configuration():  # pitch = table(curve, load): 0 -> 10, 100 -> 20, 200 -> 50
    es = eq.EquationSet([eq.Variable("load", "50"), eq.Variable("pitch", "table(curve, load)")])  # variables
    es.tables.append(dt.parse_lookup_table("curve", "x,y\n0,10\n100,20\n200,50\n"))  # the table
    es.check()  # fine
    assert es.values()["pitch"] == pytest.approx(15.0)  # 10 + 10 * 0.5
    cs = cfg.ConfigSet()  # configurations
    dt.apply_table(cs, es, "configuration,load\nlight,25\nheavy,150\n")  # two rows
    vals = dt.table_values(cs, es)  # all values
    assert vals["light"]["pitch"] == pytest.approx(12.5)  # 10 + 10 * 0.25
    assert vals["heavy"]["pitch"] == pytest.approx(35.0)  # 20 + 30 * 0.5
    with pytest.raises(dt.TableError, match="Configuration 'big'.*outside the table range 0 to 200"):  # a row beyond the table
        dt.apply_table(cs, es, "configuration,load\nbig,250\n")  # refuses
    assert [c.name for c in cs.configs] == ["light", "heavy"]  # nothing changed


def test_lookup_table_errors_and_file_round_trip(tmp_path):  # bad shapes are refused; the file keeps the tables and rules
    with pytest.raises(dt.TableError, match="x values must increase"):  # unsorted
        dt.parse_lookup_table("t", "x,y\n0,1\n5,2\n3,4\n")  # refuses
    with pytest.raises(dt.TableError, match="at least two"):  # too short
        dt.parse_lookup_table("t", "x,y\n0,1\n")  # refuses
    es = eq.EquationSet([eq.Variable("a", "table(t, 1)")], [], [dt.parse_lookup_table("t", "x,y\n0,0\n2,4\n")], [eq.SuppressRule("Hole", "a > 1")])  # all parts
    eq.save(tmp_path / "e.json", es)  # write
    back = eq.load(tmp_path / "e.json")  # read
    assert back.tables[0].xs == [0.0, 2.0] and back.tables[0].ys == [0.0, 4.0] and back.suppress_when[0].expr == "a > 1"  # kept
    assert back.values()["a"] == pytest.approx(2.0)  # table(t, 1) = 2
    missing = eq.EquationSet([eq.Variable("a", "table(nope, 1)")])  # unknown table
    with pytest.raises(eq.EquationError, match="Table 'nope' is not defined"):  # clear
        missing.check()  # refuses


# ---- suppress when ------------------------------------------------------------------------


def block_with_hole() -> list[ftr.Feature]:  # 40 x 20 x 10 block with a 4 mm through hole
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, 40, 20)  # rectangle
    return [ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 10.0}),
            ftr.Feature("hole", "Hole 1", {"x": 20, "y": 10, "d": 4.0, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})]  # features


@needs_ocp
def test_suppress_when_a_variable_condition_is_true():  # the hole is suppressed while use_hole is 0
    base = block_with_hole()  # features
    es = eq.EquationSet([eq.Variable("use_hole", "1"), eq.Variable("width", "40")], [], [], [eq.SuppressRule("Hole 1", "use_hole == 0 or width > 50")])  # rule
    hole = math.pi * 2.0 ** 2 * 10.0  # r = 2, through 10 mm
    assert ftr.volume(ftr.build(eq.apply(base, es))) == pytest.approx(8000 - hole)  # hole present
    es.variables[0].expr = "0"  # switch off
    assert ftr.volume(ftr.build(eq.apply(base, es))) == pytest.approx(8000)  # hole suppressed
    es.variables[0].expr = "1"  # on again
    es.variables[1].expr = "60"  # too wide
    assert ftr.volume(ftr.build(eq.apply(base, es))) == pytest.approx(8000)  # suppressed by the width
    assert base[1].suppressed is False  # the stored feature is untouched
    c = cfg.Configuration("plain", variables={"use_hole": "0"})  # a configuration can set the variable
    out = eq.apply(cfg.apply(base, c), es, c.variables)  # configuration then variables
    assert out[1].suppressed is True  # suppressed in that variant


@needs_ocp
def test_suppress_rule_errors_are_clear():  # bad rule, deleted feature
    base = block_with_hole()  # features
    es = eq.EquationSet([eq.Variable("a", "1")], [], [], [eq.SuppressRule("Gone", "a > 0")])  # unknown feature
    with pytest.raises(eq.EquationError, match="'Gone: a > 0' refers to a feature that does not exist"):  # clear
        eq.apply(base, es)  # refuses
    es.suppress_when = [eq.SuppressRule("Hole 1", "5 deg > 1 mm")]  # unlike units
    with pytest.raises(eq.EquationError, match="Hole 1 suppress when.*Cannot compare"):  # clear
        eq.apply(base, es)  # refuses
