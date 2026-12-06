"""Wave-3 fixes of the sketcher: conflict naming speed, rank-revealing DOF count, rotatable rectangles, fillets between curves, trim keeps relations, patterns, conics, text, undo and relation editing."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # hand checks
import time  # timing

import pytest  # tests

from axiom.engines.sketch import Sketch  # model


def test_conflict_naming_24_gon_is_fast() -> None:  # gap 5
    s = Sketch()  # sketch
    lines = s.add_polygon(0, 0, 20, 24)  # 24 sides: about 71 relations
    assert len(s.relations) >= 70  # as in the report
    s.add_dimension("length", lines[0], 5.0)  # fine
    t0 = time.perf_counter()  # start
    with pytest.raises(ValueError) as err:  # conflicting second length
        s.add_dimension("length", lines[7], 6.0)  # equal sides cannot have two lengths
    dt = time.perf_counter() - t0  # elapsed
    assert dt < 2.0, f"conflict naming took {dt:.2f} s"  # generous limit on a loaded machine
    msg = str(err.value)  # message
    assert "length 5" in msg and "length 6" in msg  # both dimensions named


def test_conflict_naming_without_numpy_is_correct_and_bounded(monkeypatch) -> None:  # pure-Python fallback
    from axiom.engines import sketch_solver as sv
    monkeypatch.setattr(sv, "USE_NUMPY", False)  # force the fallback
    s = Sketch()
    lines = s.add_polygon(0, 0, 20, 24)
    s.add_dimension("length", lines[0], 5.0)
    t0 = time.perf_counter()
    with pytest.raises(ValueError) as err:
        s.add_dimension("length", lines[7], 6.0)
    assert time.perf_counter() - t0 < 15.0  # was 13 s with numpy-less loops before; about 3 s now
    assert "equal on Line 1 and Line 8" in str(err.value) and "length 6" in str(err.value)


def _nearly_singular(phi: float, width: float = 10.0):  # a line whose length and horizontal extent differ by a direction of phi rad
    s = Sketch()
    ref = s.add("line", 0, 0, 5, 0)
    ln = s.add("line", 0, 0, width, width * phi)
    s.add_relation("fixed", ref)
    s.add_relation("coincident", ln, ref, pts=("start", "start"))
    s.add_dimension("hdist", ln, width, ln, pts=("start", "end"))  # direction (1, 0)
    s.add_dimension("length", ln, math.hypot(width, width * phi))  # direction (cos phi, sin phi): independent by sin(phi)
    return s.solve()


@pytest.mark.parametrize("phi", [1e-3, 1e-5, 1e-6, 3e-7])
@pytest.mark.parametrize("numpy_on", [True, False])
def test_rank_of_nearly_singular_sketch(phi, numpy_on, monkeypatch) -> None:  # gap 4: truly 0 degrees of freedom, nothing redundant
    from axiom.engines import sketch_solver as sv
    monkeypatch.setattr(sv, "USE_NUMPY", numpy_on)
    res = _nearly_singular(phi)
    assert res.dof == 0 and res.status == "fully" and not res.redundant  # four unknowns, four independent rows (the old fixed threshold called the length redundant from 1e-5 rad)


def test_rank_still_reports_true_redundancy_and_freedom(monkeypatch) -> None:  # the finer threshold must not hide real dependencies
    from axiom.engines import sketch_solver as sv
    for numpy_on in (True, False):
        monkeypatch.setattr(sv, "USE_NUMPY", numpy_on)
        s = Sketch()
        ref = s.add("line", 0, 0, 5, 0)
        ln = s.add("line", 0, 0, 10, 0)
        s.add_relation("fixed", ref)
        s.add_relation("coincident", ln, ref, pts=("start", "start"))
        s.add_dimension("length", ln, 10.0)
        assert s.solve().dof == 1  # direction still free
        s.add_relation("horizontal", ln)
        assert s.solve().dof == 0
        res = s.add_relation("horizontal", ln)  # the same relation again: redundant
        assert res.status == "over" and res.dof == 0
