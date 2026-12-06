"""Analysis hooks in the Mechanical CAD workspace (headless Qt, offscreen): simulation advisor to Analysis, Evaluate extras, motion study timeline. Nothing here was run on a real screen."""  # module purpose

import json  # saved files
import math  # hand calculations

import pytest  # tests

pytest.importorskip("OCP")  # the kernel is optional
pytest.importorskip("numpy")  # ray casting

from axiom.core.model import RobotJoint  # robot joints
from axiom.engines import sim_advisor as adv  # advisor
from axiom.engines import studies  # analysis studies
from axiom.engines.discovery import find_engine  # engine paths
from axiom.engines.sketch import Sketch  # sketches
from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch

GMSH, CCX = find_engine("gmsh"), find_engine("ccx")  # installed engines


def test_ribbon_has_the_new_tools_enabled(page):  # no silent gaps
    for name in ("Section properties", "Thickness", "Draft and undercut", "Mass table", "Check model", "Simulation advisor", "Motion study", "Clear colours"):  # new buttons
        assert page.tool_buttons[name].isEnabled() and "Planned" not in page.tool_buttons[name].text(), name  # working


# ---- evaluate extras ------------------------------------------------------------------------
def test_section_properties_of_the_plate_by_hand(page):  # 40 x 30 x 10 plate centred on the origin
    plate(page)  # extrude
    s = page.section_properties("z", 5.0)  # plan section
    assert s.area == pytest.approx(1200.0, rel=1e-9) and s.iu == pytest.approx(40 * 30 ** 3 / 12, rel=1e-9) and s.iv == pytest.approx(30 * 40 ** 3 / 12, rel=1e-9)  # b h
    assert s.centroid == pytest.approx((0, 0, 5), abs=1e-9)  # centred
    assert page.last_report["title"].startswith("Section properties") and any("estimate" in n or "Exact" in n for n in page.last_report["notes"])  # report with limits
    assert page.section_properties("z", 99.0) is None and page.reports[-1][0] == "Error"  # outside the part: Problems tab


def test_thickness_mass_table_and_check_on_the_plate(page):  # plate 10 mm thick, PLA 1240 kg/m3
    plate(page)  # extrude
    t = page.thickness_tool()  # ray cast
    assert t.min_mm == pytest.approx(10.0, rel=0.01)  # the thickness
    assert len(page.view.bodies) >= 1 and sum(len(b[0]) for b in page.view.bodies) == len(t.triangles)  # coloured display replaced the picture, every triangle shown
    m = page.mass_table_tool()  # mass
    assert m.rows[0].volume_mm3 == pytest.approx(12000.0, rel=1e-9) and m.total_mass_kg == pytest.approx(12000 * 1240 * 1e-9, rel=1e-9)  # volume * density = 14.88 g
    assert m.com == pytest.approx((0, 0, 5), abs=1e-6)  # middle of the plate
    assert page.last_report["rows"][-1][0] == "Total" and "14.880" in page.last_report["rows"][-1][3]  # table in grams
    rep = page.check_model_tool()  # check
    assert rep.ok and not rep.issues and "OK" in page.last_report["rows"][0][0].upper()  # clean
    d = page.draft_tool((0, 0, 1), 1.0)  # pull along z
    assert len(d.of("needs_draft")) == 4 and not d.of("undercut")  # four vertical walls
    page.clear_analysis_display()  # normal picture
    assert any(k == "part" for k in page.view.body_keys)  # back


# ---- simulation advisor ----------------------------------------------------------------------
def test_advisor_writes_the_study_and_analysis_shows_it(page):  # Send to Analysis
    plate(page)  # extrude
    p = page.advise_simulation()  # proposal and study
    assert p.rule == "base" and p.complete and p.material == "PLA (3D printed, rough)"  # compact block on a base; the CAD material is PLA
    store = page.ctx.project.path("analysis/studies.json")  # file
    saved = studies.load_studies(store)  # read back
    assert [s.name for s in saved] == ["CAD part static"] and saved[0].geometry == "step" and saved[0].step_file == "cad/part.step"  # linked
    assert page.ctx.project.path("cad/part.step").exists() and saved[0].material == "PLA (3D printed, rough)"  # exported and material from the part
    page.advise_simulation()  # again
    assert len(studies.load_studies(store)) == 1  # replaced, not duplicated
    win = page.window()  # main window
    page.open_analysis()  # the ribbon action
    an = win.pages["analysis"]  # Analysis page
    an.activated(None)  # the shell calls this when the page is shown
    assert any(s.name == "CAD part static" for s in an.studies) and an.studies[an.current].name == "CAD part static"  # shown and selected


def test_advisor_uses_two_clicked_faces_when_given(page):  # first fixed, second loaded
    plate(page)  # extrude
    from axiom.engines.picking import Pick  # pick record
    topo = page._topos["part"]  # numbering
    front = [f.index for f in topo.faces if f.normal and f.normal[1] < -0.99][0]  # y-min face
    top = [f.index for f in topo.faces if f.normal and f.normal[2] > 0.99][0]  # z-max face
    page.view.selection = [Pick("part", "face", front), Pick("part", "face", top)]  # as if clicked
    p = page.advise_simulation(force_n=60.0)  # advise
    assert p.rule == "picks" and p.fixtures[0].face == front and p.loads[0].face == top and p.loads[0].vector == (0.0, 0.0, -60.0)  # as clicked


@pytest.mark.skipif(not (GMSH and CCX), reason="Gmsh and CalculiX are not installed")
def test_advised_beam_runs_through_the_analysis_engine_and_matches_beam_theory(page, tmp_path):  # the same call the Analysis workspace makes
    bar = Sketch(name="Bar")  # 100 x 10 outline
    bar.add("rect", -50, -5, 100, 10)  # rectangle
    page.sketches.append(bar)  # drawn
    assert page.add_feature("extrude", {"sketch": "Bar", "depth": 10.0, "z0": 0.0})  # 100 x 10 x 10 bar
    p = page.advise_simulation(force_n=100.0)  # advisor
    assert p.rule == "beam" and p.beam_axis == "x"  # recognised
    st = studies.load_studies(page.ctx.project.path("analysis/studies.json"))[0]  # the saved study
    st.mesh_size_mm, st.material = 2.5, "Structural steel S235"  # fine mesh, steel for the hand number
    res = studies.run_study(st, studies.EngineSet(GMSH, CCX), tmp_path / "w", project_root=page.ctx.project.folder)  # exactly what Analysis runs
    assert res.ok, res.message  # solved on the real part
    hand = adv.beam_hand_check(page.part_shape, p, 100.0, 210000.0)  # delta = P L^3 / (3 E I)
    assert res.values["max_displacement_mm"] == pytest.approx(hand["tip_deflection_mm"], rel=0.03)  # within 3 %
    assert any("estimate" in s.lower() for s in res.limits + [res.disclaimer])  # limits travel along


# ---- motion study -----------------------------------------------------------------------------
@pytest.fixture  # two copies of the plate, the second 60 mm to the right
def two_plates(page):
    plate(page)  # extrude
    assert page.add_component("Part (features)", x=0.0) and page.add_component("Part (features)", x=60.0)  # Part-1, Part-2
    return page  # page


def test_motion_timeline_scrub_and_interference_table_by_hand(two_plates):  # Part-2 slides from x = 60 to x = 20 in 2 s at 2 fps
    p = two_plates  # page
    p.motion_study_tool()  # show the panel
    assert p._motion_panel is not None and p.motion_open and not p._motion_panel.isHidden()  # visible
    p.timeline.fps = 2.0  # five frames
    p.motion_add_keyframe(0.0, ["Part-2"])  # start pose
    p.assembly.find("Part-2").x = 20.0  # moved
    p.motion_add_keyframe(2.0, ["Part-2"])  # end pose
    p.assembly.find("Part-2").x = 60.0  # back to the saved place
    assert p.motion_slider.maximum() == 4 and json.loads(p.ctx.project.path("cad/motion.json").read_text())["fps"] == 2.0  # five frames saved
    p.motion_slider.setValue(2)  # scrub to t = 1 s
    assert p.motion_frame == 2 and "t = 1.00 s" in p.motion_time.text()  # label
    from axiom.engines.features import bbox  # extent
    assert bbox(p.motion_frame_placed["Part-2"])[0] == pytest.approx(20.0, abs=1e-6)  # x = 40: left edge at 20
    res = p.motion_check()  # interference on every frame
    assert [round(r.total_mm3) for r in res.rows] == [0, 0, 0, 3000, 6000]  # overlap width 40 - x at x = 60, 50, 40, 30, 20, times 30 x 10
    assert res.clashing_frames == [3, 4] and p.motion_table.rowCount() == 5 and p.motion_table.item(4, 3).text().startswith("Part-1/Part-2")  # table
    assert any("Motion study: frame 4" in m for _l, m in p.reports)  # first clash in Problems
    p.motion_toggle_play()  # play from frame 2
    assert p._motion_timer.isActive()  # running
    p._motion_tick(); p._motion_tick(); p._motion_tick()  # two frames forward, then the tick at the last frame stops it
    assert p.motion_slider.value() == 4 and not p._motion_timer.isActive()  # stopped at the end
    p.motion_study_tool()  # hide the panel
    assert not p.motion_open and p._motion_panel.isHidden() and not p._motion_timer.isActive()  # closed


def test_motion_export_frames_writes_one_image_per_frame(two_plates, tmp_path):  # PNGs
    p = two_plates  # page
    p.timeline.fps = 1.0  # one per second
    p.motion_add_keyframe(0.0, ["Part-2"])  # start
    p.assembly.find("Part-2").x = 30.0  # moved
    p.motion_add_keyframe(2.0, ["Part-2"])  # end
    p.view.resize(320, 240)  # small picture (the viewport size depends on the layout, so only compare with the viewport)
    files = p.motion_export_frames(tmp_path / "frames")  # export
    assert [f.name for f in files] == ["frame_0001.png", "frame_0002.png", "frame_0003.png"] and all(f.stat().st_size > 500 for f in files)  # three frames
    from PySide6.QtGui import QImage  # read back
    img = QImage(str(files[0]))  # first frame
    assert (img.width(), img.height()) == (p.view.width(), p.view.height())  # the viewport size


def test_robot_joint_trajectory_moves_the_cad_components(two_plates):  # joint between the two parts
    p = two_plates  # page
    p.ctx.project.model.robot_joints["j1"] = RobotJoint("j1", "Part-1", "Part-2", "revolute", xyz=(0.1, 0, 0), axis=(0, 0, 1), lower=-math.pi, upper=math.pi)  # 100 mm out, turns about z
    tl = p.motion_from_robot()  # default sweep: 0 -> upper -> lower -> 0 over 3 s
    assert tl is not None and tl.duration == pytest.approx(3.0)  # sweep
    end = tl.pose_at(1.0)["Part-2"]  # joint at its upper limit (pi)
    assert end["x"] == pytest.approx(100.0, abs=1e-6) and end["y"] == pytest.approx(0.0, abs=1e-6) and abs(abs(end["rz"]) - 180.0) < 1e-6  # origin 0.1 m out, turned half a turn
    p.motion_set_frame(10)  # t = 1 s at 10 fps
    from axiom.engines.features import bbox  # extent
    x0, _y0, _z0, x1, _y1, _z1 = bbox(p.motion_frame_placed["Part-2"])  # turned plate
    assert (x0 + x1) / 2 == pytest.approx(100.0, abs=1e-6)  # centred on the joint origin: a symmetric plate turned 180 degrees stays centred
    p.ctx.project.model.robot_joints.clear()  # no joints
    assert p.motion_from_robot() is None and "no joints" in p.reports[-1][1]  # clear message
