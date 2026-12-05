"""LVGL 9.4 XML screens: read, write, simulate presses and find buttons in a picture (no Qt needed)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import xml.etree.ElementTree as ET  # standard XML parser and writer
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths
from typing import Callable  # callback type hints

ENGINE = "LVGL 9.4 XML (Axiom preview renderer)"  # label shown on every simulated result
LIMITS = ("Preview drawn by Axiom Studio from the XML, not by LVGL itself: fonts, themes, flex layout "  # honest limits, part 1
          "and animations are approximate. Run the exported XML on the LVGL PC simulator or the board for exact pixels.")  # honest limits, part 2

WIDGETS = ("lv_obj", "lv_button", "lv_label", "lv_slider", "lv_switch", "lv_bar", "lv_image", "lv_arc", "lv_checkbox")  # widgets the preview knows
EVENT_TAGS = ("event_cb", "subject_set_int_event", "subject_increment_event", "screen_load_event", "screen_create_event")  # event children we keep
DEFAULT_SIZE = {"lv_button": (120, 50), "lv_label": (100, 24), "lv_slider": (150, 12), "lv_switch": (50, 26),  # default sizes, part 1
                "lv_bar": (150, 12), "lv_image": (100, 100), "lv_arc": (120, 120), "lv_checkbox": (120, 24), "lv_obj": (100, 100)}  # default sizes, part 2


@dataclass  # plain record
class UiEvent:  # one event child such as <subject_increment_event trigger="clicked" .../>
    kind: str  # tag name, for example subject_increment_event
    trigger: str = "clicked"  # LVGL trigger name
    attrs: dict[str, str] = field(default_factory=dict)  # every other attribute (subject, value, step, screen, callback)


@dataclass  # plain record
class UiWidget:  # one widget in a screen view
    tag: str  # widget type, for example lv_button
    name: str = ""  # optional name attribute (used to find it and in generated C)
    x: int = 0  # left position in pixels relative to the parent
    y: int = 0  # top position in pixels relative to the parent
    width: int = 0  # width in pixels (0 means default size)
    height: int = 0  # height in pixels (0 means default size)
    text: str = ""  # label or checkbox text
    attrs: dict[str, str] = field(default_factory=dict)  # every other attribute kept as written (style_bg_color, bind_value...)
    events: list[UiEvent] = field(default_factory=list)  # event children
    children: list["UiWidget"] = field(default_factory=list)  # nested widgets
    uncertain: bool = False  # true when found automatically in a picture and not yet confirmed

    def size(self) -> tuple[int, int]:  # width and height with defaults filled in
        dw, dh = DEFAULT_SIZE.get(self.tag, (100, 40))  # default for this widget type
        return (self.width or dw, self.height or dh)  # user size wins

    def walk(self):  # this widget and every child, depth first
        yield self  # this one first
        for child in self.children:  # then each child
            yield from child.walk()  # and its children


@dataclass  # plain record
class UiScreen:  # one <screen> file
    name: str  # screen name (file name without .xml)
    width: int = 480  # display width in pixels
    height: int = 320  # display height in pixels
    bg_color: str = "0x202020"  # view background colour
    background: str = ""  # image name drawn behind everything (from an imported picture)
    widgets: list[UiWidget] = field(default_factory=list)  # top-level widgets in the view

    def all_widgets(self) -> list[UiWidget]:  # flat list of every widget
        return [w for top in self.widgets for w in top.walk()]  # walk each top-level widget

    def find(self, name: str) -> UiWidget | None:  # widget by its name attribute
        for w in self.all_widgets():  # look at each widget
            if w.name == name:  # names match
                return w  # found it
        return None  # no such widget


@dataclass  # plain record
class Subject:  # one LVGL subject (global value bound to widgets)
    name: str  # subject name
    kind: str = "int"  # int, float or string
    value: float | str = 0  # current value
    min_value: float | None = None  # lower clamp (optional)
    max_value: float | None = None  # upper clamp (optional)


@dataclass  # plain record
class HmiProject:  # every screen and subject of one touchscreen design
    screens: dict[str, UiScreen] = field(default_factory=dict)  # screens by name
    subjects: dict[str, Subject] = field(default_factory=dict)  # subjects by name
    images: dict[str, str] = field(default_factory=dict)  # image name -> file path relative to the hmi folder
    start_screen: str = ""  # screen shown first


# ---- reading -----------------------------------------------------------------
def _int(text: str | None, default: int = 0) -> int:  # read "120", "120px" or "50%" style numbers as pixels where possible
    if not text:  # missing value
        return default  # use the default
    text = text.strip().removesuffix("px")  # drop a px suffix
    if text.endswith("%") or text in ("content", "auto"):  # relative sizes are not resolved by the preview
        return default  # keep default size
    try:  # numbers only
        return int(float(text))  # accept 12.0 too
    except ValueError:  # anything else (constants such as #size)
        return default  # keep default


def _widget_from_xml(el: ET.Element) -> UiWidget | None:  # turn one XML element into a widget
    if el.tag in EVENT_TAGS or el.tag in ("style",) or el.tag.startswith(("lv_obj-bind", "bind_")):  # not a widget
        return None  # handled by the parent
    a = dict(el.attrib)  # copy every attribute
    w = UiWidget(tag=el.tag, name=a.pop("name", ""), x=_int(a.pop("x", None)), y=_int(a.pop("y", None)),  # position
                 width=_int(a.pop("width", None)), height=_int(a.pop("height", None)), text=a.pop("text", ""), attrs=a)  # size, text, rest
    for child in el:  # look at each child element
        if child.tag in EVENT_TAGS:  # an event
            ca = dict(child.attrib)  # copy attributes
            w.events.append(UiEvent(child.tag, ca.pop("trigger", "clicked"), ca))  # keep it
        else:  # a nested widget (or something we keep as a widget anyway)
            cw = _widget_from_xml(child)  # convert it
            if cw:  # it was a widget
                w.children.append(cw)  # keep it
    if w.tag == "lv_button" and not w.text:  # LVGL buttons get their text from a child label
        label = next((c for c in w.children if c.tag == "lv_label"), None)  # first child label
        if label:  # found one
            w.text = label.text  # show it on the button in the tree
    return w  # finished widget


def parse_screen(text: str, name: str) -> UiScreen:  # parse one <screen> (or <component>) XML document
    root = ET.fromstring(text)  # parse the XML text
    if root.tag not in ("screen", "component"):  # only screens and components hold a view
        raise ValueError(f"Expected <screen> or <component>, found <{root.tag}>")  # refuse other files
    view = root.find("view")  # the view holds the widgets
    if view is None:  # empty screen
        raise ValueError("The screen has no <view>")  # nothing to show
    screen = UiScreen(name=name)  # new screen
    screen.width = _int(view.get("width"), screen.width)  # optional view size
    screen.height = _int(view.get("height"), screen.height)  # optional view size
    screen.bg_color = view.get("style_bg_color", screen.bg_color)  # background colour
    for child in view:  # each top-level element
        if child.tag == "lv_image" and child.get("name") == "axiom_background":  # our imported background picture
            screen.background = child.get("src", "")  # remember the image
            continue  # not an editable widget
        w = _widget_from_xml(child)  # convert it
        if w:  # was a widget
            screen.widgets.append(w)  # keep it
    return screen  # finished screen


def parse_globals(text: str, project: HmiProject) -> None:  # read subjects and images from globals.xml
    root = ET.fromstring(text)  # parse
    subjects = root.find("subjects")  # <subjects> block
    for el in (subjects if subjects is not None else []):  # each subject
        kind = el.tag  # int, float or string
        raw = el.get("value", "0" if kind != "string" else "")  # initial value
        value: float | str = raw if kind == "string" else float(raw)  # convert numbers
        if kind == "int":  # whole numbers
            value = int(value)  # store as int
        mn, mx = el.get("min_value"), el.get("max_value")  # optional clamps (Axiom extension, ignored by LVGL)
        project.subjects[el.get("name", "")] = Subject(el.get("name", ""), kind, value,  # make the subject
                                                       float(mn) if mn else None, float(mx) if mx else None)  # clamps
    images = root.find("images")  # <images> block
    for el in (images if images is not None else []):  # each image
        project.images[el.get("name", "")] = el.get("src_path", "")  # name -> path


def load_folder(folder: Path) -> HmiProject:  # read every screen and globals.xml from a folder
    folder = Path(folder)  # accept strings
    project = HmiProject()  # empty project
    g = folder / "globals.xml"  # globals file
    if g.exists():  # optional
        parse_globals(g.read_text(encoding="utf-8"), project)  # read subjects and images
    for f in sorted((folder / "screens").glob("*.xml")) if (folder / "screens").exists() else []:  # each screen file
        project.screens[f.stem] = parse_screen(f.read_text(encoding="utf-8"), f.stem)  # parse it
    project.start_screen = next(iter(project.screens), "")  # first screen is shown first
    return project  # finished project


# ---- writing -----------------------------------------------------------------
def _widget_to_xml(w: UiWidget, parent: ET.Element) -> None:  # add one widget element under parent
    el = ET.SubElement(parent, w.tag)  # new element
    if w.name:  # optional name
        el.set("name", w.name)  # write it
    for key, val in (("x", w.x), ("y", w.y)):  # position
        if val:  # skip zeros to keep the XML short
            el.set(key, str(val))  # write it
    for key, val in (("width", w.width), ("height", w.height)):  # size
        if val:  # only sizes the user set
            el.set(key, str(val))  # write it
    if w.text and w.tag != "lv_button":  # buttons carry text in a child label
        el.set("text", w.text)  # write it
    for key, val in w.attrs.items():  # every other attribute
        el.set(key, val)  # as written
    for ev in w.events:  # events first, like the LVGL examples
        ee = ET.SubElement(el, ev.kind)  # event element
        ee.set("trigger", ev.trigger)  # trigger
        for key, val in ev.attrs.items():  # other attributes
            ee.set(key, val)  # write them
    has_label = any(c.tag == "lv_label" for c in w.children)  # does the button already have a label
    if w.tag == "lv_button" and w.text and not has_label:  # button text without a child label
        ET.SubElement(el, "lv_label", {"text": w.text, "align": "center"})  # add the label LVGL needs
    for child in w.children:  # nested widgets
        if w.tag == "lv_button" and child.tag == "lv_label" and w.text:  # keep the button label in step with the button text
            child.text = w.text  # same text
        _widget_to_xml(child, el)  # write it


def screen_to_xml(screen: UiScreen) -> str:  # write one screen as LVGL 9.4 XML text
    root = ET.Element("screen")  # <screen>
    view = ET.SubElement(root, "view", {"width": str(screen.width), "height": str(screen.height),  # <view> with size
                                        "style_bg_color": screen.bg_color})  # and background colour
    if screen.background:  # imported picture behind the widgets
        ET.SubElement(view, "lv_image", {"name": "axiom_background", "src": screen.background})  # draw it first
    for w in screen.widgets:  # each top-level widget
        _widget_to_xml(w, view)  # write it
    ET.indent(root, "    ")  # readable indentation
    return ET.tostring(root, encoding="unicode") + "\n"  # text with a final newline


def globals_to_xml(project: HmiProject) -> str:  # write globals.xml with subjects and images
    root = ET.Element("globals")  # <globals>
    subs = ET.SubElement(root, "subjects")  # <subjects>
    for s in project.subjects.values():  # each subject
        attrs = {"name": s.name, "value": str(int(s.value) if s.kind == "int" else s.value)}  # name and value
        if s.min_value is not None:  # optional clamp
            attrs["min_value"] = f"{s.min_value:g}"  # write it
        if s.max_value is not None:  # optional clamp
            attrs["max_value"] = f"{s.max_value:g}"  # write it
        ET.SubElement(subs, s.kind, attrs)  # <int name=.. value=../>
    if project.images:  # only when there are images
        imgs = ET.SubElement(root, "images")  # <images>
        for name, path in project.images.items():  # each image
            ET.SubElement(imgs, "file", {"name": name, "src_path": path})  # <file .../>
    ET.indent(root, "    ")  # readable indentation
    return ET.tostring(root, encoding="unicode") + "\n"  # text


def save_folder(project: HmiProject, folder: Path) -> list[Path]:  # write globals.xml and screens/*.xml
    folder = Path(folder)  # accept strings
    (folder / "screens").mkdir(parents=True, exist_ok=True)  # make the screens folder
    written = [folder / "globals.xml"]  # files written
    written[0].write_text(globals_to_xml(project), encoding="utf-8")  # globals
    for screen in project.screens.values():  # each screen
        path = folder / "screens" / f"{screen.name}.xml"  # file name is the screen name
        path.write_text(screen_to_xml(screen), encoding="utf-8")  # write it
        written.append(path)  # remember it
    return written  # list of files


def export_c_glue(project: HmiProject, motor_map: dict[str, str]) -> str:  # C file that loads the XML and feeds motors
    lines = ["/* Generated by Axiom Studio. Loads the LVGL 9.4 XML UI and sends subject changes to motor outputs. */",  # header comment
             "#include \"lvgl.h\"  /* LVGL 9.4 with LV_USE_XML enabled */",  # LVGL include
             "#include \"axiom_motor.h\"  /* your board's motor functions (generated by Firmware or written by you) */", ""]  # motor API
    for s in project.subjects.values():  # one observer per subject that drives a motor
        if s.name in motor_map:  # this subject drives a motor
            lines += [f"static void {s.name}_observer(lv_observer_t * o, lv_subject_t * s) {{  /* runs when {s.name} changes */",  # function head
                      f"    (void)o;  /* observer not needed */",  # silence unused warning
                      f"    axiom_motor_set(\"{motor_map[s.name]}\", lv_subject_get_int(s));  /* send the new value to the motor */",  # motor call
                      "}", ""]  # function end
    lines += ["void axiom_ui_init(void) {  /* call once after lv_init() and display setup */",  # init function
              "    lv_xml_load_all_from_path(\"A:hmi/\");  /* register globals.xml and every screen */"]  # load XML
    for s in project.subjects.values():  # attach observers
        if s.name in motor_map:  # only motor subjects
            lines.append(f"    lv_subject_add_observer(lv_xml_get_subject(NULL, \"{s.name}\"), {s.name}_observer, NULL);  /* watch {s.name} */")  # attach
    if project.start_screen:  # show the first screen
        lines.append(f"    lv_screen_load(lv_xml_create(NULL, \"{project.start_screen}\", NULL));  /* show the start screen */")  # load it
    lines += ["}", ""]  # function end
    return "\n".join(lines)  # whole file


# ---- simulation --------------------------------------------------------------
class HmiSimulator:  # runs button presses against subjects, like the device would
    """Press a widget, run its XML events, update subjects and tell listeners (motors, preview)."""  # class purpose

    def __init__(self, project: HmiProject) -> None:  # start with the design's initial values
        self.project = project  # the design
        self.values: dict[str, float | str] = {n: s.value for n, s in project.subjects.items()}  # live subject values
        self.screen = project.start_screen  # screen being shown
        self.listeners: list[Callable[[str, float | str], None]] = []  # called as (subject, value) after a change
        self.callbacks: list[tuple[str, str]] = []  # event_cb calls made (callback, user_data) for the log

    def _set(self, name: str, value: float | str) -> None:  # change a subject and notify
        s = self.project.subjects.get(name)  # its definition
        if s and s.kind != "string":  # numbers get clamped
            value = float(value)  # make it a number
            if s.min_value is not None:  # lower clamp
                value = max(s.min_value, value)  # clamp
            if s.max_value is not None:  # upper clamp
                value = min(s.max_value, value)  # clamp
            if s.kind == "int":  # whole numbers
                value = int(round(value))  # round
        self.values[name] = value  # store
        for fn in self.listeners:  # tell everyone
            fn(name, value)  # subject and new value

    def press(self, widget: UiWidget, trigger: str = "clicked") -> list[str]:  # simulate one touch on a widget
        done = []  # log lines
        for ev in widget.events:  # each event on the widget
            if ev.trigger not in (trigger, "all"):  # wrong trigger
                continue  # skip it
            subj = ev.attrs.get("subject", "")  # subject for subject events
            if ev.kind == "subject_set_int_event":  # set a value
                self._set(subj, ev.attrs.get("value", "0"))  # set it
                done.append(f"{subj} = {self.values[subj]}")  # log
            elif ev.kind == "subject_increment_event":  # add a step
                s = self.project.subjects.get(subj)  # definition
                cur = float(self.values.get(subj, 0))  # current value
                step = float(ev.attrs.get("step", "1"))  # step
                new = cur + step  # new value
                if "min_value" in ev.attrs:  # event-level clamp
                    new = max(float(ev.attrs["min_value"]), new)  # clamp
                if "max_value" in ev.attrs:  # event-level clamp
                    new = min(float(ev.attrs["max_value"]), new)  # clamp
                if s is None:  # undefined subject
                    done.append(f"Warning: subject {subj} is not defined in globals")  # honest warning
                self._set(subj, new)  # set it
                done.append(f"{subj} = {self.values[subj]}")  # log
            elif ev.kind in ("screen_load_event", "screen_create_event"):  # change screen
                target = ev.attrs.get("screen", "")  # screen name
                if target in self.project.screens:  # known screen
                    self.screen = target  # show it
                    done.append(f"screen -> {target}")  # log
                else:  # unknown
                    done.append(f"Warning: screen {target} does not exist")  # honest warning
            elif ev.kind == "event_cb":  # C callback
                self.callbacks.append((ev.attrs.get("callback", ""), ev.attrs.get("user_data", "")))  # remember it
                done.append(f"call {ev.attrs.get('callback', '')}() (your C code; not run in preview)")  # log honestly
        return done  # what happened

    def drag(self, widget: UiWidget, value: float) -> list[str]:  # move a slider/arc/switch bound to a subject
        subj = widget.attrs.get("bind_value") or widget.attrs.get("bind_checked")  # bound subject
        if not subj:  # not bound
            return []  # nothing changes in the model
        self._set(subj, value)  # update it
        return [f"{subj} = {self.values[subj]}"]  # log

    def label_text(self, widget: UiWidget) -> str:  # what a label shows now
        subj = widget.attrs.get("bind_text")  # bound subject
        if subj and subj in self.values:  # bound and known
            fmt = widget.attrs.get("bind_text-fmt", "")  # optional printf-style format (Axiom reads %d and %s)
            val = self.values[subj]  # value
            return fmt.replace("%d", str(int(float(val)))).replace("%s", str(val)).replace("%%", "%") if fmt else str(val)  # formatted
        return widget.text  # plain text

    def widget_value(self, widget: UiWidget) -> float | None:  # value of a bound slider/bar/arc/switch
        subj = widget.attrs.get("bind_value") or widget.attrs.get("bind_checked")  # bound subject
        if subj and subj in self.values:  # known
            return float(self.values[subj])  # number
        return None  # not bound


def check_design(project: HmiProject) -> list[tuple[str, str]]:  # find mistakes before the design goes to the board
    problems = []  # (severity, text) rows
    for screen in project.screens.values():  # each screen
        for w in screen.all_widgets():  # each widget
            where = f"{screen.name}/{w.name or w.tag}"  # location for the message
            if w.tag == "lv_button" and not w.events:  # a button that does nothing
                problems.append(("Warning", f"Unbound button {where}: pressing it does nothing"))  # report
            if w.uncertain:  # picture guess
                problems.append(("Warning", f"{where} was found in a picture and is not confirmed yet"))  # report
            for key in ("bind_value", "bind_text", "bind_checked"):  # bindings
                if w.attrs.get(key) and w.attrs[key] not in project.subjects:  # unknown subject
                    problems.append(("Error", f"{where} is bound to {w.attrs[key]}, which is not defined"))  # report
            for e in w.events:  # events
                if e.attrs.get("subject") and e.attrs["subject"] not in project.subjects:  # unknown subject
                    problems.append(("Error", f"{where} changes {e.attrs['subject']}, which is not defined"))  # report
                if e.kind in ("screen_load_event", "screen_create_event") and e.attrs.get("screen") not in project.screens:  # unknown screen
                    problems.append(("Error", f"{where} opens screen {e.attrs.get('screen')}, which does not exist"))  # report
            sw, sh = w.size()  # size
            if w.x + sw > screen.width or w.y + sh > screen.height:  # off the edge
                problems.append(("Warning", f"{where} goes past the screen edge"))  # report
    return problems  # every problem found


# ---- picture import ----------------------------------------------------------
@dataclass  # plain record
class FoundRegion:  # a button-like area found in a picture
    x: int  # left in picture pixels
    y: int  # top in picture pixels
    width: int  # width in pixels
    height: int  # height in pixels
    fill: float  # how much of the box is filled (1.0 = solid rectangle), used as confidence


def find_button_regions(width: int, height: int, pixel: Callable[[int, int], tuple[int, int, int]],  # picture accessor
                        step: int = 4, tolerance: int = 40, min_px: int = 24) -> list[FoundRegion]:  # tuning
    """Find solid blocks of colour that differ from the background. Guesses only: the user confirms each one."""  # docstring
    cols, rows = max(1, width // step), max(1, height // step)  # sample grid size
    grid = [[pixel(min(width - 1, c * step), min(height - 1, r * step)) for c in range(cols)] for r in range(rows)]  # sampled colours
    counts: dict[tuple[int, int, int], int] = {}  # colour histogram (coarse)
    for row in grid:  # each row
        for rgb in row:  # each sample
            key = (rgb[0] // 32, rgb[1] // 32, rgb[2] // 32)  # coarse bucket
            counts[key] = counts.get(key, 0) + 1  # count it
    bg_key = max(counts, key=counts.get)  # most common bucket is the background
    bg = next(rgb for row in grid for rgb in row if (rgb[0] // 32, rgb[1] // 32, rgb[2] // 32) == bg_key)  # a real background colour

    def differs(rgb: tuple[int, int, int]) -> bool:  # is this sample not background
        return sum(abs(a - b) for a, b in zip(rgb, bg)) > tolerance  # colour distance

    seen = [[False] * cols for _ in range(rows)]  # visited samples
    found: list[FoundRegion] = []  # result
    for r0 in range(rows):  # scan rows
        for c0 in range(cols):  # scan columns
            if seen[r0][c0] or not differs(grid[r0][c0]):  # background or done
                continue  # skip
            seed = grid[r0][c0]  # colour of this blob
            stack, cells = [(r0, c0)], 0  # flood fill state
            seen[r0][c0] = True  # mark the seed
            rmin = rmax = r0  # bounding rows
            cmin = cmax = c0  # bounding columns
            while stack:  # flood fill over similar colours
                r, c = stack.pop()  # next cell
                cells += 1  # count it
                rmin, rmax, cmin, cmax = min(rmin, r), max(rmax, r), min(cmin, c), max(cmax, c)  # grow box
                for nr, nc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):  # four neighbours
                    if 0 <= nr < rows and 0 <= nc < cols and not seen[nr][nc]:  # inside and new
                        if sum(abs(a - b) for a, b in zip(grid[nr][nc], seed)) <= tolerance:  # same blob colour
                            seen[nr][nc] = True  # mark it
                            stack.append((nr, nc))  # visit it
            bw, bh = (cmax - cmin + 1) * step, (rmax - rmin + 1) * step  # box size in pixels
            fill = cells / ((cmax - cmin + 1) * (rmax - rmin + 1))  # how solid
            if bw >= min_px and bh >= min_px // 2 and fill >= 0.75 and bw < width * 0.95 and bh < height * 0.95:  # button-like
                found.append(FoundRegion(cmin * step, rmin * step, bw, bh, round(fill, 2)))  # keep it
    found.sort(key=lambda f: (f.y, f.x))  # reading order
    return found  # guesses for the user to confirm


def screen_from_picture(name: str, image_name: str, width: int, height: int, regions: list[FoundRegion]) -> UiScreen:  # build a screen from a picture
    screen = UiScreen(name=name, width=width, height=height, background=image_name)  # picture behind everything
    for i, reg in enumerate(regions, start=1):  # one button per found region
        screen.widgets.append(UiWidget("lv_button", name=f"btn_{i}", x=reg.x, y=reg.y, width=reg.width, height=reg.height,  # place it
                                       text=f"Button {i}", attrs={"style_bg_opa": "0"}, uncertain=True))  # transparent, flagged
    return screen  # user confirms or deletes each button


def starter_motor_screen() -> HmiProject:  # small working example: two motors, speed buttons and a slider
    p = HmiProject()  # empty design
    p.subjects["motor_left"] = Subject("motor_left", "int", 0, -100, 100)  # left motor duty in percent
    p.subjects["motor_right"] = Subject("motor_right", "int", 0, -100, 100)  # right motor duty in percent
    s = UiScreen("main", 480, 320)  # one screen
    s.widgets.append(UiWidget("lv_label", "title", 20, 12, 300, 30, "Motor control", {}))  # heading
    for i, (side, y) in enumerate((("left", 60), ("right", 170))):  # one row per motor
        subj = f"motor_{side}"  # subject name
        s.widgets.append(UiWidget("lv_label", f"lbl_{side}", 20, y, 200, 24, "", {"bind_text": subj, "bind_text-fmt": f"{side.title()} %d %%"}))  # live value
        s.widgets.append(UiWidget("lv_slider", f"sld_{side}", 20, y + 40, 300, 14, "", {"bind_value": subj, "min_value": "-100", "max_value": "100"}))  # drag to set
        s.widgets.append(UiWidget("lv_button", f"up_{side}", 340, y, 60, 50, "+10", {},  # faster
                                  [UiEvent("subject_increment_event", "clicked", {"subject": subj, "step": "10", "min_value": "-100", "max_value": "100"})]))  # +10 %
        s.widgets.append(UiWidget("lv_button", f"dn_{side}", 410, y, 60, 50, "-10", {},  # slower
                                  [UiEvent("subject_increment_event", "clicked", {"subject": subj, "step": "-10", "min_value": "-100", "max_value": "100"})]))  # -10 %
    s.widgets.append(UiWidget("lv_button", "stop", 340, 270, 130, 40, "STOP", {"style_bg_color": "0xC62828"},  # stop button
                              [UiEvent("subject_set_int_event", "clicked", {"subject": "motor_left", "value": "0"}),  # left to zero
                               UiEvent("subject_set_int_event", "clicked", {"subject": "motor_right", "value": "0"})]))  # right to zero
    p.screens["main"] = s  # add the screen
    p.start_screen = "main"  # show it first
    return p  # ready to use
