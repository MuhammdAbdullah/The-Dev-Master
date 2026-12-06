"""Motion study engine: keyframes, interference per frame, and the robot joint trajectory bridge, checked by hand."""  # module purpose

import math  # hand calculations

import pytest  # tests

pytest.importorskip("OCP")  # the kernel is optional

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # primitives
from OCP.gp import gp_Pnt  # point

from axiom.core.model import RobotJoint  # robot joint record
from axiom.engines import assembly as asm  # assemblies
from axiom.engines import features as ftr  # bbox
from axiom.engines import motion as mo  # engine under test
from axiom.engines.features import FeatureError  # errors


def box(x, y, z):  # box from the origin
    return BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), x, y, z).Shape()  # solid


@pytest.fixture  # block A fixed at the origin, block B 30 mm away, both 10 mm cubes
def two_blocks():
    a = asm.Assembly([asm.Component("A", "part"), asm.Component("B", "part", x=30.0)])  # two components
    local = {"A": box(10, 10, 10), "B": box(10, 10, 10)}  # shapes
    return a, local  # assembly and shapes


def test_interpolation_hold_linear_and_smooth():  # values between keyframes
    tl = mo.Timeline(fps=2.0)  # two frames per second
    tl.add(0.0, "B", x=30.0, rz=0.0)  # start
    tl.add(4.0, "B", x=10.0, rz=90.0)  # end
    assert tl.duration == 4.0 and tl.frame_count() == 9  # 0..4 s at 2 fps, both ends
    assert tl.pose_at(1.0)["B"] == pytest.approx({"x": 25.0, "rz": 22.5})  # a quarter of the way
    assert tl.pose_at(-1.0)["B"]["x"] == 30.0 and tl.pose_at(9.0)["B"]["x"] == 10.0  # hold outside
    tl.easing = "smooth"  # smoothstep
    assert tl.pose_at(1.0)["B"]["x"] == pytest.approx(30.0 - 20.0 * 0.15625)  # 3 f^2 - 2 f^3 at f = 0.25
    assert tl.pose_at(2.0)["B"]["x"] == pytest.approx(20.0)  # the middle is the middle
    with pytest.raises(FeatureError):  # typo
        tl.add(1.0, "B", q=1.0)  # bad channel
    assert mo.Timeline.from_dict(tl.to_dict()).to_dict() == tl.to_dict()  # saves and loads


def test_a_channel_set_only_in_one_keyframe_stays_at_that_value_and_other_components_stay_put(two_blocks):  # partial keyframes
    a, _local = two_blocks  # assembly
    tl = mo.Timeline()  # empty
    tl.add(0.0, "B", z=0.0)  # only z
    tl.add(2.0, "B", z=8.0)  # only z
    moved = tl.apply(a, 1.0)  # halfway
    assert moved.find("B").z == pytest.approx(4.0) and moved.find("B").x == 30.0 and moved.find("A").z == 0.0  # x untouched, A untouched
    assert a.find("B").z == 0.0  # the original is a copy


def test_interference_per_frame_matches_the_overlap_volume(two_blocks):  # B slides into A: overlap = (10 - x) * 100
    a, local = two_blocks  # blocks
    tl = mo.Timeline(fps=1.0)  # one frame per second
    tl.add(0.0, "B", x=30.0)  # start apart
    tl.add(3.0, "B", x=0.0)  # end on top of A
    res = mo.run_motion(a, local, tl, frames=7)  # t = 0, 0.5, ... 3: x = 30, 25, 20, 15, 10, 5, 0
    assert [r.index for r in res.rows] == list(range(7)) and res.clashing_frames == [5, 6]  # x = 5 and x = 0 overlap; x = 10 only touches
    assert res.rows[5].total_mm3 == pytest.approx(500.0, rel=1e-6) and res.rows[6].total_mm3 == pytest.approx(1000.0, rel=1e-6)  # (10 - 5) * 10 * 10 and 10 * 10 * 10
    assert res.rows[0].text == "clear" and "A/B" in res.rows[6].text and res.limits  # table text and limits
    seen = []  # progress
    mo.run_motion(a, local, tl, frames=3, on_frame=lambda i, t: seen.append(i))  # callback
    assert seen == [0, 1, 2]  # called per frame
    with pytest.raises(FeatureError):  # one component only
        mo.run_motion(asm.Assembly([asm.Component("A", "part")]), local, tl)  # nothing to clash


# ---- robot link -------------------------------------------------------------------------
def test_rpy_roundtrip_and_axis_angle():  # the angle maths behind the joint bridge
    for rpy in ((0.3, -0.5, 1.2), (-1.0, 0.2, -2.5), (0.0, 0.0, 0.0)):  # several poses
        assert mo.matrix_to_rpy(mo.rpy_to_matrix(*rpy)) == pytest.approx(rpy, abs=1e-9)  # round trip
    r = mo._axis_angle((0, 0, 1), math.pi / 2)  # 90 degrees about z
    assert [round(v, 9) for v in (r[0][0], r[0][1], r[1][0], r[1][1])] == [0.0, -1.0, 1.0, 0.0]  # x goes to y


def arm():  # base -> (revolute z, 0.1 m out) -> link1 -> (fixed, 0.2 m out) -> link2
    j1 = RobotJoint("j1", "base", "link1", "revolute", xyz=(0.1, 0, 0), axis=(0, 0, 1), lower=-math.pi, upper=math.pi)  # shoulder
    j2 = RobotJoint("j2", "link1", "link2", "fixed", xyz=(0.2, 0, 0))  # rigid forearm
    return {"j1": j1, "j2": j2}  # joints


def test_forward_kinematics_of_a_two_link_arm_by_hand():  # 90 degrees turns the forearm onto +y
    fr = mo.forward_kinematics(arm(), {"j1": math.pi / 2})  # shoulder at 90 degrees
    assert fr["link1"][1] == pytest.approx([0.1, 0.0, 0.0]) and fr["link2"][1] == pytest.approx([0.1, 0.2, 0.0], abs=1e-12)  # 0.1 + Rz(90) * (0.2, 0, 0)
    prism = {"s": RobotJoint("s", "base", "slider", "prismatic", axis=(1, 0, 0), lower=0, upper=0.3)}  # linear axis
    assert mo.forward_kinematics(prism, {"s": 0.25})["slider"][1] == pytest.approx([0.25, 0, 0])  # slid 0.25 m
    loop = {"a": RobotJoint("a", "x", "y"), "b": RobotJoint("b", "y", "x")}  # a loop has no base
    with pytest.raises(FeatureError):  # not a tree
        mo.forward_kinematics(loop, {})  # refused


def test_trajectory_becomes_keyframes_in_millimetres_and_degrees_and_the_cad_part_follows():  # joint 0 to 90 degrees in 1 s
    traj = {"j1": [(0.0, 0.0), (1.0, math.pi / 2)]}  # shoulder swing
    tl = mo.timeline_from_trajectory(arm(), {"link1": "Arm", "link2": "Hand"}, traj, step_s=0.5, fps=2.0)  # keyframes every 0.5 s
    assert tl.duration == 1.0 and [k.t for k in tl.keyframes] == [0.0, 0.5, 1.0]  # sampled
    end = tl.pose_at(1.0)  # final pose
    assert end["Hand"]["x"] == pytest.approx(100.0, abs=1e-9) and end["Hand"]["y"] == pytest.approx(200.0, abs=1e-9)  # metres to millimetres
    assert end["Hand"]["rz"] == pytest.approx(90.0, abs=1e-9) and end["Arm"]["x"] == pytest.approx(100.0)  # turned 90 degrees
    a = asm.Assembly([asm.Component("Arm", "part"), asm.Component("Hand", "part")])  # CAD components, modelled in their link frames
    local = {"Arm": box(20, 10, 5), "Hand": box(20, 10, 5)}  # same blocks
    placed = mo.placed_at(a, local, tl, 1.0)  # CAD at the end of the move
    x0, y0, _z0, x1, y1, _z1 = ftr.bbox(placed["Hand"])  # where the hand block is
    assert (x0, x1) == pytest.approx((190.0 - 100.0, 100.0), abs=1e-6) and (y0, y1) == pytest.approx((200.0, 220.0), abs=1e-6)  # 20 x 10 block turned 90 degrees about z, then moved to (100, 200)
    with pytest.raises(FeatureError):  # unknown joint
        mo.timeline_from_trajectory(arm(), {"link1": "Arm"}, {"nope": [(0, 0)]})  # typo


def test_limit_warnings_name_the_joint_and_the_first_bad_sample():  # trajectory beyond the model's limits
    warn = mo.limit_warnings(arm(), {"j1": [(0.0, 0.0), (1.0, 4.0)]})  # 4 rad is past pi
    assert len(warn) == 1 and "j1" in warn[0] and "t = 1" in warn[0]  # which joint, when
    assert mo.limit_warnings(arm(), {"j1": [(0.0, 0.0), (1.0, 3.0)]}) == []  # inside
