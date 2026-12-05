"""QElectroTech adapter: read and write .qet project files so wiring opens in QElectroTech and back."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # element sizes
import uuid  # QElectroTech uses braced UUIDs
import xml.etree.ElementTree as ET  # .qet files are XML
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

from .wiring import KINDS, Device, Wiring  # Axiom wiring model

QET_VERSION = "0.100"  # project version we write; QElectroTech 0.100 and newer open it (0.200 tested format)
ORIENT = {"n": 0, "e": 1, "s": 2, "w": 3}  # QElectroTech terminal orientation letters -> numbers
NS = uuid.UUID("9f1c7e0a-2f6b-4b77-9a43-6d3b1c0a7e55")  # our own namespace so element and terminal UUIDs are stable


def _brace(u: uuid.UUID) -> str:  # QElectroTech writes UUIDs inside braces
    return "{" + str(u) + "}"  # braced text


def _stable(*parts: str) -> str:  # same inputs always give the same braced UUID
    return _brace(uuid.uuid5(NS, "|".join(parts)))  # name-based UUID


# ---- reading -----------------------------------------------------------------

@dataclass  # plain record
class QetElement:  # one element placed on a QElectroTech page
    uuid: str  # element instance UUID
    type: str  # element definition path such as embed://import/.../bobine3.elmt
    x: float  # position on the page
    y: float  # vertical position
    label: str = ""  # its label such as -K1
    info: dict[str, str] = field(default_factory=dict)  # every elementInformation
    terminals: dict[str, str] = field(default_factory=dict)  # terminal UUID or id -> terminal name
    link_type: str = "simple"  # simple, master, slave, terminal, thumbnail ...
    aliases: dict[str, str] = field(default_factory=dict)  # old-format global terminal id -> terminal name


@dataclass  # plain record
class QetConductor:  # one conductor between two element terminals
    el1: str  # element UUID at end 1 (empty in old files)
    t1: str  # terminal UUID (new files) or global terminal id (old files)
    el2: str  # element UUID at end 2
    t2: str  # terminal UUID or global id at end 2
    num: str = ""  # wire number text
    section: str = ""  # conductor_section
    colour: str = ""  # conductor_color
    cable: str = ""  # cable tag
    function: str = ""  # function text (Axiom stores the signal name here)


@dataclass  # plain record
class QetDiagram:  # one page (folio)
    title: str  # page title
    elements: list[QetElement] = field(default_factory=list)  # elements on it
    conductors: list[QetConductor] = field(default_factory=list)  # conductors on it
    shapes: list[dict[str, str]] = field(default_factory=list)  # basic shapes (rectangles for cabinet layouts)


@dataclass  # plain record
class QetProject:  # what we read from a .qet file
    title: str  # project title
    version: str  # QElectroTech version that saved it
    diagrams: list[QetDiagram] = field(default_factory=list)  # pages
    strips: dict[str, list[str]] = field(default_factory=dict)  # terminal strip name -> element UUIDs in order


def _definitions(root: ET.Element) -> dict[str, ET.Element]:  # embedded element definitions by embed:// path
    out: dict[str, ET.Element] = {}  # result
    coll = root.find("collection")  # embedded collection
    if coll is None:  # none
        return out  # nothing

    def walk(node: ET.Element, path: list[str]) -> None:  # depth-first through categories
        for child in node:  # each child
            if child.tag == "category":  # sub-folder
                walk(child, path + [child.get("name", "")])  # go deeper
            elif child.tag == "element":  # element definition
                d = child.find("definition")  # the definition
                if d is not None:  # present
                    out["embed://" + "/".join(path + [child.get("name", "")])] = d  # store by path

    walk(coll, [])  # start at the top
    return out  # all definitions


def read_qet(path: Path) -> QetProject:  # parse a .qet project
    root = ET.parse(path).getroot()  # XML root (<project>)
    defs = _definitions(root)  # embedded element definitions
    proj = QetProject(root.get("title", ""), root.get("version", ""))  # project record
    for d in root.findall("diagram"):  # each page
        page = QetDiagram(d.get("title", ""))  # page record
        for e in d.findall("elements/element"):  # each element
            info = {i.get("name", ""): (i.text or "") for i in e.iter("elementInformation")}  # element informations
            el = QetElement(e.get("uuid", ""), e.get("type", ""), float(e.get("x", 0)), float(e.get("y", 0)), info.get("label", ""), info)  # element record
            definition = defs.get(el.type)  # its definition, if embedded
            def_terms = list(definition.iter("terminal")) if definition is not None else []  # definition terminals in order
            if definition is not None:  # known definition
                el.link_type = definition.get("link_type", "simple")  # remember the link type
            names = [t.get("name", "") or "" for t in def_terms]  # terminal names from the definition
            names = [n if n and names.count(n) == 1 else str(i + 1) for i, n in enumerate(names)]  # unnamed or repeated names become 1, 2, 3 ...
            for i, t in enumerate(def_terms):  # new format: conductors point at definition terminal UUIDs
                el.terminals[t.get("uuid") or f"def{i}"] = names[i]  # UUID -> name
            for i, t in enumerate(e.findall("terminals/terminal")):  # old format: conductors point at global numeric ids
                el.aliases[t.get("id", "")] = names[i] if i < len(names) else (t.get("name", "") or str(i + 1))  # id -> same name
            page.elements.append(el)  # keep it
        for c in d.findall("conductors/conductor"):  # each conductor
            page.conductors.append(QetConductor(c.get("element1", ""), c.get("terminal1", ""), c.get("element2", ""), c.get("terminal2", ""), c.get("num", ""), c.get("conductor_section", ""), c.get("conductor_color", ""), c.get("cable", ""), c.get("function", "")))  # conductor record
        for s in d.findall("shapes/shape"):  # basic shapes
            page.shapes.append(dict(s.attrib))  # keep the attributes
        proj.diagrams.append(page)  # keep the page
    for ts in root.findall("terminal_strips/terminal_strip"):  # terminal strips
        name = next((i.text or "" for i in ts.iter("information") if i.get("name") == "name"), "")  # strip name
        proj.strips[name] = [r.get("element_uuid", "") for r in ts.iter("real_terminal")]  # element UUIDs in order
    return proj  # finished


def _guess_kind(el: QetElement) -> str:  # map a QElectroTech element to an Axiom device kind
    t = el.type.lower()  # definition path in lower case
    kind = el.info.get("axiom_kind", "")  # written by Axiom
    if kind in KINDS:  # round trip
        return kind  # exact
    rules = (("borne", "terminal"), ("terminal", "terminal"), ("bobine", "contactor_coil"), ("coil", "contactor_coil"), ("disjoncteur_moteur", "breaker_3p"), ("disjoncteur", "breaker"), ("breaker", "breaker"), ("moteur", "motor_3p"), ("motor", "motor_3p"), ("voyant", "lamp"), ("lamp", "lamp"), ("arret_urgence", "estop"), ("emergency", "estop"), ("bouton", "pushbutton_no"), ("button", "pushbutton_no"), ("electrovanne", "solenoid"), ("solenoid", "solenoid"), ("alim", "power_supply"), ("power_supply", "power_supply"), ("contact_f", "contact_nc"), ("contact_o", "contact_no"))  # filename fragments
    for frag, k in rules:  # first match wins
        if frag in t:  # fragment found
            return k  # kind
    return "terminal" if el.link_type == "terminal" else "generic"  # fallback


def qet_to_wiring(proj: QetProject) -> Wiring:  # convert a parsed .qet into Axiom wiring (schematic pages only)
    w = Wiring(proj.title or "Wiring")  # new wiring
    w.pages = []  # pages come from the file
    by_uuid: dict[str, Device] = {}  # element UUID -> device
    by_term: dict[str, tuple[Device, str]] = {}  # terminal UUID or old global id -> (device, terminal name)
    strip_of = {u: name for name, us in proj.strips.items() for u in us}  # element UUID -> strip name
    for page_no, page in enumerate(proj.diagrams, start=1):  # each page
        if any(e.link_type == "thumbnail" or "panel_of" in e.info for e in page.elements):  # cabinet layout page
            continue  # read by panel.read_layout_from_qet instead
        w.pages.append(page.title or f"Page {page_no}")  # keep the page title
        for el in page.elements:  # each element
            if el.type.endswith(("next_folio.elmt", "previous_folio.elmt")) or "renvoi" in el.type or el.link_type in ("next_report", "previous_report"):  # page cross-reference arrows are not devices
                continue  # skip them
            names = list(el.terminals.values()) or list(dict.fromkeys(el.aliases.values())) or ["1"]  # terminal names
            kind = _guess_kind(el)  # device kind
            dev = w.add_device(el.label or el.info.get("label", "") or w.next_tag(kind), kind, terminals=names, page=len(w.pages), x=el.x, y=el.y, description=el.info.get("comment", "") or el.info.get("function", ""), part_no=el.info.get("manufacturer_reference", "") or el.info.get("designation", ""), plc_address=el.info.get("plc_address", ""), pcb_ref=el.info.get("pcb_ref", ""), qet_uuid=el.uuid, strip=strip_of.get(el.uuid, el.info.get("strip", "")))  # device
            for key in ("width_mm", "height_mm", "depth_mm", "power_w", "rating_a"):  # numeric extras
                try:  # may be missing or text
                    setattr(dev, key, float(el.info.get(key, 0) or 0))  # copy it
                except ValueError:  # not a number
                    pass  # leave the default
            dev.step_file = el.info.get("step_file", "")  # 3D model
            by_uuid[el.uuid] = dev  # remember by UUID
            for key, name in (el.terminals | el.aliases).items():  # every way a conductor can name a terminal
                by_term[key] = (dev, name)  # map key -> device terminal
        for c in page.conductors:  # each conductor
            a = by_term.get(c.t1)  # end 1 by terminal key
            b = by_term.get(c.t2)  # end 2 by terminal key
            if a is None or b is None:  # unknown ends (element not imported)
                continue  # skip it
            try:  # sections may be empty
                section = float(c.section) if c.section else 0.75  # copper section
            except ValueError:  # text such as "1,5"
                section = float(c.section.replace(",", ".")) if c.section.replace(",", "").replace(".", "").isdigit() else 0.75  # comma decimals
            w.connect(a[0], a[1], b[0], b[1], number=c.num, signal=c.function, section_mm2=section, colour=c.colour, cable=c.cable)  # add the wire
    if not w.pages:  # file had only a cabinet page
        w.pages = ["Page 1"]  # keep one page
    return w  # finished


# ---- writing -----------------------------------------------------------------

def _defn_name(dev: Device) -> str:  # one definition per kind and terminal list
    return f"{dev.kind}-{uuid.uuid5(NS, '|'.join(dev.terminals)).hex[:8]}.elmt"  # stable file name


def _terminal_xy(i: int, n: int) -> tuple[int, int, str]:  # where terminal i of n sits on the symbol
    col = i // 2  # pairs stacked side by side
    top = i % 2 == 0  # even terminals on top, odd at the bottom
    cols = math.ceil(n / 2)  # number of columns
    x = (col - (cols - 1) / 2) * 20  # centred columns 20 units apart
    return int(x), (-30 if top else 30), ("n" if top else "s")  # x, y, orientation


def _definition(dev: Device) -> ET.Element:  # a simple embedded symbol: box, kind text, terminals, label
    n = len(dev.terminals)  # terminal count
    width = max(40, math.ceil(n / 2) * 20 + 20)  # box width
    d = ET.Element("definition", {"type": "element", "version": QET_VERSION, "width": str(width + 20), "height": "80", "hotspot_x": str(width // 2 + 10), "hotspot_y": "40", "link_type": "terminal" if dev.kind == "terminal" else "simple"})  # definition header
    ET.SubElement(d, "uuid", {"uuid": _stable("def", _defn_name(dev))})  # definition UUID
    names = ET.SubElement(d, "names")  # display names
    ET.SubElement(names, "name", {"lang": "en"}).text = dev.kind.replace("_", " ")  # English name
    ET.SubElement(d, "informations").text = "Generated by Axiom Studio (simple placeholder symbol)"  # note
    desc = ET.SubElement(d, "description")  # drawing
    style = "line-style:normal;line-weight:normal;filling:none;color:black"  # plain black line
    ET.SubElement(desc, "rect", {"x": str(-width // 2), "y": "-20", "width": str(width), "height": "40", "rx": "0", "ry": "0", "antialias": "false", "style": style})  # body
    ET.SubElement(desc, "text", {"x": str(-width // 2 + 3), "y": "4", "size": "6", "text": dev.kind.replace("_", " ")[:14], "color": "#000000"})  # kind text
    dt = ET.SubElement(desc, "dynamic_text", {"x": str(width // 2 + 3), "y": "-20", "z": "5", "text_from": "ElementInfo", "uuid": _stable("lbl", _defn_name(dev)), "font": "Liberation Sans,9,-1,5,50,0,0,0,0,0,Regular", "frame": "false", "rotation": "0", "text_width": "-1", "Halignment": "AlignLeft", "Valignment": "AlignTop", "keep_visual_rotation": "false"})  # label text
    ET.SubElement(dt, "text")  # empty text, filled from the info
    ET.SubElement(dt, "info_name").text = "label"  # show the label
    for i, t in enumerate(dev.terminals):  # each terminal
        x, y, o = _terminal_xy(i, n)  # place it
        ET.SubElement(desc, "line", {"x1": str(x), "y1": str(y), "x2": str(x), "y2": str(-20 if y < 0 else 20), "antialias": "false", "style": style, "end1": "none", "end2": "none", "length1": "1.5", "length2": "1.5"})  # lead
        ET.SubElement(desc, "text", {"x": str(x + 2), "y": str(-23 if y < 0 else 27), "size": "5", "text": t, "color": "#000000"})  # terminal name
        ET.SubElement(desc, "terminal", {"x": str(x), "y": str(y), "orientation": o, "name": t, "type": "Generic", "uuid": _stable("term", _defn_name(dev), t)})  # connection point
    return d  # finished definition


def _info(parent: ET.Element, name: str, value: object) -> None:  # one elementInformation
    if value in ("", None, 0, 0.0):  # nothing to store
        return  # skip empty values
    ET.SubElement(parent, "elementInformation", {"name": name, "show": "1"}).text = f"{value:g}" if isinstance(value, float) else str(value)  # add it


def _diagram(root: ET.Element, title: str, order: int) -> ET.Element:  # one empty page with a standard A3-ish frame
    d = ET.SubElement(root, "diagram", {"title": title, "order": str(order), "version": QET_VERSION, "cols": "17", "colsize": "60", "rows": "8", "rowsize": "80", "height": "660", "displaycols": "true", "displayrows": "true", "folio": "%id/%total", "uuid": _stable("page", title, str(order)), "author": "", "date": "null", "displayAt": "bottom", "filename": "", "indexrev": "", "locmach": "", "plant": "", "freezeNewConductor": "false", "freezeNewElement": "false", "auto_page_num": ""})  # page header
    ET.SubElement(d, "defaultconductor", {"type": "single", "num": "", "condsize": "1", "displaytext": "1", "numsize": "7"})  # default conductor
    ET.SubElement(d, "elements")  # element list
    ET.SubElement(d, "conductors")  # conductor list
    return d  # the page


def wiring_to_qet(wiring: Wiring, panel=None) -> ET.ElementTree:  # build a .qet XML tree from Axiom wiring (and optional panel layout)
    root = ET.Element("project", {"title": wiring.title, "version": QET_VERSION, "uuid": _stable("project", wiring.title)})  # project root
    ET.SubElement(root, "properties")  # project properties
    pages = [_diagram(root, t, i + 1) for i, t in enumerate(wiring.pages or ["Page 1"])]  # one page per Axiom page
    defs: dict[str, ET.Element] = {}  # definition name -> definition
    for dev in wiring.devices.values():  # each device
        page = pages[min(max(dev.page, 1), len(pages)) - 1]  # its page
        name = _defn_name(dev)  # definition name
        defs.setdefault(name, _definition(dev))  # embed it once
        if not dev.qet_uuid:  # first export
            dev.qet_uuid = _stable("el", dev.id)  # stable UUID so re-export keeps identity
        e = ET.SubElement(page.find("elements"), "element", {"type": f"embed://import/axiom/{name}", "uuid": dev.qet_uuid, "x": f"{dev.x:g}", "y": f"{dev.y:g}", "z": "10", "orientation": "0", "prefix": dev.tag.lstrip("-=+")[:1], "freezeLabel": "false", "is_movable": "1"})  # placed element
        terms = ET.SubElement(e, "terminals")  # instance terminals (for older readers)
        for i, t in enumerate(dev.terminals):  # each terminal
            x, y, o = _terminal_xy(i, len(dev.terminals))  # position
            ET.SubElement(terms, "terminal", {"id": str(i), "x": str(x), "y": str(y), "orientation": str(ORIENT[o]), "name": t})  # terminal
        ET.SubElement(e, "inputs")  # no free texts
        infos = ET.SubElement(e, "elementInformations")  # element informations
        for key, value in (("label", dev.tag), ("comment", dev.description), ("manufacturer_reference", dev.part_no), ("axiom_kind", dev.kind), ("plc_address", dev.plc_address), ("pcb_ref", dev.pcb_ref), ("strip", dev.strip), ("width_mm", dev.width_mm), ("height_mm", dev.height_mm), ("depth_mm", dev.depth_mm), ("power_w", dev.power_w), ("rating_a", dev.rating_a), ("step_file", dev.step_file)):  # every field worth keeping
            _info(infos, key, value)  # write it
        ET.SubElement(e, "dynamic_texts")  # texts come from the definition
        ET.SubElement(e, "texts_groups")  # no groups
    for w in wiring.wires.values():  # each wire
        a, b = wiring.devices[w.a_dev], wiring.devices[w.b_dev]  # end devices
        if a.page != b.page:  # QElectroTech conductors cannot cross pages
            continue  # the potential is carried by the signal name; cross-page arrows are added by the user in QElectroTech
        page = pages[min(max(a.page, 1), len(pages)) - 1]  # the page
        ET.SubElement(page.find("conductors"), "conductor", {"element1": a.qet_uuid, "terminal1": _stable("term", _defn_name(a), w.a_term), "element1_label": a.tag, "terminalname1": w.a_term, "element2": b.qet_uuid, "terminal2": _stable("term", _defn_name(b), w.b_term), "element2_label": b.tag, "terminalname2": w.b_term, "num": w.number, "function": w.signal, "conductor_section": f"{w.section_mm2:g}", "conductor_color": w.colour, "cable": w.cable, "type": "single", "displaytext": "1", "numsize": "7", "condsize": "1", "freezeLabel": "false", "formula": "", "tension_protocol": "", "bus": "", "x": "0", "y": "0"})  # conductor
    strips: dict[str, list[Device]] = {}  # strip -> terminals
    for d in wiring.devices.values():  # each device
        if d.kind == "terminal":  # strip terminal
            strips.setdefault(d.strip or d.tag.split(".")[0], []).append(d)  # group by strip
    if strips:  # write terminal strips
        tss = ET.SubElement(root, "terminal_strips")  # strip list
        for name, devs in sorted(strips.items()):  # each strip
            ts = ET.SubElement(tss, "terminal_strip")  # one strip
            data = ET.SubElement(ts, "terminal_strip_data", {"uuid": _stable("strip", name)})  # strip data
            ET.SubElement(ET.SubElement(data, "informations"), "information", {"name": "name"}).text = name.lstrip("-")  # strip name
            layout = ET.SubElement(ts, "layout")  # physical order
            for d in devs:  # each terminal
                ET.SubElement(ET.SubElement(layout, "physical_terminal"), "real_terminal", {"element_uuid": d.qet_uuid})  # one terminal
    if panel is not None:  # add the cabinet layout page
        panel.write_qet_page(root, len(pages) + 1, defs)  # panel adds its own page and thumbnails
    coll = ET.SubElement(root, "collection")  # embedded collection
    cat = ET.SubElement(coll, "category", {"name": "import"})  # import folder
    ET.SubElement(ET.SubElement(cat, "names"), "name", {"lang": "en"}).text = "Imported elements"  # folder name
    by_folder: dict[str, ET.Element] = {}  # sub-folder -> element
    for name, d in sorted(defs.items()):  # each definition
        folder, _, file = name.rpartition("/")  # optional sub-folder
        folder = folder or "axiom"  # default folder
        if folder not in by_folder:  # new folder
            sub = ET.SubElement(cat, "category", {"name": folder})  # sub-folder
            ET.SubElement(ET.SubElement(sub, "names"), "name", {"lang": "en"}).text = "Axiom Studio" if folder == "axiom" else folder  # its name
            by_folder[folder] = sub  # remember it
        ET.SubElement(by_folder[folder], "element", {"name": file}).append(d)  # element with its definition
    ET.indent(root, "    ")  # readable file
    return ET.ElementTree(root)  # the tree


def write_qet(wiring: Wiring, path: Path, panel=None) -> Path:  # save a .qet file
    path = Path(path)  # accept strings
    path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
    wiring_to_qet(wiring, panel).write(path, encoding="utf-8", xml_declaration=True)  # write XML
    return path  # where it went


def import_qet(path: Path) -> Wiring:  # one call: .qet file -> Axiom wiring
    return qet_to_wiring(read_qet(path))  # parse and convert

