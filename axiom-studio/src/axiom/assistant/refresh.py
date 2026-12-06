"""After an assistant change (or its undo), open workspace pages re-read their files through their own existing methods."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # study snapshots
from typing import Any, Callable  # type hints


def _sim(page: Any) -> None:  # Circuit simulation: show the session's netlist in the editor
    from ..workspaces.circuit_sim import circuit_session  # shared session
    text = circuit_session(page.ctx).netlist  # newest netlist
    if page.editor.toPlainText() != text:  # editor is behind
        page.set_netlist(text)  # editor triggers the rest (tree, instruments)


def _firmware(page: Any) -> None:  # Firmware: file list and the open file
    page.refresh_tree()  # file list
    current = getattr(page, "current_file", None)  # open file
    if current is not None:  # a file is open
        if current.exists():  # still there
            page.editor.setPlainText(current.read_text(encoding="utf-8", errors="replace"))  # newest text
        else:  # removed by an undo
            page.current_file = None  # forget it
            page.editor.clear()  # empty editor


def _analysis(page: Any) -> None:  # Analysis: study list from analysis/studies.json
    from ..engines import studies  # study records
    loaded = studies.load_studies(page.store_path) or [studies.default_study("static")]  # saved studies, or the example the page starts with
    page._restore(json.dumps([s.to_dict() for s in loaded]), max(0, min(page.current, len(loaded) - 1)))  # same path the page's own undo uses


def _cad(page: Any) -> None:  # Mechanical CAD: parameter fields from cad/chassis_params.json
    page.params = page._load_params()  # saved values
    for name, box in page.inputs.items():  # each number field
        box.setValue(getattr(page.params, name))  # show it
    page.material.setCurrentText(page.params.material)  # material
    page._refresh_tree()  # feature tree


def _parts(page: Any) -> None:  # Part builder: library of built parts
    page._fill_library()  # rebuild the list


def _docs(page: Any) -> None:  # Documents and manufacturing: BOM and outputs
    page.refresh()  # rebuild


def _hmi(page: Any) -> None:  # Touchscreen designer: screens from hmi/
    page._load_existing()  # read the folder
    page._refresh()  # redraw


ADAPTERS: dict[str, Callable[[Any], None]] = {"sim": _sim, "firmware": _firmware, "analysis": _analysis, "cad": _cad,  # workspace id -> refresh
                                             "parts": _parts, "docs": _docs, "hmi": _hmi}  # more


def refresh_page(workspace_id: str, page: Any, report: Callable[[str], None] | None = None) -> bool:  # refresh one open page; True if refreshed
    fn = ADAPTERS.get(workspace_id)  # adapter
    if fn is None or page is None:  # nothing to do (pages that listen to model or session events refresh themselves)
        return False  # nothing done
    try:  # a page problem must not break Apply or Ctrl Z
        fn(page)  # refresh
        return True  # done
    except Exception as exc:  # page internals changed or file unreadable
        if report:  # tell the user where to look
            report(f"Reopen {workspace_id} to see the assistant's change ({exc})")  # plain note
        return False  # not refreshed


def flush_page(workspace_id: str, page: Any) -> None:  # write what a page holds in memory to disk before the assistant reads files
    try:  # never block a request on this
        if workspace_id == "firmware":  # open source file in the editor
            page.save_file()  # save it
        elif workspace_id == "analysis":  # studies list (the page keeps an unsaved example on first visit)
            from ..engines import studies  # study records
            studies.save_studies(page.studies, page.store_path)  # save them
    except Exception:  # page problem
        pass  # the assistant reads the files as they are
