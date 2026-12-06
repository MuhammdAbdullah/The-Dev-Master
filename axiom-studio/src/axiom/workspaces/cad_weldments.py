"""Weldments part of the Mechanical CAD workspace: ribbon tab 'Weldments' (Structural member, Trim/extend, End cap, Gusset, Fillet bead, Cut list). Mixed into the CAD workspace; profiles, trimming, caps, gussets, welds and the cut list live in engines/weldments.py. The structure is saved in cad/weldment.json; the cut list is written to cad/cut_list.csv on every change and is listed in the BOM."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtWidgets import QTreeWidgetItem  # tree rows

from ..engines import cad  # STL writing and reading
from ..engines import features as ftr  # error type
from ..engines import weldments as wdm  # weldment engine
from .cad_forms import FormMixin  # dialogs


class WeldmentsMixin(FormMixin):  # methods added to the CAD workspace
    # ---- state -----------------------------------------------------------------------------
    def _init_weldments(self) -> None:  # load the saved weldment
        self.weldment: wdm.Weldment | None = None  # the structure
        self.wd_built: wdm.BuiltWeldment | None = None  # its solids
        self.wd_warnings: list[str] = []  # advice from the last build
        try:  # a broken file must not stop the workspace
            self.weldment = wdm.load(self._wd_file())  # saved structure
            if self.weldment is not None and self._ocp_ok():  # build it
                self.wd_built = wdm.build(self.weldment)  # solids
        except (ftr.FeatureError, ValueError, KeyError, TypeError) as exc:  # unreadable or invalid
            self.weldment, self.wd_built = None, None  # drop it
            self.ctx.log(f"Weldment not loaded: {exc}")  # say so

    def _wd_file(self):  # where the structure is saved
        return self.ctx.project.path("cad/weldment.json")  # path

    def _wd_fail(self, name: str, exc: Exception) -> bool:  # show a message in the Problems tab
        self.ctx.report("Error", f"Weldment: {name}: {exc}", "cad")  # message
        return False  # refused

    def _wd_copy(self) -> wdm.Weldment:  # edit a copy, so a refused change leaves the structure alone
        return wdm.Weldment.from_dict(self.weldment.to_dict()) if self.weldment else wdm.Weldment()  # copy

    def _wd_commit(self, new: wdm.Weldment, what: str) -> bool:  # build, then keep, save and show
        if not self._ocp_ok():  # kernel missing
            self.ctx.report("Warning", "Weldments need the OpenCASCADE kernel (pip install cadquery-ocp); the installer includes it.", "cad")  # explain
            return False  # stop
        try:  # build
            built = wdm.build(new)  # solids
        except (ftr.FeatureError, ValueError) as exc:  # refused
            return self._wd_fail(what, exc)  # message
        self.weldment, self.wd_built, self.wd_warnings = new, built, list(built.warnings)  # keep
        wdm.save(self._wd_file(), new)  # cad/weldment.json
        out = self.ctx.project.path("cad")  # folder
        out.mkdir(parents=True, exist_ok=True)  # make it
        rows = wdm.write_cut_list(out / "cut_list.csv", new, built)  # CSV for the shop and the BOM
        if built.shape is not None:  # something to show
            cad.occt_write_stl(built.shape, out / "weldment.stl")  # mesh for the viewport
            cad.occt_write_step(built.shape, out / "weldment.step")  # STEP for other tools
        for w in self.wd_warnings:  # advice
            self.ctx.report("Warning", f"Weldment: {w}", "cad")  # show
        self.ctx.log(f"Weldment: {what}. {self.wd_summary(rows)}")  # numbers
        self.ctx.project.dirty = True  # unsaved change
        self._redraw()  # picture
        self._refresh_tree()  # tree
        return True  # done

    def wd_summary(self, rows: list | None = None) -> str:  # key numbers, with the limits
        if self.weldment is None or not self.weldment.members:  # none
            return "No weldment."  # text
        rows = rows if rows is not None else wdm.cut_list(self.weldment, self.wd_built)  # cut list
        mass = sum(r.total_mass for r in rows)  # kg
        stock = sum(r.total_length for r in rows)  # mm
        weld = wdm.weld_summary(self.weldment.welds, self.wd_built.welds if self.wd_built else None)  # welds (measured on the drawn beads where there are any)
        text = f"{len(self.weldment.members)} members{f' and {len(self.weldment.bends)} bends' if self.weldment.bends else ''} in {len(rows)} cut lengths, {stock / 1000:.3f} m of stock, about {mass:.2f} kg"  # numbers
        if weld["count"]:  # welds
            text += f"; {weld['count']} fillet welds, {weld['length']:.0f} mm, {weld['volume']:.0f} mm3 = {weld['mass'] * 1000:.1f} g of weld metal ({weld['drawn']} drawn as solids)"  # more
        return text + ". Profiles use catalogue corner radii (areas within 0.5 % of the printed tables); check mass against your supplier's table."  # honest

    def _wd_need(self, name: str) -> bool:  # most tools need members first
        if self.weldment is None or not self.weldment.members:  # none
            self.ctx.report("Warning", f"Weldment: {name}: add a Structural member first (draw lines in a sketch, then pick a profile).", "cad")  # explain
            return False  # stop
        return True  # fine

    def _wd_members(self) -> list[str]:  # member names
        return [m.name for m in self.weldment.members] if self.weldment else []  # names

    # ---- ribbon actions ----------------------------------------------------------------------
    def wd_structural_member(self) -> bool:  # ribbon Weldments > Structural member
        if not self._ocp_ok():  # kernel missing
            self.ctx.report("Warning", "Weldments need the OpenCASCADE kernel (pip install cadquery-ocp); the installer includes it.", "cad")  # explain
            return False  # stop
        sketches = [s.name for s in self.sketches]  # lines to follow
        values = self._ask_form("Structural member", [("profile", "Profile", "choice", "SHS 40x40x3", wdm.profile_names()), ("sketch", "Follow the lines of sketch", "choice", sketches[0] if sketches else "(none)", ["(none)"] + sketches),
                                                      ("path", "or a 3D path: x,y,z; x,y,z; ... (mm)", "text", ""), ("bend", "Bend radius at the path corners (0 = sharp corners, mitred)", "mm", 0.0, ()), ("roll", "Roll about the axis", "deg", 0.0, ()), ("justify", "Axis lies on", "choice", "center", ("center", "top", "bottom", "left", "right")),
                                                      ("material", "Material", "choice", "Mild steel S235", tuple(wdm.MATERIALS))], wdm.LIMITS)  # dialog
        if not values:  # cancelled
            return False  # nothing
        points = None  # 3D path
        if values["path"].strip():  # typed path
            try:  # parse it
                points = [tuple(float(v) for v in chunk.split(",")) for chunk in values["path"].split(";") if chunk.strip()]  # points
                if any(len(p) != 3 for p in points):  # wrong shape
                    raise ValueError("each point needs x, y, z")  # message
            except ValueError as exc:  # bad text
                return self._wd_fail("Structural member", ftr.FeatureError(f"cannot read the path ({exc}). Use x,y,z; x,y,z; ..."))  # message
        sketch = None if values["sketch"] == "(none)" else values["sketch"]  # chosen sketch
        return self.add_wd_members(values["profile"], sketch, points, values["roll"], values["justify"], values["material"], values.get("bend", 0.0))  # add

    def add_wd_members(self, profile: str, sketch_name: str | None = None, points: list | None = None, roll: float = 0.0, justify: str = "center", material: str = "Mild steel S235", bend_radius: float = 0.0) -> bool:  # members along the lines of a sketch or along a 3D path (with arcs at the corners when bend_radius > 0)
        new = self._wd_copy()  # copy
        try:  # build the records
            if points:  # 3D path
                wdm.members_from_points(new, points, profile, roll, justify, material, bend_radius)  # one per segment, arcs between them
            else:  # sketch lines
                sketch = next((s for s in self.sketches if s.name == sketch_name), None)  # find it
                if sketch is None:  # unknown
                    return self._wd_fail("Structural member", ftr.FeatureError("choose a sketch with lines, or type a 3D path."))  # message
                wdm.members_from_sketch(new, sketch, profile, roll, justify, material)  # one per line
        except ftr.FeatureError as exc:  # refused
            return self._wd_fail("Structural member", exc)  # message
        return self._wd_commit(new, f"{profile} members added")  # build and show

    def wd_trim_extend(self) -> bool:  # ribbon Weldments > Trim/extend
        if not self._wd_need("Trim/extend"):  # members first
            return False  # stop
        names = self._wd_members()  # names
        values = self._ask_form("Trim/extend", [("member", "Member to change", "choice", names[0], names), ("end", "End", "choice", "end", ("start", "end")), ("target", "Reach the axis of", "choice", names[-1], names),
                                                ("corner", "Corners", "choice", self.weldment.corner, ("mitre", "butt")),
                                                ("priority", "Where 3 or more members meet: order they run through (names, comma separated; later ones are trimmed by all earlier ones)", "text", ", ".join(self.weldment.priority))], "The end moves along its own axis until it meets the axis of the other member; joints are then trimmed again.")  # dialog
        if values and values.get("priority", "").strip() != ", ".join(self.weldment.priority):  # a new order was typed
            if not self.set_wd_priority([n.strip() for n in values["priority"].split(",") if n.strip()]):  # refused
                return False  # stop
        return bool(values) and self.trim_extend_wd(values["member"], 1 if values["end"] == "end" else 0, values["target"], values["corner"])  # apply

    def set_wd_priority(self, names: list[str]) -> bool:  # order in which members run through a corner of three or more
        if not self._wd_need("Run-through order"):  # members first
            return False  # stop
        new = self._wd_copy()  # copy
        try:  # names must exist
            for n in names:  # each
                new.member(n)  # exists?
        except ftr.FeatureError as exc:  # unknown
            return self._wd_fail("Run-through order", exc)  # message
        new.priority = list(names)  # set
        return self._wd_commit(new, f"run-through order {', '.join(names) or '(creation order)'}")  # build

    def trim_extend_wd(self, member: str, end: int, target: str, corner: str | None = None) -> bool:  # move an end to another member's axis
        if not self._wd_need("Trim/extend"):  # members first
            return False  # stop
        new = self._wd_copy()  # copy
        try:  # refuse nonsense
            moved = wdm.trim_extend(new, member, end, target)  # move
        except ftr.FeatureError as exc:  # refused
            return self._wd_fail("Trim/extend", exc)  # message
        if corner in ("mitre", "butt"):  # corner style
            new.corner = corner  # set
        return self._wd_commit(new, f"{member} {'extended' if moved >= 0 else 'trimmed'} by {abs(moved):.2f} mm to {target}")  # build

    def wd_end_cap(self) -> bool:  # ribbon Weldments > End cap
        if not self._wd_need("End cap"):  # members first
            return False  # stop
        names = self._wd_members()  # names
        values = self._ask_form("End cap", [("member", "Member", "choice", names[0], names), ("end", "End", "choice", "end", ("start", "end")), ("thickness", "Plate thickness", "mm", 6.0, ())])  # dialog
        return bool(values) and self.add_wd_cap(values["member"], 1 if values["end"] == "end" else 0, values["thickness"])  # add

    def add_wd_cap(self, member: str, end: int, thickness: float) -> bool:  # plate on the end of a member
        if not self._wd_need("End cap"):  # members first
            return False  # stop
        new = self._wd_copy()  # copy
        try:  # check names
            new.member(member)  # exists?
        except ftr.FeatureError as exc:  # unknown
            return self._wd_fail("End cap", exc)  # message
        new.caps = [c for c in new.caps if not (c.member == member and c.end == end)] + [wdm.EndCap(member, int(end), float(thickness))]  # one per end
        return self._wd_commit(new, f"end cap {thickness:g} mm on {member}")  # build

    def wd_gusset(self) -> bool:  # ribbon Weldments > Gusset
        if not self._wd_need("Gusset"):  # members first
            return False  # stop
        names = self._wd_members()  # names
        values = self._ask_form("Gusset", [("a", "First member", "choice", names[0], names), ("b", "Second member", "choice", names[-1], names), ("leg_a", "Leg along the first", "mm", 60.0, ()), ("leg_b", "Leg along the second", "mm", 60.0, ()), ("thickness", "Plate thickness", "mm", 6.0, ())],
                                "The two members must meet at an end. The plate lies on the outside of both.")  # dialog
        return bool(values) and self.add_wd_gusset(values["a"], values["b"], values["leg_a"], values["leg_b"], values["thickness"])  # add

    def add_wd_gusset(self, a: str, b: str, leg_a: float, leg_b: float, thickness: float) -> bool:  # triangle plate across a corner
        if not self._wd_need("Gusset"):  # members first
            return False  # stop
        new = self._wd_copy()  # copy
        new.gussets.append(wdm.Gusset(a, b, float(leg_a), float(leg_b), float(thickness)))  # add
        return self._wd_commit(new, f"gusset {leg_a:g} x {leg_b:g} x {thickness:g} mm between {a} and {b}")  # build

    def wd_fillet_bead(self) -> bool:  # ribbon Weldments > Fillet bead
        if not self._wd_need("Fillet bead"):  # members first
            return False  # stop
        names = self._wd_members()  # names
        values = self._ask_form("Fillet bead (weld annotation)", [("a", "First member", "choice", names[0], names), ("b", "Second member", "choice", names[-1], names), ("side", "Draw the bead on", "choice", "all", wdm.SIDES), ("size", "Leg size", "mm", 4.0, ()), ("length", "Length (0 = the whole side, or all round)", "mm", 0.0, ()), ("both", "Both sides (second pass counted, not drawn)", "bool", False, ())],
                                "The bead is drawn as a solid where the end of one member meets the face of the other (tee and butt joints with a flat contact face); metal volume is measured on the solid. Mitres and round-tube saddles stay annotations (0.5 x size x size x length). No weld strength is calculated.")  # dialog
        return bool(values) and self.add_wd_weld(values["a"], values["b"], values["size"], values["length"] or None, values["both"], values["side"])  # add

    def add_wd_weld(self, a: str, b: str, size: float, length: float | None = None, both_sides: bool = False, side: str = "all") -> bool:  # fillet weld: a solid bead where the joint allows it, otherwise an annotation
        if not self._wd_need("Fillet bead"):  # members first
            return False  # stop
        new = self._wd_copy()  # copy
        try:  # check
            ma, _mb = new.member(a), new.member(b)  # exist?
            if size <= 0:  # nonsense
                raise ftr.FeatureError("the weld size must be greater than zero")  # message
            if length is None:  # all round
                length = wdm._loop_perimeter(wdm.profile_loops(ma.profile)[0])  # outline of the first member
        except ftr.FeatureError as exc:  # refused
            return self._wd_fail("Fillet bead", exc)  # message
        new.welds.append(wdm.Weld(a, b, float(size), float(length), bool(both_sides), side))  # add
        if not self._wd_commit(new, f"fillet weld {size:g} mm between {a} and {b}"):  # build, draw
            return False  # refused
        bw = self.wd_built.welds[-1]  # the new weld
        self.ctx.log(f"Weld {a}/{b}: {bw.length:.1f} mm of bead, {bw.volume:.0f} mm3 = {bw.mass * 1000:.2f} g of weld metal; {bw.note or 'annotation'}.")  # numbers
        return True  # done

    def wd_cut_list(self) -> bool:  # ribbon Weldments > Cut list: write the CSV and print the table
        if not self._wd_need("Cut list"):  # members first
            return False  # stop
        try:  # build and write
            rows = wdm.write_cut_list(self.ctx.project.path("cad/cut_list.csv"), self.weldment, self.wd_built)  # CSV
        except (ftr.FeatureError, ValueError, OSError) as exc:  # refused
            return self._wd_fail("Cut list", exc)  # message
        self.ctx.log("Cut list (cad/cut_list.csv, also in the BOM):")  # heading
        for r in rows:  # each line
            self.ctx.log(f"  {r.item}. {r.profile}  L {r.length:.1f} mm  x{r.quantity}  cuts {r.cut0:.0f}/{r.cut1:.0f} deg  {r.mass_each:.2f} kg each, {r.total_mass:.2f} kg")  # line
        self.ctx.log(self.wd_summary(rows))  # totals
        return True  # done

    def clear_weldment(self) -> None:  # remove the weldment
        self.weldment, self.wd_built = None, None  # forget
        wdm.save(self._wd_file(), None)  # delete the file
        self._redraw()  # picture
        self._refresh_tree()  # tree

    # ---- viewport and tree -------------------------------------------------------------------------
    def _draw_weldment(self) -> None:  # called by _redraw: the structure at its true position
        if self.wd_built is None or self.wd_built.shape is None:  # none
            return  # nothing
        path = self.ctx.project.path("cad/weldment.stl")  # mesh file
        if not path.exists():  # first draw after loading a project
            try:  # write it
                path.parent.mkdir(parents=True, exist_ok=True)  # folder
                cad.occt_write_stl(self.wd_built.shape, path)  # mesh
            except (ftr.FeatureError, ValueError, OSError):  # not drawable
                return  # skip
        self.view.add_body(cad.read_stl(path), self.colour_of("weldment", "#7C8DA6"), (0.0, 0.0, 0.0))  # blue-grey steel

    def _add_weldment_rows(self, root) -> None:  # tree rows: members, caps, gussets, welds
        wm = getattr(self, "weldment", None)  # structure
        if wm is None or not (wm.members or wm.bends):  # none
            return  # nothing
        top = QTreeWidgetItem(root, [f"Weldment ({len(wm.members)} members, {wm.corner} corners)"])  # heading
        for m in wm.members:  # each member
            QTreeWidgetItem(top, [f"{m.name}: {m.profile}, L {m.length:.1f} mm"])  # row
        for b in wm.bends:  # curved members
            QTreeWidgetItem(top, [f"{b.name}: {b.profile}, bend R{b.radius:g} x {b.angle * 57.29578:.1f} deg, L {b.length:.1f} mm"])  # row
        for c in wm.caps:  # caps
            QTreeWidgetItem(top, [f"End cap {c.thickness:g} mm on {c.member} ({'end' if c.end else 'start'})"])  # row
        for g in wm.gussets:  # gussets
            QTreeWidgetItem(top, [f"Gusset {g.leg_a:g} x {g.leg_b:g} x {g.thickness:g} mm ({g.member_a}, {g.member_b})"])  # row
        for w in wm.welds:  # welds
            QTreeWidgetItem(top, [f"Fillet weld {w.size:g} mm, {w.side} ({w.member_a}, {w.member_b})"])  # row
