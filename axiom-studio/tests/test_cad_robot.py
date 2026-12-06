"""Tests for the CAD engine (OpenCASCADE backend in the cloud), URDF export and the ROS 2 package."""  # module purpose

import math  # hand calculations
import xml.etree.ElementTree as ET  # read URDF back

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.engines import cad  # CAD engine
from axiom.robotics import inertia, urdf  # robot tools
from axiom.workspaces.templates import load_robot_buggy  # RB-1 data

HAVE_CAD = bool(cad.backend_name())  # FreeCAD or OCP installed


def test_box_and_cylinder_inertia():  # textbook formulas
    ixx, _, _, iyy, _, izz = inertia.box_inertia(12.0, 1.0, 2.0, 3.0)  # m/12 = 1
    assert (ixx, iyy, izz) == (13.0, 10.0, 5.0)  # y²+z², x²+z², x²+y²
    side, *_, axial = inertia.cylinder_inertia(2.0, 1.0, 3.0)  # m=2, r=1, l=3
    assert axial == 1.0 and side == pytest.approx(2.0 * (3 + 9) / 12)  # mr²/2 and m(3r²+l²)/12


@pytest.mark.skipif(not HAVE_CAD, reason="no CAD kernel installed")  # needs OCP or FreeCAD
def test_chassis_build_and_mass(tmp_path):  # parametric chassis: volume, mass, inertia, files
    p = cad.ChassisParams()  # defaults
    res = cad.build_chassis(p, tmp_path)  # build
    hole = 3.14159265 * (p.hole_d / 2) ** 2 * p.thickness  # one hole volume
    expected = p.length * p.width * p.thickness - 2 * p.wheel_cut_length * p.wheel_cut_depth * p.thickness - 4 * hole  # plate minus cuts
    assert res.mass.volume_mm3 == pytest.approx(expected, rel=1e-3)  # matches hand calculation
    assert res.mass.mass_kg == pytest.approx(expected * 1240e-9, rel=1e-3)  # PLA density
    assert res.mass.com_mm[2] == pytest.approx(p.thickness / 2, abs=1e-6)  # centre of mass mid-thickness
    assert res.mass.inertia_kg_m2[0] > 0 and res.mass.inertia_kg_m2[5] > res.mass.inertia_kg_m2[0]  # plate spins hardest about z
    assert len(cad.read_stl(res.stl)) > 20  # mesh written and readable
    assert open(res.step, encoding="latin-1").read(20).startswith("ISO-10303-21")  # STEP written


@pytest.mark.skipif(not HAVE_CAD, reason="no CAD kernel installed")  # needs OCP or FreeCAD
def test_changing_a_dimension_changes_mass(tmp_path):  # parametric: thicker plate is heavier
    thin = cad.build_chassis(cad.ChassisParams(thickness=3), tmp_path / "a").mass.mass_kg  # 3 mm
    thick = cad.build_chassis(cad.ChassisParams(thickness=6), tmp_path / "b").mass.mass_kg  # 6 mm
    assert thick == pytest.approx(2 * thin, rel=1e-3)  # twice as heavy


def _plate_volume(p, fillet=0.0, chamfer=0.0):  # hand calculation of the chassis volume with fillet and chamfer
    hole = math.pi * (p.hole_d / 2) ** 2 * p.thickness  # one plain hole
    v = p.length * p.width * p.thickness - 2 * p.wheel_cut_length * p.wheel_cut_depth * p.thickness - 4 * hole  # plate minus cuts
    v -= 4 * (1 - math.pi / 4) * fillet ** 2 * p.thickness  # four rounded corners
    r = p.hole_d / 2  # hole radius
    v -= 4 * (math.pi * chamfer / 3 * ((r + chamfer) ** 2 + (r + chamfer) * r + r ** 2) - math.pi * r ** 2 * chamfer)  # four 45 degree lead-ins (frustum minus the hole)
    return v  # mm^3


@pytest.mark.skipif(not cad.backend_name(), reason="no CAD kernel installed")  # needs OCP or FreeCAD
def test_fillet_and_chamfer_default_backend(tmp_path):  # whichever backend build_chassis picks
    p = cad.ChassisParams(corner_fillet=6.0, hole_chamfer=0.8)  # both features on
    res = cad.build_chassis(p, tmp_path)  # build
    assert res.mass.volume_mm3 == pytest.approx(_plate_volume(p, 6.0, 0.8), rel=2e-3)  # matches hand calculation
    assert res.mass.volume_mm3 < cad.build_chassis(cad.ChassisParams(), tmp_path / "plain").mass.volume_mm3  # material was removed


def test_fillet_and_chamfer_opencascade_backend(tmp_path):  # OCP path directly, so it is tested even when FreeCAD is installed
    pytest.importorskip("OCP")  # needs the OpenCASCADE wheel
    p = cad.ChassisParams(corner_fillet=6.0, hole_chamfer=0.8)  # both features on
    (tmp_path / "o").mkdir()  # output folder
    res = cad._occt_chassis(p, tmp_path / "o")  # OCP backend
    assert res.mass.volume_mm3 == pytest.approx(_plate_volume(p, 6.0, 0.8), rel=2e-3)  # matches hand calculation
    plain = cad._occt_chassis(cad.ChassisParams(), tmp_path / "o").mass.volume_mm3  # no features
    assert plain == pytest.approx(_plate_volume(cad.ChassisParams()), rel=1e-3)  # defaults unchanged


def test_fillet_and_chamfer_limits():  # impossible sizes are rejected before a build
    from axiom.assistant.ops import chassis_problems  # geometry checks
    assert chassis_problems(cad.ChassisParams()) == []  # defaults fine
    assert chassis_problems(cad.ChassisParams(corner_fillet=6.0, hole_chamfer=0.8)) == []  # sensible values fine
    assert any("Corner fillet" in m for m in chassis_problems(cad.ChassisParams(corner_fillet=60.0)))  # bigger than half the plate
    assert any("wheel notch" in m for m in chassis_problems(cad.ChassisParams(corner_fillet=12.0)))  # meets the notch (40+25+12 > 75)
    assert any("Hole chamfer" in m for m in chassis_problems(cad.ChassisParams(hole_chamfer=5.0)))  # deeper than the 4 mm plate
    assert any("negative" in m for m in chassis_problems(cad.ChassisParams(corner_fillet=-1.0)))  # negative


def _hole_style_volume(p):  # hand calculation of the chassis volume for the Hole tool styles
    r = p.hole_d / 2  # hole radius
    v = _plate_volume(p)  # plain holes, no fillet or chamfer
    if p.hole_type == "counterbore":  # recess is a cylinder ring
        v -= 4 * math.pi * ((p.cbore_d / 2) ** 2 - r ** 2) * p.cbore_depth  # four recesses
    elif p.hole_type == "countersink":  # 90 degree cone: frustum minus the hole it replaces
        big = p.csink_d / 2  # radius at the top face
        h = big - r  # 45 degrees: depth equals radius growth
        v -= 4 * (math.pi * h / 3 * (big ** 2 + big * r + r ** 2) - math.pi * r ** 2 * h)  # four countersinks
    return v  # mm^3


@pytest.mark.skipif(not cad.backend_name(), reason="no CAD kernel installed")  # needs OCP or FreeCAD
@pytest.mark.parametrize("kind", ["counterbore", "countersink"])  # the two new Hole tool styles
def test_hole_tool_default_backend(tmp_path, kind):  # whichever backend build_chassis picks
    p = cad.ChassisParams(hole_type=kind)  # default sizes
    res = cad.build_chassis(p, tmp_path)  # build
    assert res.mass.volume_mm3 == pytest.approx(_hole_style_volume(p), rel=2e-3)  # matches hand calculation
    assert res.mass.volume_mm3 < _plate_volume(cad.ChassisParams())  # material was removed


@pytest.mark.parametrize("kind", ["counterbore", "countersink"])  # the two new Hole tool styles
def test_hole_tool_opencascade_backend(tmp_path, kind):  # OCP path directly, so it is tested even when FreeCAD is installed
    pytest.importorskip("OCP")  # needs the OpenCASCADE wheel
    p = cad.ChassisParams(hole_type=kind)  # default sizes
    res = cad._occt_chassis(p, tmp_path)  # OCP backend
    assert res.mass.volume_mm3 == pytest.approx(_hole_style_volume(p), rel=2e-3)  # matches hand calculation


def test_hole_tool_limits():  # impossible hole styles are rejected before a build
    from axiom.assistant.ops import chassis_problems  # geometry checks
    assert chassis_problems(cad.ChassisParams(hole_type="counterbore")) == []  # defaults fine
    assert chassis_problems(cad.ChassisParams(hole_type="countersink")) == []  # defaults fine
    assert any("hole_type" in m for m in chassis_problems(cad.ChassisParams(hole_type="tapped")))  # unknown style
    assert any("Counterbore" in m for m in chassis_problems(cad.ChassisParams(hole_type="counterbore", cbore_d=3.0)))  # narrower than the hole
    assert any("Counterbore" in m for m in chassis_problems(cad.ChassisParams(hole_type="counterbore", cbore_depth=4.0)))  # as deep as the plate
    assert any("Countersink" in m for m in chassis_problems(cad.ChassisParams(hole_type="countersink", csink_d=3.0)))  # narrower than the hole
    assert any("Countersink" in m for m in chassis_problems(cad.ChassisParams(hole_type="countersink", csink_d=40.0)))  # reaches the next hole


def test_urdf_from_template_is_valid(tmp_path):  # URDF has every link and joint and passes check_urdf
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # template robot
    assert urdf.tree_problems(p.model) == []  # Axiom's own checks
    text = urdf.build_urdf(p.model)  # URDF text
    root = ET.fromstring(text.split("\n", 1)[1])  # parse it (skip declaration)
    assert {l.get("name") for l in root.findall("link")} >= {"base_link", "left_wheel", "right_wheel", "caster"}  # links
    assert root.find("joint[@name='left_wheel_joint']").get("type") == "continuous"  # wheel joint
    plugin = root.find("gazebo/plugin[@name='gz::sim::systems::DiffDrive']")  # diff drive
    assert plugin.find("wheel_separation").text == "0.12"  # 2 x 60 mm
    pkg = urdf.export_ros2_package(p.model, tmp_path / "ros")  # ROS 2 package
    ok, msg = urdf.check_urdf(pkg / "urdf" / "rb1.urdf")  # urdfdom check if installed
    assert ok, msg  # valid
    assert (pkg / "launch" / "gazebo.launch.py").exists() and (pkg / "package.xml").exists()  # package files


def test_tree_problems_found(tmp_path):  # broken robots are reported, not exported silently
    p = Project.create(tmp_path / "x", "X")  # project
    load_robot_buggy(p)  # template
    del p.model.robot_joints["caster_joint"]  # detach the caster
    p.model.robot_links["left_wheel"].mass_kg = 0  # massless wheel
    problems = urdf.tree_problems(p.model)  # check
    assert any("caster" in x for x in problems) and any("left_wheel" in x for x in problems)  # both found
