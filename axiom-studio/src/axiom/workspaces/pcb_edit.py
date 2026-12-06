"""Editor basics for the Circuit and PCB workspace: cut, copy, paste, duplicate, select all, find and replace, printing.

The main window's Edit and File menus call these through the shared editor-basics hooks (see core/editing.py).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..core.editing import ClipboardPayload  # clipboard records
from ..core.find import FindHit  # search results
from ..core.undo import Command  # undo steps
from ..engines.eda import clip  # copy and paste of sheet and board objects
from ..engines.eda.schematic import SchSymbol  # searchable sheet items

PASTE_STEP = 5.08  # each paste lands this far (mm) right and down from the last one, like the familiar editors


class PcbEditMixin:  # needs self.schematic, self.board, self.sch, self.pcb, self.ctx, self.shortcut_context, self._log
    """Works on the Schematic tab or the PCB tab, whichever is open."""  # class purpose

    def _on_board(self) -> bool:  # PCB or 3D tab is showing
        return self.shortcut_context() == "board"  # board keys live

    # ---- clipboard ----------------------------------------------------------------------
    def copy_selection(self) -> ClipboardPayload | None:  # Edit > Copy
        if self._on_board():  # board
            items = list(self.board.selected)  # picked items
            if not items:  # nothing
                return None  # nothing copied
            data = clip.board_copy(self.pcb, items)  # data
            return ClipboardPayload("pcb", clip.PCB_KIND, data, " ".join(f.ref for f in items if hasattr(f, "ref")), clip.board_count(data))  # payload
        items = list(self.schematic.selected)  # picked items
        if not items:  # nothing
            return None  # nothing copied
        data = clip.schematic_copy(self.sch, items)  # data
        return ClipboardPayload("pcb", clip.SCH_KIND, data, clip.schematic_summary(data), clip.schematic_count(data))  # payload

    def paste_payload(self, payload: ClipboardPayload, times: int = 1) -> int:  # Edit > Paste: returns how many objects were added
        step = PASTE_STEP * max(1, times)  # offset grows with each paste
        if payload.kind == clip.PCB_KIND and self._on_board():  # board objects onto the board
            self.board.begin()  # undo step
            new = clip.board_paste(self.pcb, payload.data, step, step)  # add them
            self.board.selected = new  # select the copies so they can be moved at once
            self.board.commit(f"Paste {len(new)} item(s)")  # record
            self.board.selection_changed.emit(list(new))  # properties panel
            return len(new)  # count
        if payload.kind == clip.SCH_KIND and not self._on_board():  # sheet objects onto the sheet
            self.schematic.begin()  # undo step
            new = clip.schematic_paste(self.sch, payload.data, step, step)  # add them
            self.schematic.selected = new  # select the copies
            self.schematic.commit(f"Paste {len(new)} item(s)")  # record
            self.schematic.selection_changed.emit(list(new))  # properties panel
            return len(new)  # count
        self._log("Paste: the clipboard holds objects from the other document (schematic objects paste onto the schematic, board objects onto the PCB).")  # explain
        return 0  # nothing

    def duplicate_selection(self) -> int:  # Edit > Duplicate: copy and paste in one step
        payload = self.copy_selection()  # copy
        return self.paste_payload(payload) if payload else 0  # paste beside the original

    def select_all(self) -> int:  # Edit > Select all
        if self._on_board():  # board
            self.board.selected = list(self.pcb.footprints) + list(self.pcb.tracks) + list(self.pcb.vias)  # everything movable
            self.board.refresh()  # repaint
            self.board.selection_changed.emit(list(self.board.selected))  # panel
            return len(self.board.selected)  # count
        d = self.sch  # sheet
        self.schematic.selected = list(d.symbols) + list(d.wires) + list(d.junctions) + list(d.labels) + list(d.no_connects) + list(d.texts)  # everything
        self.schematic.rebuild_selection()  # redraw and tell the panel
        return len(self.schematic.selected)  # count

    # ---- find and replace ---------------------------------------------------------------------
    def find_items(self, pattern) -> list[FindHit]:  # references, values, net labels and notes on the open sheet (the board follows the sheet)
        hits = []  # results
        rel = "pcb/" + self._paths()[0].name  # schematic file in the project (so the file search skips it)
        for s in self.sch.symbols:  # parts
            if s.ref.startswith("#"):  # power ports are found by their net labels
                continue  # skip
            for field in ("Reference", "Value"):  # searchable fields
                val = s.get(field)  # text
                if val and pattern.search(val):  # match
                    hits.append(FindHit("pcb", field.lower(), f"Schematic {s.ref}: {field} '{val}'", val, "pcb", {"uuid": s.uuid, "field": field, "at": (s.x, s.y), "path": rel}))  # hit
        for lab in self.sch.labels:  # net labels
            if pattern.search(lab.text):  # match
                hits.append(FindHit("pcb", "label", f"Schematic net label '{lab.text}'", lab.text, "pcb", {"uuid": lab.uuid, "at": lab.at, "path": rel}))  # hit
        for t in self.sch.texts:  # notes and directives
            if pattern.search(t.text):  # match
                hits.append(FindHit("pcb", "text", f"Schematic note '{t.text[:60]}'", t.text, "pcb", {"uuid": t.uuid, "at": t.at, "path": rel}))  # hit
        return hits  # matches

    def replace_item(self, hit: FindHit, pattern, new: str) -> Command | None:  # one undoable change on the sheet (by item id, so several changes combine)
        uid, field = hit.location.get("uuid"), hit.location.get("field")  # which item and field

        def find():  # the item now (undo may have swapped the lists)
            return next((x for x in list(self.sch.symbols) + list(self.sch.labels) + list(self.sch.texts) if x.uuid == uid), None)  # by id
        target = find()  # the item
        if target is None:  # gone
            return None  # nothing
        old = target.get(field) if isinstance(target, SchSymbol) else target.text  # before
        val = pattern.sub(new, old)  # after
        if val == old:  # no change
            return None  # nothing

        def put(text: str) -> None:  # write one value, redraw and save
            item = find()  # current object
            if item is None:  # deleted since
                return  # nothing
            if isinstance(item, SchSymbol):  # a field
                item.set(field, text)  # set
            else:  # label or note
                item.text = text  # set
            self.schematic.rebuild()  # redraw
            self._dirty.add("sch")  # save soon
            self._save_timer.start()  # timer
            self._refresh_panels()  # panels
        return Command(f"Replace in schematic ({hit.kind})", lambda: put(val), lambda: put(old), "pcb")  # undoable

    def show_hit(self, hit: FindHit) -> None:  # results list double-click: show the item
        self.show_tab("Schematic")  # on the sheet
        at = hit.location.get("at")  # where
        if at:  # known place
            self.schematic.centre_on_mm(at[0], at[1])  # go there

    # ---- printing -------------------------------------------------------------------------------
    def print_pages(self) -> list[tuple[str, object]]:  # (title, view) for File > Print and Export PDF: the sheet and the board
        return [("Schematic", self.schematic), ("PCB", self.board)]  # both documents, whatever tab is open
