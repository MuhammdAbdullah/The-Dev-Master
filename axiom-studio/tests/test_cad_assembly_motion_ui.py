"""Mechanical CAD workspace: geometric mates, joints with the drive slider, explode steps, patterns, mirror, replace, sub-assemblies and lightweight mode, end to end and headless."""  # module purpose

import pytest  # test framework

pytest.importorskip("OCP")  # the kernel is optional

from axiom.engines import assembly as asm  # engine
from axiom.engines import assembly_mates as am  # solver
from axiom.engines import features as ftr  # shapes
from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch


def two(page):  # a plate (40 x 30 x 10, x -20..20, y -15..15) inserted twice
    plate(page)  # part
    assert page.add_component("Part (features)")  # Part-1
    assert page.add_component("Part (features)", x=3, y=2, z=40)  # Part-2, floating above


def test_rule_mate_stacks_the_plates_and_reports_freedom(page):
    two(page)  # two plates
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom", value=2.0)  # 2 mm gap
    assert page.assembly.find("Part-2").z == pytest.approx(12.0, abs=1e-6)  # 10 mm plate + 2 mm gap
    assert (page.assembly.find("Part-2").x, page.assembly.find("Part-2").y) == pytest.approx((3.0, 2.0))  # slides freely
    assert page.assembly_report.dof == 3  # x, y, spin about z
    assert page.measure_clearance("Part-1", "Part-2").distance_mm == pytest.approx(2.0, abs=1e-6)  # gap measured by the kernel
    saved = asm.load_assembly(page.ctx.project.path("cad/assembly.json"))  # file
    assert saved.mates[0].kind == "coincident" and saved.mates[0].value == 2.0 and saved.mates[0].state is None  # saved with its settings


def test_conflicting_mate_is_refused_and_undone(page):
    two(page)  # two plates
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom", value=0.0)  # on top
    assert not page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom", value=5.0)  # contradicts the first
    assert len(page.assembly.mates) == 1 and page.assembly.find("Part-2").z == pytest.approx(10.0, abs=1e-6)  # nothing kept
    assert any("Conflicting mates" in m and "mate 2" in m for _l, m in page.reports)  # explained in Problems
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom", value=0.0)  # same again: redundant but fine
    assert any("removes no freedom" in m for _l, m in page.reports)  # warned


def test_mate_from_picked_faces(page):
    from tests.test_cad_picking_ui import click  # noqa: F401  viewport clicks
    two(page)  # two plates
    page.view.resize(700, 560)  # room to click
    page.view.set_view("View", -30.0, 30.0)  # see the tops
    topo1 = am.topology_of(page._asm_local["Part-1"])  # numbering of the first plate
    top1 = next(f.index for f in topo1.faces if f.normal == pytest.approx((0, 0, 1)))  # its top
    topo2 = am.topology_of(page._asm_local["Part-2"])  # numbering of the second
    bottom2 = next(f.index for f in topo2.faces if f.normal == pytest.approx((0, 0, -1)))  # its bottom
    from axiom.engines.picking import Pick  # a click result
    page.view.selection = [Pick("Part-1", "face", top1), Pick("Part-2", "face", bottom2)]  # as if clicked
    assert page.add_mate_from_picks("coincident")  # mate
    assert page.assembly.find("Part-2").z == pytest.approx(10.0, abs=1e-6)  # on top
    assert page.assembly.mates[0].ref_a["kind"] == "face" and "desc" in page.assembly.mates[0].ref_a  # stored as a pick descriptor
    page.view.selection = []  # nothing picked
    assert not page.add_mate_from_picks("coincident")  # needs two picks


def test_hinge_drive_slider_and_sweep(page):
    two(page)  # two plates
    page.assembly.find("Part-2").x, page.assembly.find("Part-2").y, page.assembly.find("Part-2").z = 0.0, 0.0, 10.0  # on top, same outline
    ax = am.datum_ref("axis", (0, 0, 0), (0, 0, 1))  # both plates are centred on the z axis
    assert page.add_geo_mate("hinge", "Part-1", "Part-2", ax, ax, name="Hinge1", lo=0.0, hi=90.0)  # a vertical hinge
    assert [j.name for j in page.joints()] == ["Hinge1"]  # listed
    page.motion_panel_tool()  # show the panel
    assert page.joint_combo.currentText() == "Hinge1"  # chosen
    assert (page.joint_slider.minimum(), page.joint_slider.maximum()) == (0, 900)  # limits in tenths of a degree
    page.joint_slider.setValue(300)  # drag to 30 degrees
    assert page.assembly.find("Part-2").rz == pytest.approx(30.0, abs=1e-4)  # the plate turned 30 degrees about z
    assert page.joint_label.text().startswith("30.0")  # value shown
    assert page.drive_joint("Hinge1", 200.0) == 90.0  # limit stops it at 90
    res = page.sweep_motion("Hinge1", 0.0, 90.0, 9, ignore=[("Part-1", "Part-2")])  # the plates only touch
    assert res.first_collision is None and len(res.samples) == 10  # no clash
    assert page.assembly.find("Part-2").rz == pytest.approx(90.0, abs=1e-4)  # sweep leaves the assembly as it was


def test_explode_steps_slider_saved(page):
    two(page)  # two plates
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom")  # stacked
    assert page.add_explode_step("Lift", ["Part-2"], (0, 0, 1), 25.0)  # up 25 mm
    assert not page.add_explode_step("Bad", ["Nope"], (0, 0, 1), 5.0)  # unknown component refused
    page.motion_panel_tool()  # show the panel
    assert page.explode_slider.maximum() == 100  # one step = 100 hundredths
    page.explode_slider.setValue(50)  # halfway
    assert page.explode_progress == pytest.approx(0.5)  # progress
    body = page.view.bodies[-1]  # Part-2 is drawn last
    assert asm.load_assembly(page.ctx.project.path("cad/assembly.json")).explode_steps[0].distance == 25.0  # saved with the assembly
    assert page.assembly.find("Part-2").z == pytest.approx(10.0, abs=1e-6)  # the model itself does not move
    assert body is not None  # drawn


def test_patterns_mirror_replace_and_removal(page):
    plate(page)  # plate
    assert page.add_component("Part (features)")  # Part-1
    assert page.add_linear_pattern("Part-1", 3, 50.0, 0.0, 0.0)  # three plates 50 mm apart
    assert [round(c.x, 6) for c in page.assembly.components] == [0.0, 50.0, 100.0]  # 0, 50, 100
    assert len(page.view.bodies) == 3  # all drawn
    assert page.mirror_component("Part-1", "yz", 0.0)  # mirror image
    mirror = page.assembly.components[-1]  # it
    assert mirror.mirror_of == "Part-1" and ftr.bbox(page._asm_placed[mirror.name]) == pytest.approx((-20, -15, 0, 20, 15, 10), abs=1e-6)  # symmetric plate maps onto itself
    assert page.remove_component("Part-1")  # remove the seed
    assert page.assembly.components == [] and page.assembly.patterns == []  # members, mirror and pattern went with it


def test_sub_assembly_insert_and_cycle_refused(page):
    two(page)  # two plates
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom")  # stacked: 20 mm tall
    assert page.save_as_sub_assembly("stack")  # file
    page.assembly.components.clear()  # new empty top assembly
    page.assembly.mates.clear()  # no mates
    assert page.insert_sub_assembly("cad/stack.asm.json", 100.0, 0.0, 0.0)  # use it as one component
    comp = page.assembly.components[0]  # the sub-assembly component
    assert comp.source == "assembly:cad/stack.asm.json"  # source key
    x0, y0, z0, x1, y1, z1 = ftr.bbox(page._asm_placed[comp.name])  # its extent
    assert (round(z0, 6), round(z1, 6)) == (0.0, 20.0) and round(x0, 6) == 80.0  # two 10 mm plates, moved 100 mm: x -20..20 becomes 80..120
    assert not page.insert_sub_assembly("cad/assembly.json")  # the file of this very assembly: cycle
    assert any("Assembly cycle" in m for _l, m in page.reports)  # explained


def test_lightweight_boxes_and_cost_numbers(page):
    two(page)  # two plates
    assert page.add_rule_mate("coincident", "Part-1", "Part-2", "top", "bottom")  # stacked
    stats = page._asm_cache.stats  # numbers of the last draw
    assert stats.meshes_built + stats.meshes_reused == 2 and stats.triangles == 24  # two boxes, 12 triangles each
    page.move_component("Part-2", x=5.0)  # moves nothing mated in x
    assert page._asm_cache.stats.meshes_reused >= 1  # the untouched plate keeps its mesh
    assert page.set_lightweight(True, ["Part-2"])  # one plate as a box
    assert page._asm_cache.stats.meshes_deferred == 1 and "lightweight boxes" in page.assembly_cost_text()  # shown
    assert page.assembly.find("Part-2").lightweight and not page.assembly.find("Part-1").lightweight  # per component
    assert page.set_lightweight(False)  # all resolved
    assert page._asm_cache.stats.meshes_deferred == 0  # real meshes again
