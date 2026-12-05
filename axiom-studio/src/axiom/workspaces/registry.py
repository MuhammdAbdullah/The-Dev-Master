"""The list of workspaces, their groups, colours and shortcuts (no Qt needed)."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass, field  # simple records

GROUPS = ("Start", "Electronics", "Automation", "Mechanical", "Verify and build")  # rail groups in order


@dataclass(frozen=True)  # immutable record
class WorkspaceSpec:  # describes one workspace on the rail
    id: str  # short id used in code and saved state
    title: str  # name shown to the user
    group: str  # rail group
    hue: str  # workspace colour (rail bar, badge, selection only)
    icon: str  # short glyph shown on the rail (our own, no vendor icons)
    engines: tuple[str, ...]  # open-source engines behind it
    feels_like: str = ""  # layout conventions it follows (layout only, never branding)
    status: str = "planned"  # planned, skeleton, partial, working
    module: str = ""  # Python module with the workspace widget, empty for the placeholder
    tags: tuple[str, ...] = field(default_factory=tuple)  # extra words for the switcher filter


WORKSPACES: tuple[WorkspaceSpec, ...] = (  # every workspace in rail order
    WorkspaceSpec("hub", "Project hub", "Start", "#7DD8F5", "⌂", ("Brief assistant", "Templates"), status="partial", module="axiom.workspaces.hub"),  # start page
    WorkspaceSpec("pcb", "Circuit and PCB", "Electronics", "#4CC9F0", "▦", ("KiCad",), "Altium / OrCAD layout", status="partial", module="axiom.workspaces.pcb", tags=("schematic", "board", "kicad")),  # schematic and board
    WorkspaceSpec("sim", "Circuit simulation", "Electronics", "#4CC9F0", "∿", ("ngspice", "Xyce"), "LTspice / Proteus layout", status="partial", module="axiom.workspaces.circuit_sim", tags=("spice", "filter", "ac", "transient")),  # SPICE
    WorkspaceSpec("firmware", "Firmware and MCU", "Electronics", "#A78BFA", "⌘", ("GCC Arm", "SDCC", "OpenOCD", "GDB", "Renode"), "STM32CubeIDE layout", status="partial", module="axiom.workspaces.firmware", tags=("stm32", "debug", "flash")),  # firmware
    WorkspaceSpec("hmi", "Touchscreen designer", "Electronics", "#F472B6", "▣", ("LVGL 9.4 XML",), "Panel HMI editor layout", status="partial", module="axiom.workspaces.touchscreen", tags=("lvgl", "screen", "hmi", "motor")),  # HMI
    WorkspaceSpec("si", "Signal integrity and EMC", "Electronics", "#E879F9", "≋", ("openEMS", "FastHenry2", "scikit-rf (optional)"), "Stack-up and net-check layout", status="partial", module="axiom.workspaces.signal_integrity", tags=("emc", "impedance", "crosstalk", "eye")),  # SI/EMC
    WorkspaceSpec("wiring", "Electrical drawing and panel", "Automation", "#4ADE80", "⚡", ("QElectroTech", "FreeCAD"), "EPLAN-style layout", status="partial", module="axiom.workspaces.electrical", tags=("panel", "wires", "qet", "terminals")),  # wiring
    WorkspaceSpec("plc", "PLC programming", "Automation", "#4ADE80", "≡", ("Axiom IEC 61131-3 runtime", "MatIEC", "Snap7", "pycomm3 / libplctag", "MC protocol", "FINS"), "TIA Portal / Studio 5000 layout", status="partial", module="axiom.workspaces.plc", tags=("ladder", "iec 61131", "st", "sfc", "fbd", "il", "openplc")),  # PLC
    WorkspaceSpec("fluid", "Fluid power", "Automation", "#7C9BFF", "◉", ("Hopsan", "OpenModelica"), "Fluid circuit simulator layout", status="partial", module="axiom.workspaces.fluid_power", tags=("hydraulic", "pneumatic", "press")),  # fluid power
    WorkspaceSpec("factory", "Factory scene", "Automation", "#84CC16", "▤", ("Axiom factory simulator (Open Industry Project style)",), "Factory I/O layout", status="partial", module="axiom.workspaces.factory", tags=("conveyor", "pusher", "sensor")),  # factory
    WorkspaceSpec("links", "System links and comms", "Automation", "#C4B5FD", "⇄", ("Modbus TCP/RTU (own, OpenPLC map)", "asyncua OPC UA", "IO-Link"), status="partial", module="axiom.workspaces.links", tags=("modbus", "opc ua", "io-link")),  # links
    WorkspaceSpec("hwlink", "Hardware link", "Automation", "#F87171", "⚯", ("Modbus TCP/RTU (own)", "Snap7", "asyncua OPC UA", "pycomm3 EtherNet/IP"), "Factory I/O drivers layout", status="partial", module="axiom.workspaces.hardware_link", tags=("hil", "real plc", "monitor", "i/o", "s7", "modbus")),  # real PLC / I/O link
    WorkspaceSpec("cad", "Mechanical CAD", "Mechanical", "#F5A524", "◆", ("FreeCAD", "OpenCASCADE", "KiCad StepUp"), "SolidWorks layout", status="partial", module="axiom.workspaces.cad", tags=("3d", "part", "assembly")),  # CAD
    WorkspaceSpec("analysis", "Analysis", "Mechanical", "#F97316", "△", ("CalculiX", "Elmer", "OpenFOAM", "SU2", "Gmsh", "Netgen"), "Simulation study-tree layout", status="partial", module="axiom.workspaces.analysis", tags=("fem", "cfd", "thermal", "stress")),  # FEM/CFD
    WorkspaceSpec("robotics", "Robotics", "Mechanical", "#38BDF8", "⚙", ("ROS 2 Jazzy", "Gazebo Harmonic", "MoveIt 2"), "RViz / Gazebo layout", status="partial", module="axiom.workspaces.robotics", tags=("urdf", "ros")),  # robotics
    WorkspaceSpec("instruments", "Virtual instruments", "Verify and build", "#FB923C", "◎", ("ngspice", "sigrok decoders"), status="partial", module="axiom.workspaces.instruments", tags=("scope", "multimeter", "clamp", "logic", "insulation")),  # instruments
    WorkspaceSpec("docs", "Documents and manufacturing", "Verify and build", "#7DD8F5", "▥", ("KiCad", "FreeCAD TechDraw"), "Drawing and BOM manager layout", status="partial", module="axiom.workspaces.documents", tags=("bom", "drawings", "gerber", "pdf", "exploded")),  # documents
    WorkspaceSpec("parts", "Part builder", "Verify and build", "#FACC15", "✚", ("KiCad libraries", "ngspice", "FreeCAD"), "Library manager layout", status="partial", module="axiom.workspaces.part_builder", tags=("symbol", "footprint", "datasheet", "library")),  # part builder
)  # end of workspace list


def by_id(workspace_id: str) -> WorkspaceSpec:  # look up a workspace by id
    for spec in WORKSPACES:  # check each workspace
        if spec.id == workspace_id:  # match
            return spec  # found
    raise KeyError(workspace_id)  # unknown id


def shortcut_for(workspace_id: str) -> str | None:  # Ctrl+1 .. Ctrl+9 for the first nine workspaces
    ids = [w.id for w in WORKSPACES]  # rail order
    index = ids.index(workspace_id)  # position on the rail
    return f"Ctrl+{index + 1}" if index < 9 else None  # only nine number keys


def filter_workspaces(text: str) -> list[WorkspaceSpec]:  # used by the Ctrl Tab switcher
    words = text.lower().split()  # each typed word must match
    result = []  # matching workspaces
    for spec in WORKSPACES:  # check each workspace
        hay = " ".join((spec.title, spec.group, *spec.engines, *spec.tags)).lower()  # searchable text
        if all(word in hay for word in words):  # every word found
            result.append(spec)  # keep it
    return result  # in rail order
