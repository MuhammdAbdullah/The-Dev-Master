"""Copy and paste for the schematic and board editors: selected objects to JSON-ready data and back, with new ids.

Pasted parts get new reference numbers (R1 copied next to R1 becomes R2), like the familiar editors. Board copies
keep their footprints, tracks and vias; pasted copper keeps its net names only when the net exists on that board.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # reference parsing
from dataclasses import asdict  # records to dicts

from .. import sexpr  # KiCad S-expressions (embedded symbols and footprint drawings)
from .board import Board, Footprint, Pad, Track, Via  # board items
from .schematic import Junction, NetLabel, NoConnect, SchField, SchSymbol, Schematic, SchText, Wire, new_uuid  # sheet items

SCH_KIND = "schematic-items"  # clipboard kind for schematic objects
PCB_KIND = "board-items"  # clipboard kind for board objects


def _pt(v) -> tuple[float, float]:  # JSON list -> point tuple
    return (float(v[0]), float(v[1]))  # tuple


# ---------------------------------------------------------------- schematic
def schematic_copy(doc: Schematic, items: list) -> dict:  # selected sheet items -> JSON-ready data
    out = {"symbols": [], "wires": [], "junctions": [], "labels": [], "no_connects": [], "texts": [], "lib_symbols": {}}  # result
    for it in items:  # each selected item
        if isinstance(it, SchSymbol):  # part or port
            out["symbols"].append(asdict(it))  # record
            node = doc.lib_symbols.get(it.lib_id)  # embedded drawing (so a paste into another sheet still draws it)
            if node is not None:  # present
                out["lib_symbols"][it.lib_id] = sexpr.dump(node)  # as text
        elif isinstance(it, Wire):  # wire
            out["wires"].append(asdict(it))  # record
        elif isinstance(it, Junction):  # dot
            out["junctions"].append(asdict(it))  # record
        elif isinstance(it, NetLabel):  # label
            out["labels"].append(asdict(it))  # record
        elif isinstance(it, NoConnect):  # flag
            out["no_connects"].append(asdict(it))  # record
        elif isinstance(it, SchText):  # note
            out["texts"].append(asdict(it))  # record
    return out  # data


def schematic_count(data: dict) -> int:  # number of objects in copied data
    return sum(len(data.get(k, [])) for k in ("symbols", "wires", "junctions", "labels", "no_connects", "texts"))  # total


def schematic_summary(data: dict) -> str:  # plain text for other programs (references and labels)
    refs = [next((f["value"] for f in s["fields"] if f["name"] == "Reference"), "?") for s in data.get("symbols", [])]  # references
    labels = [l["text"] for l in data.get("labels", [])]  # label names
    return " ".join(r for r in refs if not r.startswith("#")) + ("  " + " ".join(labels) if labels else "")  # one line


def schematic_paste(doc: Schematic, data: dict, dx: float, dy: float) -> list:  # add copied items, shifted, with new ids and numbers; returns the new items
    for lib_id, text in data.get("lib_symbols", {}).items():  # drawings the sheet does not have yet
        if lib_id not in doc.lib_symbols:  # missing
            doc.lib_symbols[lib_id] = sexpr.parse(text)  # embed it
    new: list = []  # pasted items
    for d in data.get("symbols", []):  # parts and ports
        fields = [SchField(**f) for f in d.get("fields", [])]  # text fields
        sym = SchSymbol(d["lib_id"], d["x"], d["y"], d.get("rot", 0.0), d.get("mirror", ""), d.get("unit", 1), fields, new_uuid(), d.get("in_bom", True), d.get("on_board", True), d.get("dnp", False), {k: new_uuid() for k in d.get("pin_uuids", {})})  # copy with new ids
        m = re.match(r"^(#?[A-Za-z_]+)(\d+|\?)$", sym.ref)  # prefix and number
        if m:  # normal reference
            sym.set("Reference", f"{m.group(1)}?")  # renumbered below
        new.append(sym)  # keep
    new += [Wire(_pt(w["a"]), _pt(w["b"]), w.get("bus", False)) for w in data.get("wires", [])]  # wires
    new += [Junction(_pt(j["at"])) for j in data.get("junctions", [])]  # dots
    new += [NetLabel(l["text"], _pt(l["at"]), l.get("kind", "label"), l.get("rot", 0.0), l.get("shape", "input")) for l in data.get("labels", [])]  # labels
    new += [NoConnect(_pt(n["at"])) for n in data.get("no_connects", [])]  # flags
    new += [SchText(t["text"], _pt(t["at"])) for t in data.get("texts", [])]  # notes
    doc.move(new, dx, dy)  # shift them (symbols move their fields too)
    for it in new:  # put each into its list
        name = {SchSymbol: "symbols", Wire: "wires", Junction: "junctions", NetLabel: "labels", NoConnect: "no_connects", SchText: "texts"}[type(it)]  # list name
        getattr(doc, name).append(it)  # add
    doc.annotate()  # number the new parts after the existing ones
    return new  # pasted items


# ---------------------------------------------------------------- board
def board_copy(board: Board, items: list) -> dict:  # selected board items -> JSON-ready data
    out = {"footprints": [], "tracks": [], "vias": []}  # result
    for it in items:  # each selected item
        if isinstance(it, Footprint):  # part
            d = asdict(it)  # record
            d["raw"] = sexpr.dump(it.raw) if it.raw else ""  # drawing as text
            out["footprints"].append(d)  # keep
        elif isinstance(it, Track):  # copper segment
            out["tracks"].append(asdict(it))  # keep
        elif isinstance(it, Via):  # via
            out["vias"].append(asdict(it))  # keep
    return out  # data


def board_count(data: dict) -> int:  # number of objects in copied data
    return sum(len(data.get(k, [])) for k in ("footprints", "tracks", "vias"))  # total


def _next_ref(board: Board, ref: str) -> str:  # R3 -> first free R number on this board
    m = re.match(r"^([A-Za-z_]+)(\d+)$", ref)  # prefix and number
    if not m:  # odd reference
        return ref + "_copy"  # keep it readable
    used = {f.ref for f in board.footprints}  # references in use
    n = 1  # first candidate
    while f"{m.group(1)}{n}" in used:  # taken
        n += 1  # next
    return f"{m.group(1)}{n}"  # free one


def board_paste(board: Board, data: dict, dx: float, dy: float) -> list:  # add copied board items, shifted; returns the new items
    nets = set(board.nets)  # nets this board knows
    new: list = []  # pasted items
    for d in data.get("footprints", []):  # parts
        pads = [Pad(**{**p, "layers": tuple(p["layers"]), "net": p.get("net", "") if p.get("net", "") in nets else ""}) for p in d.get("pads", [])]  # pads, nets kept only when they exist here
        fp = Footprint(d["lib_id"], _next_ref(board, d["ref"]), d["value"], d["x"] + dx, d["y"] + dy, d.get("rot", 0.0), d.get("layer", "F.Cu"), pads, sexpr.parse(d["raw"]) if d.get("raw") else [], new_uuid(), "", False, tuple(d.get("body", (-1, -1, 1, 1))), d.get("height", 1.2))  # copy (no schematic link: it is a new part)
        board.footprints.append(fp)  # add before numbering the next one
        new.append(fp)  # keep
    for t in data.get("tracks", []):  # copper segments
        tr = Track((t["a"][0] + dx, t["a"][1] + dy), (t["b"][0] + dx, t["b"][1] + dy), t["width"], t["layer"], t.get("net", "") if t.get("net", "") in nets else "")  # copy
        board.tracks.append(tr)  # add
        new.append(tr)  # keep
    for v in data.get("vias", []):  # vias
        via = Via((v["at"][0] + dx, v["at"][1] + dy), v["size"], v["drill"], v.get("net", "") if v.get("net", "") in nets else "", tuple(v.get("layers", ("F.Cu", "B.Cu"))))  # copy
        board.vias.append(via)  # add
        new.append(via)  # keep
    return new  # pasted items
