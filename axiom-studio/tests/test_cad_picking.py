"""3D picking: topology numbering, picks stored in features, hand-checked volumes."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from axiom.engines import features as ftr  # features
from axiom.engines import picking as pk  # picking
from axiom.engines.sketch import Sketch  # sketches


def box_features(w=20.0, d=30.0, h=10.0) -> list:  # a w x d x h block from a rectangle
    s = Sketch("S")  # sketch
    s.add("rect", 0, 0, w, d)  # rectangle
    return [ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": h})]  # one feature


def vertical_edges(topo):  # edges along z
    return [e for e in topo.edges if e.direction and abs(abs(e.direction[2]) - 1) < 1e-9]  # list


def face_facing(topo, axis, sign):  # planar face whose outward normal is +-axis
    return next(f for f in topo.faces if f.normal and sign * f.normal[axis] > 0.9)  # face


def test_topology_counts_and_info():  # a box has 6 faces, 12 edges, exact sizes
    topo = pk.Topology(ftr.build(box_features()))  # numbering
    assert len(topo.faces) == 6 and len(topo.edges) == 12  # box
    assert sorted(round(f.area, 6) for f in topo.faces) == sorted([600, 600, 200, 200, 300, 300])  # 20x30, 20x10, 30x10
    assert sorted(round(e.length, 6) for e in topo.edges) == sorted([20] * 4 + [30] * 4 + [10] * 4)  # edge lengths
    assert face_facing(topo, 2, 1).centre[2] == pytest.approx(10.0)  # top
    assert face_facing(topo, 2, -1).centre[2] == pytest.approx(0.0)  # bottom


def test_tessellation_maps_triangles_to_faces():  # the area of the triangles of each face equals the face area
    mesh = pk.tessellate(ftr.build(box_features()))  # triangles
    assert len(mesh.triangles) == len(mesh.tri_face)  # one face per triangle
    area = {}  # per face
    for (a, b, c), f in zip(mesh.triangles, mesh.tri_face):  # each
        u = [b[i] - a[i] for i in range(3)]  # edge
        v = [c[i] - a[i] for i in range(3)]  # edge
        cr = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])  # cross
        area[f] = area.get(f, 0.0) + 0.5 * math.sqrt(sum(x * x for x in cr))  # triangle area
        n = mesh.topology.faces[f].normal  # outward
        assert sum(cr[i] * n[i] for i in range(3)) > 0  # winding points out of the solid
    for f in mesh.topology.faces:  # compare
        assert area[f.index] == pytest.approx(f.area, rel=1e-6)  # same area
    assert len(mesh.edge_lines) == 12  # every edge has a polyline


def test_fillet_two_picked_edges_removes_hand_calculated_volume():  # 2 * (1 - pi/4) * r^2 * L
    feats = box_features()  # 20 x 30 x 10
    shape = ftr.build(feats)  # part
    v0 = ftr.volume(shape)  # 6000
    topo = pk.Topology(shape)  # numbering
    vert = vertical_edges(topo)  # the four 10 mm vertical edges
    picks = [topo.descriptor("edge", vert[0].index), topo.descriptor("edge", vert[2].index)]  # two of them
    r = 2.0  # radius
    feats.append(ftr.Feature("fillet", "Fillet 1", {"size": r, "edges": "picked", "picked": picks}))  # picked fillet
    out = ftr.build(feats)  # after
    assert v0 - ftr.volume(out) == pytest.approx(2 * (1 - math.pi / 4) * r * r * 10.0, rel=1e-6)  # exact
    assert len(pk.Topology(out).faces) == 8  # two new cylindrical faces


def test_chamfer_one_picked_edge_volume():  # 0.5 * c^2 * L
    feats = box_features()  # block
    topo = pk.Topology(ftr.build(feats))  # numbering
    e = next(e for e in topo.edges if e.length == pytest.approx(30) and e.centre[2] > 9.9 and e.centre[0] < 0.1)  # top edge on x = 0
    feats.append(ftr.Feature("chamfer", "Chamfer 1", {"size": 3.0, "edges": "picked", "picked": [topo.descriptor("edge", e.index)]}))  # one edge
    assert ftr.volume(ftr.build(feats)) == pytest.approx(6000 - 0.5 * 9 * 30, rel=1e-6)  # exact


def test_shell_with_picked_open_face():  # open the +x side instead of the top
    feats = box_features()  # block
    topo = pk.Topology(ftr.build(feats))  # numbering
    side = face_facing(topo, 0, 1)  # +x face
    feats.append(ftr.Feature("shell", "Shell 1", {"thickness": 2.0, "open": "picked", "picked": [topo.descriptor("face", side.index)]}))  # shell
    shape = ftr.build(feats)  # hollow part
    assert ftr.volume(shape) == pytest.approx(6000 - (20 - 2) * (30 - 4) * (10 - 4), rel=1e-6)  # cavity is open towards +x
    rim = [f for f in pk.Topology(shape).faces if f.normal and f.normal[0] > 0.9 and f.centre[0] > 19.9]  # what is left of the +x side
    assert [round(f.area, 6) for f in rim] == [30 * 10 - 26 * 6]  # only a rim around the opening


def test_hole_on_picked_side_face():  # drill into the +x face; volume removed = pi r^2 depth
    feats = box_features()  # block
    topo = pk.Topology(ftr.build(feats))  # numbering
    side = face_facing(topo, 0, 1)  # +x face
    feats.append(ftr.Feature("hole", "Hole 1", {"x": 15.0, "y": 5.0, "d": 4.0, "depth": 8.0, "face": "picked", "picked": [topo.descriptor("face", side.index)]}))  # blind hole
    shape = ftr.build(feats)  # part
    assert ftr.volume(shape) == pytest.approx(6000 - math.pi * 4 * 8.0, rel=1e-4)  # exact
    cyl = next(f for f in pk.Topology(shape).faces if f.type == "cylinder")  # the hole wall
    assert abs(cyl.axis[0]) == pytest.approx(1.0, abs=1e-9)  # along x
    assert cyl.radius == pytest.approx(2.0)  # r
    assert cyl.centre[0] == pytest.approx(16.0, abs=1e-6)  # wall centre is half the depth in from x = 20
    assert cyl.centre[1] == pytest.approx(15.0, abs=1e-6) and cyl.centre[2] == pytest.approx(5.0, abs=1e-6)  # local x = world y, local y = world z


def test_hole_on_picked_top_face_matches_world_xy():  # x, y equal world x, y on a horizontal face
    feats = box_features()  # block
    topo = pk.Topology(ftr.build(feats))  # numbering
    top = face_facing(topo, 2, 1)  # top
    feats.append(ftr.Feature("hole", "Hole 1", {"x": 7.0, "y": 11.0, "d": 3.0, "face": "picked", "picked": [topo.descriptor("face", top.index)]}))  # through
    cyl = next(f for f in pk.Topology(ftr.build(feats)).faces if f.type == "cylinder")  # wall
    assert cyl.centre[0] == pytest.approx(7.0, abs=1e-6) and cyl.centre[1] == pytest.approx(11.0, abs=1e-6)  # world position


def test_picks_survive_dimension_change_and_missing_pick_errors():  # robustness
    topo = pk.Topology(ftr.build(box_features()))  # 20 x 30 x 10
    target = next(e for e in vertical_edges(topo) if e.centre[0] > 19.9 and e.centre[1] > 29.9)  # the far corner
    desc = topo.descriptor("edge", target.index)  # stored
    wide = pk.Topology(ftr.build(box_features(w=26.0, d=34.0)))  # the box got bigger
    assert wide.edges[wide.resolve(desc)].centre == pytest.approx((26.0, 34.0, 5.0), abs=1e-6)  # the same corner
    tall = pk.Topology(ftr.build(box_features(h=14.0)))  # taller
    assert tall.edges[tall.resolve(desc)].length == pytest.approx(14.0)  # same edge, longer
    s = Sketch("S")  # a cylinder has no straight vertical edge at that place
    s.add("circle", 0, 0, 5)  # circle
    with pytest.raises(ftr.FeatureError):  # edge gone
        pk.Topology(ftr.build([ftr.Feature("extrude", "E", {"sketch": s.to_dict(), "depth": 10.0})])).resolve(dict(desc, index=None))  # a cylinder's seam is a line but far away and unlike the pick


def test_stale_index_hint_still_resolves_by_geometry():  # numbering changed, geometry did not
    topo = pk.Topology(ftr.build(box_features()))  # numbering
    assert topo.resolve(dict(topo.descriptor("edge", 3), index=7)) == 3  # found by geometry


def test_old_rule_features_and_json_round_trip():  # backward compatibility
    feats = box_features()  # block
    feats.append(ftr.Feature("fillet", "Fillet 1", {"size": 2.0, "edges": "vertical"}))  # rule based, no picked key
    assert ftr.volume(ftr.build(feats)) == pytest.approx(6000 - 4 * (1 - math.pi / 4) * 4 * 10, rel=1e-6)  # four edges
    f = ftr.Feature("fillet", "F", {"size": 1, "edges": "picked", "picked": [{"kind": "edge", "c": [0, 0, 0]}]})  # picked
    assert ftr.Feature.from_dict(f.to_dict()).p["picked"] == [{"kind": "edge", "c": [0, 0, 0]}]  # plain json data


def test_picked_rule_without_picks_is_a_clear_error():  # nothing selected
    feats = box_features() + [ftr.Feature("fillet", "Fillet 1", {"size": 1.0, "edges": "picked"})]  # no list
    with pytest.raises(ftr.FeatureError, match="picked"):  # message
        ftr.build(feats)  # fails


def test_measure_distance_and_angle():  # hand checks on the block
    topo = pk.Topology(ftr.build(box_features()))  # 20 x 30 x 10
    top, bottom = face_facing(topo, 2, 1), face_facing(topo, 2, -1)  # z = 10 and 0
    right, left = face_facing(topo, 0, 1), face_facing(topo, 0, -1)  # x = 20 and 0
    assert pk.distance(topo.face_shapes[top.index], topo.face_shapes[bottom.index]).value == pytest.approx(10.0)  # thickness
    assert pk.distance(topo.face_shapes[right.index], topo.face_shapes[left.index]).value == pytest.approx(20.0)  # width
    assert pk.angle_faces(topo, top.index, topo, right.index).value == pytest.approx(90.0)  # corner
    assert pk.angle_faces(topo, top.index, topo, bottom.index).value == pytest.approx(180.0)  # opposite normals
    assert pk.distance_points((0, 0, 0), (3, 4, 12)).value == pytest.approx(13.0)  # 3-4-12-13
