"""Surface bodies as assembly components: translucent, no volume, no interference, included in clearance (engine and CAD workspace)."""  # purpose

import pytest

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.core.project import Project  # noqa: E402
from axiom.core.settings import ApiKeyStore, Settings  # noqa: E402
from axiom.engines import assembly as asm  # noqa: E402
from axiom.engines import features as ft  # noqa: E402
from axiom.engines import surfaces as srf  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402
from axiom.ui.context import AppContext  # noqa: E402
from axiom.ui.main_window import MainWindow  # noqa: E402


def rect_sketch(w, d, x=0.0, y=0.0):
    s = Sketch()
    s.add("rect", x, y, w, d)
    return s.to_dict()


def box(w, d, h):
    return ft.build([ft.Feature("extrude", "Box", {"sketch": rect_sketch(w, d), "depth": h})])


def skin(w, d):  # a flat surface body (a face, no volume)
    return ft.build([ft.Feature("surf_planar", "Skin", {"sketch": rect_sketch(w, d), "z0": 0.0})])


def test_surface_component_has_no_volume_no_interference_but_has_clearance():
    plate = asm.Component("Skin-1", "surface:Skin")  # 40 x 30 flat surface at z = 0
    block = asm.Component("Block-1", "part", 5, 5, -2)  # 10 x 10 x 5 block straddling the surface (z from -2 to 3)
    a = asm.Assembly([plate, block])
    local = {"Skin-1": skin(40, 30), "Block-1": box(10, 10, 5)}
    placed = asm.placed_shapes(a, local)
    assert asm.is_surface(placed["Skin-1"]) and not asm.is_surface(placed["Block-1"])
    assert asm.interference(placed) == []  # the sheet passes through the block: no volume, so no overlap is reported
    assert asm.solid_volume(placed) == pytest.approx(10 * 10 * 5, rel=1e-9)  # the block only: 500 mm3
    assert asm.surface_area(placed) == pytest.approx(40 * 30, rel=1e-9)  # 1200 mm2
    block.z = 12.0  # lift the block to z = 12..17
    placed = asm.placed_shapes(a, local)
    c = asm.clearance(placed, "Skin-1", "Block-1")
    assert c.distance_mm == pytest.approx(12.0, abs=1e-6)  # surfaces count in clearance: 12 mm
    assert c.point_a[2] == pytest.approx(0.0, abs=1e-6) and c.point_b[2] == pytest.approx(12.0, abs=1e-6)


def test_mates_work_with_a_surface_component():
    a = asm.Assembly([asm.Component("Skin-1", "surface:Skin"), asm.Component("Block-1", "part", 5, 5, 40)], [asm.Mate("rest_on", "Skin-1", "Block-1", 0.0)])
    local = {"Skin-1": skin(40, 30), "Block-1": box(10, 10, 5)}
    asm.solve(a, local)
    assert ft.bbox(asm.place(local["Block-1"], a.find("Block-1")))[2] == pytest.approx(0.0, abs=1e-6)  # block sits on the sheet


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))
    win = MainWindow(ctx)
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    p = win.pages["cad"]
    for name, kind, args in (("Sketch 1", "rect", (-10, -10, 20, 20)), ("Sketch 2", "circle", (0, 0, 5))):
        s = Sketch(name=name)
        s.add(kind, *args)
        p.sketches.append(s)
    p.reports = []
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))
    return p


def test_workspace_inserts_a_surface_body_as_a_translucent_component(page):
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 10.0, "z0": 0.0})  # solid cylinder r 5, h 10
    assert page.add_feature("surf_planar", {"sketch": "Sketch 1", "z0": 30.0})  # 20 x 20 sheet at z = 30
    sources = page._component_sources()
    assert sources["Surface: Planar surface 1"] == "surface:Planar surface 1" and sources["Part (features)"] == "part"
    assert page.add_component("Part (features)") and page.add_component("Surface: Planar surface 1")
    names = [c.name for c in page.assembly.components]
    assert names == ["Part-1", "Planar surface 1-1"]
    placed = page._asm_placed
    assert asm.solid_volume(placed) == pytest.approx(3.141592653589793 * 25 * 10, rel=1e-6)  # the cylinder only, pi r^2 h = 785.4 mm3
    assert asm.surface_area(placed) == pytest.approx(400.0, rel=1e-9)  # 20 x 20 sheet
    assert page.interference_tool() == []  # nothing overlaps (and the sheet is skipped)
    c = page.measure_clearance("Part-1", "Planar surface 1-1")
    assert c.distance_mm == pytest.approx(20.0, abs=1e-6)  # from the cylinder top at z = 10 to the sheet at z = 30
    keys = page.view.body_keys
    alpha = page.view.body_style[keys.index("Planar surface 1-1")][0]
    assert alpha < 255 and page.view.body_style[keys.index("Part-1")][0] == 255  # sheet see-through, solid opaque
    assert asm.load_assembly(page.ctx.project.path("cad/assembly.json")).find("Planar surface 1-1").source == "surface:Planar surface 1"  # saved


def test_surface_only_part_cannot_be_inserted_as_the_solid(page):
    assert page.add_feature("surf_planar", {"sketch": "Sketch 1", "z0": 0.0})
    assert "Part (features)" in page._component_sources()
    assert not page.add_component("Part (features)")
    assert "no solid body" in page.reports[-1][1]
