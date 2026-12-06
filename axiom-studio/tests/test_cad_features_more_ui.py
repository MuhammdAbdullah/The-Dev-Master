"""Mechanical CAD workspace: the wave-2 feature tools (hole wizard, thread, fillet and chamfer variants, dome, scale, move, split, combine, wrap, revolve about a reference axis) through the same entry points the ribbon uses, headless. Volumes are compared with hand calculations."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # the feature engine needs the OpenCASCADE wheel

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import features as ftr  # engine
from axiom.engines import features_more as fm  # tables
from axiom.engines import refgeom as rg  # reference geometry
from axiom.engines.picking import Topology  # numbering for picks
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window
from axiom.workspaces import cad_features_ui as fui  # dialogs


@pytest.fixture  # a CAD page with a 40 x 30 plate sketch, a 5 mm disc and a 5 x 8 profile
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    p = win.pages["cad"]  # its page
    for name, kind, args in (("Sketch 1", "rect", (-20, -15, 40, 30)), ("Sketch 2", "circle", (0, 0, 5)), ("Sketch 3", "rect", (5, 0, 5, 8)), ("Art", "rect", (0, 0, 12, 6))):  # sketches
        s = Sketch(name=name)  # a sketch
        s.add(kind, *args)  # its outline
        p.sketches.append(s)  # drawn
    p.reports = []  # what the page reported
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    return p  # the page


def plate(page, depth=10.0):  # base feature through the same entry point the ribbon uses
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": depth, "z0": 0.0})  # builds


def volume(page):  # volume of the current part
    return ftr.volume(page.part_shape)  # mm^3


def test_new_ribbon_tools_are_enabled(page):  # no greyed-out buttons for what now works
    for name in ("Hole wizard", "Thread", "Variable fillet", "Face fillet", "Full round fillet", "Chamfer 2 distances", "Chamfer distance-angle", "Dome", "Wrap", "Move/copy body", "Thicken", "Scale", "Split", "Combine"):
        assert page.tool_buttons[name].isEnabled(), name  # works


def test_hole_wizard_dialog_values_and_feature_tree(page):  # the dialog's own values go in, the tree row shows the designation
    plate(page, 20.0)  # 40 x 30 x 20
    dlg = fui.FeatureDialog("hole_wizard", [s.name for s in page.sketches], [], None, extra=page._feature_extra())  # the form
    vals = dlg.values()  # defaults
    assert vals["standard"] == "clearance" and vals["size"] == "M5" and vals["fit"] == "normal" and vals["sketch"] == "(none)"  # defaults
    assert set(dlg.widgets["size"].itemText(i) for i in range(dlg.widgets["size"].count())) == set(fm.SIZES)  # ISO sizes
    assert "Sketch 1" in [dlg.widgets["sketch"].itemText(i) for i in range(dlg.widgets["sketch"].count())]  # sketches listed after (none)
    vals.update({"standard": "tapped", "size": "M8", "x": 5.0, "y": 0.0, "depth": 0.0, "thread_depth": 8.0})  # blind M8, thread 8 deep
    assert page.add_feature("hole_wizard", vals)  # built
    drill_depth = 8.0 + 2 * 1.25  # thread plus two pitches
    assert volume(page) == pytest.approx(24000 - math.pi * 6.8 ** 2 / 4 * drill_depth, rel=1e-6)  # tap drill 6.8
    f = page.features[-1]  # the feature
    assert f.p["cosmetic"]["designation"] == "M8x1.25" and "M8x1.25 tapped" in page._feature_label(f)  # stored and shown
    assert fui.tool_of(f.kind, f.p) == "hole_wizard"  # edits reopen the same dialog


def test_hole_at_reference_point_and_on_sketch_plane(page):  # a reference point sets x, y; a sketch plane starts the hole at that plane
    plate(page)  # plate
    page.refs.points.append(rg.RefPoint("Point 1", (7.0, -4.0, 0.0)))  # reference point
    vals = {**fui.defaults("hole"), "d": 4.0, "depth": 0.0, "at_point": "Point 1"}  # plain through hole there
    assert page.add_feature("hole", vals)  # built
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # drilled
    assert (page.features[-1].p["x"], page.features[-1].p["y"]) == (7.0, -4.0)  # position came from the point
    plane = rg.offset_plane(rg.STANDARD["Top plane"], 6.0, "Plane 6")  # plane at z = 6
    page.refs.planes.append(plane)  # make it available
    s = Sketch(name="On plane 6")  # sketch on it
    s.place_on(plane)  # frame
    page.sketches.append(s)  # drawn
    vals = {**fui.defaults("hole"), "x": -10.0, "y": 0.0, "d": 4.0, "depth": 3.0, "sketch": "On plane 6"}  # 3 mm deep from z = 6
    assert page.add_feature("hole", vals)  # built
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10 - math.pi * 4 * 3, rel=1e-6)  # second hole is 3 deep, not 10


def test_revolve_about_a_reference_axis_through_the_dialog_values(page):  # axis chosen by name; the ring is 40 x 2 pi x 7.5 about it
    page.refs.axes.append(rg.RefAxis("Axis 1", (30.0, 0.0, 0.0), (0.0, 1.0, 0.0)))  # vertical line at x = 30, in the sketch plane
    s = Sketch(name="Far profile")  # profile 5 to 10 mm from the axis
    s.add("rect", 35, 0, 5, 8)  # rectangle
    page.sketches.append(s)  # drawn
    dlg = fui.FeatureDialog("revolve", [x.name for x in page.sketches], [], None, extra=page._feature_extra())  # form
    assert [dlg.widgets["axis"].itemText(i) for i in range(dlg.widgets["axis"].count())] == ["x", "y", "Axis 1"]  # sketch axes then reference axes
    assert page.add_feature("revolve", {"sketch": "Far profile", "axis": "Axis 1", "angle": 360.0})  # built
    assert volume(page) == pytest.approx(40 * 2 * math.pi * 7.5, rel=1e-9)  # Pappus
    assert page.features[-1].p["ref_axis"]["origin"] == [30.0, 0.0, 0.0]  # stored as numbers
    page.features[-1].p["axis"] = "Axis 1"  # reopen for editing: the dialog selects the stored name
    assert fui.initial_values("revolve", page.features[-1].p)["axis"] == "Axis 1"  # shown


def test_thread_tool_end_to_end_and_variants_map_back_to_their_dialogs(page):  # M10 thread on a shaft built from the disc sketch
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})  # 10 mm shaft, 20 long
    base = volume(page)  # plain shaft
    vals = {**fui.defaults("thread"), "type": "external", "size": "M10", "length": 7.5, "z0": 4.0}  # 5 turns of 1.5 mm pitch, ends blunt
    assert page.add_feature("thread", vals)  # real helical grooves
    assert page.features[-1].p["run_out"] is False  # yes/no became a boolean
    assert base - volume(page) == pytest.approx(fm.thread_volume_inside("external", 10.0, 1.5, 5.0), rel=0.02)  # Pappus groove volume
    for tool, kind in (("fillet_var", "fillet"), ("fillet_face", "fillet"), ("fillet_full", "fillet"), ("chamfer2", "chamfer"), ("chamfer_da", "chamfer")):  # variants
        k, p = fui.make_params(tool, {**fui.defaults(tool)})  # parameters
        assert k == kind and fui.tool_of(k, p) == tool  # round trip


def test_variable_fillet_and_chamfer_with_angle_through_the_page(page):  # picks passed as descriptors, as the 3D view stores them
    plate(page)  # plate
    shape = page.part_shape  # built part
    topo = Topology(shape)  # numbering
    corner = next(e.index for e in topo.edges if e.direction and abs(e.direction[2]) > 0.9 and e.centre[0] > 19 and e.centre[1] > 14)  # vertical corner edge
    vals = {**fui.defaults("fillet_var"), "size": 1.0, "size_end": 3.0, "edges": "picked"}  # 1 to 3 mm
    vals["picked"] = [topo.descriptor("edge", corner)]  # as stored by a click
    assert page.add_feature("fillet_var", vals)  # built
    assert 12000 - volume(page) == pytest.approx((1 - math.pi / 4) * 10 * 13 / 3, rel=0.03)  # linear radius law
    top_edge = Topology(page.part_shape)  # numbering of the rounded part
    e = next(x.index for x in top_edge.edges if x.direction and abs(x.direction[1]) > 0.9 and x.centre[0] < -19 and x.centre[2] > 9)  # long top edge at x = -20
    vals = {**fui.defaults("chamfer_da"), "size": 3.0, "angle": 30.0, "edges": "picked", "picked": [top_edge.descriptor("edge", e)]}  # distance and angle
    before = volume(page)  # before
    assert page.add_feature("chamfer_da", vals)  # built
    removed = before - volume(page)  # taken
    length = top_edge.edges[e].length  # edge length
    assert removed == pytest.approx(3.0 * 3.0 * math.tan(math.radians(30)) / 2 * length, rel=1e-3)  # triangle 3 x 3 tan 30


def test_body_tools_through_the_page(page):  # scale, move, split, dome on one part, each against its hand value
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 10.0, "z0": 0.0})  # post r = 5, h = 10
    v0 = math.pi * 25 * 10  # post
    assert page.add_feature("dome", {"height": 2.0, "face": "top"})  # cap
    assert volume(page) == pytest.approx(v0 + math.pi * 2 * (3 * 25 + 4) / 6, rel=1e-6)  # + spherical cap
    assert page.add_feature("scale", {**fui.defaults("scale"), "factor": 2.0})  # double
    assert volume(page) == pytest.approx((v0 + math.pi * 2 * (3 * 25 + 4) / 6) * 8, rel=1e-6)  # cube of the factor
    assert page.add_feature("split", {"plane": "z", "at": 5.0, "keep": "below"})  # lower half of the doubled post, below z = 5
    assert volume(page) == pytest.approx(math.pi * 100 * 5, rel=1e-6)  # r = 10 now, 5 mm of it
    assert page.add_feature("move_body", {**fui.defaults("move_body"), "dz": 3.0})  # lift
    assert ftr.bbox(page.part_shape)[2] == pytest.approx(3.0, abs=1e-6)  # moved up


def test_wrap_through_the_page(page):  # the 12 x 6 artwork wrapped on a radius-5 post
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})  # post
    before = volume(page)  # post
    assert page.add_feature("wrap", {**fui.defaults("wrap"), "sketch": "Art", "depth": 0.5, "mode": "emboss", "zc": 4.0})  # raised 0.5 mm
    assert volume(page) - before == pytest.approx((12 / 5.0) * 6.0 * (5.5 ** 2 - 5.0 ** 2) / 2, rel=1e-6)  # (arc / R) x height x ((R + h)^2 - R^2) / 2


def _defaults(page, tool, **over):  # the dialog's own default values for a tool, with a few overrides
    dlg = fui.FeatureDialog(tool, [s.name for s in page.sketches], [], None, extra=page._feature_extra())  # form
    return {**dlg.values(), **over}  # values as shown, then the part-dependent choices


def test_defaults_of_the_tools_that_need_special_geometry_build(page):  # thread on a shaft, dome and wrap on a post, full round on a rib, face fillet on picked faces
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})  # post r = 5
    assert page.add_feature("thread", _defaults(page, "thread", length=5.0, z0=4.0))  # M10 on the 10 mm post
    assert page.add_feature("dome", _defaults(page, "dome")), page.reports  # 3 mm cap on the top
    assert page.add_feature("wrap", _defaults(page, "wrap", sketch="Art", zc=5.0))  # artwork on the post
    plate_page_shapes = page.part_shape  # the post with all of that
    assert ftr.volume(plate_page_shapes) > math.pi * 25 * 20 - 100  # still a solid post (thread removed less than a cap added, wrap added)


def test_defaults_of_picked_face_fillets_build(page):  # face fillet and full round on faces picked as the 3D view would store them
    plate(page)  # 40 x 30 x 10
    line = Sketch(name="Line")  # rib centre line
    line.add("line", -10, 0, 10, 0)  # 20 mm
    page.sketches.append(line)  # drawn
    assert page.add_feature("rib", {"sketch": "Line", "thickness": 4.0, "depth": 6.0, "z0": 10.0})  # rib 20 x 4 x 6 on the plate
    topo = Topology(page.part_shape)  # numbering
    face = lambda test: topo.descriptor("face", next(f.index for f in topo.faces if f.normal is not None and test(f)))  # descriptor of the first matching flat face
    crown = face(lambda f: f.normal[2] > 0.9 and abs(f.centre[2] - 16) < 1e-6)  # top of the rib
    side_a = face(lambda f: f.normal[1] > 0.9 and abs(f.centre[1] - 2) < 1e-6)  # +y side of the rib
    side_b = face(lambda f: f.normal[1] < -0.9 and abs(f.centre[1] + 2) < 1e-6)  # -y side
    before = volume(page)  # with the rib
    vals = _defaults(page, "fillet_full", faces="picked", picked=[side_a, crown, side_b])  # side, middle, side
    assert page.add_feature("fillet_full", vals)  # built
    assert before - volume(page) == pytest.approx((2 * 4 - math.pi * 4 / 2) * 20, rel=0.03)  # half-round crown
    top = face(lambda f: f.normal[2] > 0.9 and abs(f.centre[2] - 10) < 1e-6 and f.area > 500)  # plate top (the outline touches the rib, so use a side face instead)
    side = face(lambda f: f.normal[0] > 0.9)  # +x end of the plate
    before = volume(page)  # before
    assert page.add_feature("fillet_face", _defaults(page, "fillet_face", size=2.0, faces="picked", picked=[top, side]))  # edge between plate top and its +x end
    assert before - volume(page) == pytest.approx((1 - math.pi / 4) * 4 * 30, rel=1e-6)  # one rounded 30 mm edge
