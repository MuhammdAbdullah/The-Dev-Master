"""Rebuild keeps going past a failing feature when later features do not use it, and lists every independent failure (hand-calculated volumes)."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from axiom.engines import features as ftr  # features
from axiom.engines.sketch import Sketch  # sketches


def base() -> ftr.Feature:  # 40 x 20 x 10 block
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, 40, 20)  # rectangle
    return ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 10.0})  # feature


def hole(name, x, d) -> ftr.Feature:  # plain through hole at (x, 10)
    return ftr.Feature("hole", name, {"x": x, "y": 10, "d": d, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # feature


def test_independent_failures_are_all_listed_and_the_rest_builds():  # two broken holes, one good hole between them
    feats = [base(), hole("Hole A", 10, -1.0), hole("Hole B", 30, 4.0), hole("Hole C", 20, 0.0)]  # features
    rep = ftr.build_report(feats)  # rebuild
    assert [(i, n) for i, n, _r in rep.errors] == [(1, "Hole A"), (3, "Hole C")]  # both failures, not only the first
    assert all("greater than zero" in r for _i, _n, r in rep.errors)  # reasons
    assert rep.not_built == []  # nothing depends on them
    assert ftr.volume(rep.shape) == pytest.approx(40 * 20 * 10 - math.pi * 2.0 ** 2 * 10.0, rel=1e-9)  # block minus the one good hole (r = 2, 10 mm long)


def test_features_that_use_a_failed_feature_are_not_built_even_through_a_chain():  # pattern of the failed hole, a mirror of that pattern, a fillet picked on the hole
    pat = ftr.Feature("linear_pattern", "Pattern A", {"source": "Hole A", "count": 3, "dx": 5.0, "dy": 0.0, "dz": 0.0})  # uses Hole A
    mir = ftr.Feature("mirror", "Mirror A", {"source": "Pattern A", "plane": "x", "at": 20.0})  # uses the pattern
    fil = ftr.Feature("fillet", "Fillet X", {"edges": "picked", "picked": [{"name": "Hole A.t0", "type": "edge", "c": [0, 0, 0]}], "size": 1.0})  # picked on Hole A's geometry
    other = hole("Hole B", 30, 4.0)  # independent
    rep = ftr.build_report([base(), hole("Hole A", 10, -1.0), pat, mir, fil, other])  # rebuild
    assert [n for _i, n, _r in rep.errors] == ["Hole A"]  # only the real failure
    assert rep.not_built == ["Pattern A", "Mirror A", "Fillet X"]  # dependents, in order
    assert {n: b for _i, n, b in rep.skipped} == {"Pattern A": "Hole A", "Mirror A": "Pattern A", "Fillet X": "Hole A"}  # why
    assert ftr.volume(rep.shape) == pytest.approx(8000 - math.pi * 4.0 * 10.0, rel=1e-9)  # the independent hole is built


def test_name_prefix_does_not_make_a_false_dependency():  # "Hole 1" failing must not skip a feature that refers to "Hole 10"
    feats = [base(), hole("Hole 1", 10, -1.0), hole("Hole 10", 30, 4.0),
             ftr.Feature("linear_pattern", "Pattern 1", {"source": "Hole 10", "count": 2, "dx": 0.0, "dy": 5.0, "dz": 0.0})]  # uses Hole 10 only
    rep = ftr.build_report(feats)  # rebuild
    assert [n for _i, n, _r in rep.errors] == ["Hole 1"] and rep.not_built == []  # the pattern still builds
    assert ftr.volume(rep.shape) == pytest.approx(8000 - 2 * math.pi * 4.0 * 10.0, rel=1e-6)  # two holes of r = 2


def test_failed_base_body_means_nothing_else_is_tried():  # no body to work on
    bad = base()  # block
    bad.p["depth"] = 0.0  # cannot build
    rep = ftr.build_report([bad, hole("Hole A", 10, 4.0)])  # rebuild
    assert [n for _i, n, _r in rep.errors] == ["Extrude 1"] and rep.not_built == ["Hole A"] and rep.shape is None  # base failed, hole skipped


def test_build_tracked_still_raises_the_first_error():  # callers that need a whole part still get an exception
    with pytest.raises(ftr.FeatureError, match="Hole A: Hole diameter must be greater than zero"):  # first failing feature
        ftr.build([base(), hole("Hole A", 10, -1.0), hole("Hole C", 20, 0.0)])  # builds
