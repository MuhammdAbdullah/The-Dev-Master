"""Assemblies, mates, fasteners, explode and motion study on real OpenCASCADE geometry (skipped when OCP is not installed)."""  # module purpose

import math  # angles

import pytest  # test runner

from axiom.engines import cad_geom as g  # vectors and placements

pytestmark = pytest.mark.skipif(not g.have_occt(), reason="OpenCASCADE (OCP) not installed")  # needs real geometry


def _ca():  # import inside tests so collection works without OCP
    from axiom.engines import cad_assembly as ca  # assemblies
    return ca  # module


def test_rotation_round_trip():  # rotation vectors and matrices agree, including half turns
    for w in [(0.3, -0.2, 0.9), (math.pi, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 2.0, 0.0)]:  # sample rotations
        m = g.rot_from_vector(w)  # to a matrix
        back = g.rot_from_vector(g.vector_from_rot(m))  # and back
        assert all(abs(m[i][j] - back[i][j]) < 1e-9 for i in range(3) for j in range(3))  # same rotation


def test_rb1_assembly_solves_from_loose_parts():  # every mate met, parts land where the geometry says
    ca = _ca()  # module
    asm = ca.rb1_demo()  # parts start scattered
    rep = asm.solve()  # solve
    assert rep.ok and not rep.conflicts and rep.residual < 1e-6  # every mate met
    assert rep.status["PCB 1"] == "fully defined" and rep.status["Wheel 1"] == "fully defined"  # located fully
    assert rep.status["Standoff 1"] == "under defined (1 DOF)"  # free to spin on its own axis, as in the familiar tool
    pcb = asm.component("PCB 1").placement.translation  # board position
    assert abs(pcb[2] - 12.0) < 1e-6 and abs(pcb[0]) < 1e-6 and abs(pcb[1]) < 1e-6  # 4 mm plate + 8 mm standoff, centred
    screw = asm.component("Screw 1").placement.translation  # screw head underside
    assert abs(screw[2] - 13.6) < 1e-6  # on top of the 1.6 mm board


def test_mate_kinds_and_bad_references():  # distance, angle and refusals with plain reasons
    ca = _ca()  # module
    asm = ca.Assembly("t")  # empty
    base = asm.add(ca.Component("Base 1", {"kind": "box", "size": [50, 50, 10]}))  # fixed base
    blk = asm.add(ca.Component("Block 1", {"kind": "box", "size": [10, 10, 10]}, g.Placement(g.rot_axis_angle((1, 1, 0), 30), (40, 30, 50))))  # tilted, away
    top = ca.Ref(base.name, "Top", "plane", (0, 0, 10), (0, 0, 1))  # base top face
    asm.add_mate("distance", top, ca.Ref(blk.name, "Bottom", "plane", (0, 0, 0), (0, 0, -1)), 5.0)  # 5 mm gap
    asm.add_mate("angle", ca.Ref(base.name, "Right plane", "plane", (0, 0, 0), (1, 0, 0)), ca.Ref(blk.name, "Right plane", "plane", (0, 0, 0), (1, 0, 0)), 30.0)  # 30 degrees
    rep = asm.solve()  # solve
    assert rep.ok  # met
    p = asm.component("Block 1").placement  # result
    assert abs(p.translation[2] - 15.0) < 1e-6  # 10 mm base + 5 mm gap
    x_dir = p.direction((1, 0, 0))  # block's x axis in the world
    assert abs(math.degrees(math.acos(max(-1.0, min(1.0, x_dir[0])))) - 30.0) < 1e-4  # 30 degrees from the base's x
    with pytest.raises(ValueError):  # concentric needs axes
        asm.add_mate("concentric", top, ca.Ref(blk.name, "Bottom", "plane", (0, 0, 0), (0, 0, -1)))  # planes
    with pytest.raises(ValueError):  # same part twice
        asm.add_mate("coincident", top, ca.Ref(base.name, "Front plane", "plane", (0, 0, 0), (0, 1, 0)))  # one part


def test_conflicting_mates_are_reported():  # over-defined assemblies name the failing mates
    ca = _ca()  # module
    asm = ca.Assembly("t")  # empty
    base = asm.add(ca.Component("Base 1", {"kind": "box", "size": [50, 50, 10]}))  # fixed
    blk = asm.add(ca.Component("Block 1", {"kind": "box", "size": [10, 10, 10]}, g.Placement(translation=(0, 0, 30))))  # free
    top = ca.Ref(base.name, "Top", "plane", (0, 0, 10), (0, 0, 1))  # base top
    bottom = ca.Ref(blk.name, "Bottom", "plane", (0, 0, 0), (0, 0, -1))  # block bottom
    asm.add_mate("distance", top, bottom, 5.0, name="Gap 5")  # 5 mm
    asm.add_mate("distance", top, bottom, 20.0, name="Gap 20")  # 20 mm: impossible together
    rep = asm.solve()  # solve
    assert not rep.ok and rep.conflicts  # reported
    assert "Over defined" in rep.summary()  # familiar wording


def test_references_found_on_real_faces():  # planes and hole axes come from the OpenCASCADE faces
    ca = _ca()  # module
    shape = ca.component_shape(ca.Component("P", {"kind": "box", "size": [40, 20, 5], "holes": [[10, 0, 3.2]]}))  # plate with a hole
    refs = ca.references("P", shape)  # references
    axes = [r for r in refs if r.kind == "axis" and r.radius]  # hole axes
    assert len(axes) == 1 and abs(axes[0].radius - 1.6) < 1e-9 and abs(axes[0].origin[0] - 10) < 1e-9  # the hole
    planes = [r for r in refs if r.kind == "plane" and r.name.startswith("Face")]  # flat faces
    assert len(planes) == 6  # a block has six


def test_gear_and_rotation_drive_through_motion_study():  # 2:1 gear turns half as far, the other way
    from axiom.engines import cad_motion as cm  # motion
    ca = _ca()  # module
    asm = ca.Assembly("gears")  # empty
    base = asm.add(ca.Component("Base 1", {"kind": "box", "size": [100, 40, 5]}))  # fixed
    g1 = asm.add(ca.Component("Gear 1", {"kind": "cylinder", "radius": 10, "height": 5}, g.Placement(translation=(3, 4, 9))))  # small gear
    g2 = asm.add(ca.Component("Gear 2", {"kind": "cylinder", "radius": 20, "height": 5}, g.Placement(translation=(40, -3, 12))))  # big gear
    for c, x in ((g1, -15), (g2, 15)):  # shafts
        asm.add_mate("concentric", ca.Ref(base.name, "Shaft", "axis", (x, 0, 5), (0, 0, 1)), ca.Ref(c.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)))  # on its shaft
        asm.add_mate("coincident", ca.Ref(base.name, "Top", "plane", (0, 0, 5), (0, 0, 1)), ca.Ref(c.name, "Bottom", "plane", (0, 0, 0), (0, 0, -1)))  # on the base
    asm.add_mate("rotation", ca.Ref(base.name, "Shaft", "axis", (-15, 0, 5), (0, 0, 1)), ca.Ref(g1.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), 0, name="Drive")  # motor
    asm.add_mate("gear", ca.Ref(g1.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), ca.Ref(g2.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), 0.5, name="Gear")  # 2:1
    assert asm.solve().summary() == "Fully defined"  # every part located
    study = cm.MotionStudy(duration=2, fps=20)  # 2 s
    study.track("Drive").set_key(0, 0)  # start
    study.track("Drive").set_key(2, 720)  # two turns
    res = cm.run(asm, study)  # solve every frame
    assert all(f.ok for f in res.frames)  # every frame met
    assert abs(res.angle_of("Gear 1", (0, 0, 1))[-1] - 720) < 1e-3  # two turns
    assert abs(res.angle_of("Gear 2", (0, 0, 1))[-1] + 360) < 1e-3  # one turn backwards
    assert asm.component("Gear 1").placement.translation == g1.placement.translation  # assembly restored after the run
    assert "time_s" in res.csv().splitlines()[0]  # CSV header


def test_interference_explode_bom_and_files(tmp_path):  # clashes, explode steps, BOM, STEP and save/load
    ca = _ca()  # module
    asm = ca.rb1_demo()  # buggy
    asm.solve()  # place parts
    clashes = asm.interference()  # check
    assert clashes and all(c[3].startswith("Expected") for c in clashes)  # only screws in standoffs (threads not modelled)
    wheel = asm.component("Wheel 1")  # move a wheel into the plate
    wheel.placement = g.Placement(wheel.placement.rotation, (40.0, -30.0, 0.0))  # clash
    assert any(c[3] == "Clash" and "Wheel 1" in c[:2] for c in asm.interference())  # found
    asm.solve()  # back in place
    asm.auto_explode(30.0)  # steps
    places = asm.exploded_placements(1.0)  # fully exploded
    assert places["PCB 1"].translation[2] > asm.component("PCB 1").placement.translation[2]  # board moved up
    bom = {r["part_no"]: r["qty"] for r in asm.bom()}  # BOM
    assert bom["STANDOFF-M3x8"] == 4 and bom["ISO4762-M3x6"] == 4 and bom["WHEEL-43"] == 2  # grouped
    step = asm.export_step(tmp_path / "asm.step", 1.0)  # exploded STEP
    assert step.stat().st_size > 10000  # real solids
    path = asm.save(tmp_path / "asm.json")  # save
    again = ca.Assembly.load(path)  # load
    assert len(again.mates) == len(asm.mates) and again.solve().ok  # same assembly, still solves


def test_fastener_library_sizes_and_smart_insert():  # nominal sizes and a screw mated into a hole
    from axiom.engines import cad_fasteners as fl  # library
    ca = _ca()  # module
    assert fl.tap_drill("M3") == 2.5 and fl.clearance_hole("M3") == 3.4 and fl.clearance_hole("M3", "fine") == 3.2  # ISO numbers
    assert fl.part_number("shcs", "M4", 10) == "ISO4762-M4x10"  # BOM part number
    shape = fl.make_shape("shcs", "M3", 8.0)  # real solid
    lo, hi = g.occt_bbox(shape)  # extent
    assert abs(hi[2] - 3.0) < 1e-6 and abs(lo[2] + 8.0) < 1e-6 and abs(hi[0] - 2.75) < 1e-6  # head 3 high, Ø5.5, shank 8 long
    asm = ca.Assembly("t")  # empty
    plate = asm.add(ca.Component("Plate 1", {"kind": "box", "size": [40, 20, 5], "holes": [[10, 0, 3.4]]}))  # plate with a clearance hole
    hole = next(r for r in asm.refs(plate.name) if r.kind == "axis" and r.radius)  # hole axis
    seat = ca.Ref(plate.name, "Top", "plane", (0, 0, 5), (0, 0, 1))  # top face
    screw = fl.insert_on_hole(asm, "shcs", "M3", 10.0, hole, seat)  # smart insert
    assert asm.solve().ok  # mated
    t = screw.placement.translation  # where it went
    assert abs(t[0] - 10) < 1e-6 and abs(t[1]) < 1e-6 and abs(t[2] - 5) < 1e-6  # in the hole, head on the face
    assert not asm.interference()  # clearance hole: no overlap
    with pytest.raises(ValueError):  # not in the library
        fl.make_component(asm, "standoff", "M12", 10)  # no M12 standoffs


def test_cad_workspace_assembly_and_motion(qtbot, tmp_path, monkeypatch):  # ribbon buttons work end to end in the real window
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "Asm test"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no save prompt
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    page = win.pages["cad"]  # page
    for label in ("Mate", "Fasteners", "Motion study", "Insert component", "GD&T", "Detail view"):  # formerly planned tools
        assert page.tool_buttons[label].isEnabled() and "Planned" not in page.tool_buttons[label].text()  # now working
    assert page.run_command("Mate") == "ran"  # opens the assembly (RB-1 built from mates)
    assert page.assembly.report and page.assembly.report.ok  # solved
    assert (tmp_path / "proj" / "cad" / "assembly.axiom.json").exists()  # saved in the project
    page.model_tabs.setCurrentIndex(1)  # Motion study tab
    assert page.assembly.motion_panel.isVisibleTo(page)  # timeline shown
    page.assembly.m_mate.setCurrentText("Wheel 1 drive")  # drive a wheel
    page.assembly.add_key()  # one turn over the timeline
    page.assembly.m_duration.setValue(1.0)  # short
    page.assembly.m_fps.setValue(10)  # few frames
    page.assembly.study.tracks[0].keys = [(0.0, 0.0), (1.0, 360.0)]  # keys in the new duration
    page.assembly._show_keys("Wheel 1 drive")  # table
    page.assembly.run_motion()  # calculate
    assert len(page.assembly.result.frames) == 11 and all(f.ok for f in page.assembly.result.frames)  # solved
    page.assembly.export_motion()  # CSV
    assert (tmp_path / "proj" / "outputs" / "motion_study.csv").exists()  # written
