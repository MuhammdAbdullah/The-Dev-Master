"""Built-in assistant tools and per-workspace help. Importing this package registers them in tools.REGISTRY."""  # package purpose

from __future__ import annotations  # allow modern type hints

from ..tools import REGISTRY, WorkspaceHelp  # registry and help record
from . import automation, build, common, electronics, mechanical  # noqa: F401  importing registers every tool

HELP = (  # guidance and suggestion chips per workspace id
    WorkspaceHelp("hub", "The user is on the Project hub. Help with the brief, the overall system and which workspace to use next.",  # hub
                  ("Summarise this project", "Check the MCU pin map for clashes", "What is still missing for RB-1?")),  # chips
    WorkspaceHelp("pcb", "Schematic changes go into the shared model (parts, signals, pin map). The KiCad files are updated when the user syncs; say so.",  # PCB
                  ("Add a status LED on a free GPIO", "Review the selected part", "Fill missing footprints")),  # chips
    WorkspaceHelp("sim", "Write complete ngspice netlists with analysis lines. Ideal sources and parts lower fidelity; say what is not modelled.",  # simulation
                  ("Set up a transient run of this circuit", "Make a 1 kHz RC low-pass and an AC sweep", "Explain the last result")),  # chips
    WorkspaceHelp("instruments", "Instruments measure the circuit from Circuit simulation. Propose netlist changes there; never claim a reading is a calibrated measurement.",  # instruments
                  ("Add a 10 kHz square source for the scope",)),  # chips
    WorkspaceHelp("firmware", "Write STM32 HAL C that uses the pin names from pins.h. Never flash or debug real hardware; the user presses Flash.",  # firmware
                  ("Write a PWM motor driver for the pins in pins.h", "Add a UART log of the encoder counts", "Explain pins.h")),  # chips
    WorkspaceHelp("hmi", "Touchscreen screens are LVGL 9.4 XML files in hmi/. Never start a motor; the user does.",  # HMI
                  ("Draft a start/stop screen in hmi/",)),  # chips
    WorkspaceHelp("plc", "Write IEC 61131-3 Structured Text (or IL). Use the tag table; propose tags before code that uses them. Downloading to a real PLC is always the user's own step.",  # PLC
                  ("Write a conveyor start/stop with latch in ST", "Add tags for a pusher cylinder", "Explain the Main program")),  # chips
    WorkspaceHelp("factory", "The factory scene is driven by the PLC program. Suggest PLC changes from here; edit them in PLC programming.", ("Why does the pusher not fire?",)),  # factory
    WorkspaceHelp("links", "Links map PLC tags to Modbus, OPC UA and IO-Link. Read the PLC program for addresses.", ("List the Modbus map of the PLC tags",)),  # links
    WorkspaceHelp("wiring", "Electrical drawings and panels come from QElectroTech files. Review and explain; edits are drawn by hand.", ("Review the panel BOM",)),  # wiring
    WorkspaceHelp("fluid", "Fluid power circuits are edited by hand. Explain and review; never claim a circuit is safe.", ("Explain the press circuit",)),  # fluid
    WorkspaceHelp("cad", "Only the parametric chassis parameters can be changed by the assistant. The user presses Rebuild.",  # CAD
                  ("Make the board holes fit M2.5 screws", "Widen the plate to 110 mm", "Check the board fits between the wheels")),  # chips
    WorkspaceHelp("analysis", "Set up studies from the examples and say which assumptions matter. Results are estimates with stated limits, never a safety approval.",  # analysis
                  ("Add a static study of the chassis with 20 N", "Add a thermal study for a 5 W regulator", "Which study is out of date?")),  # chips
    WorkspaceHelp("si", "Signal integrity and EMC checks are early estimates. Explain them; never call a board compliant.", ("Explain the impedance check",)),  # SI
    WorkspaceHelp("robotics", "The robot model comes from CAD mass properties. Explain URDF and ROS 2 set-up; write firmware or notes when asked.", ("Explain the robot links",)),  # robotics
    WorkspaceHelp("docs", "BOM lines come from part fields. Fill MPN, manufacturer and source with set_part_fields; add bought-in items with add_parts.",  # documents
                  ("Fill missing MPNs for the passives", "Add M3 screws as bought-in parts", "Which BOM lines have no MPN?")),  # chips
    WorkspaceHelp("parts", "Look up a part first, then propose a build. Every value you add is flagged for the user to confirm in the Part builder.",  # part builder
                  ("Build the VL53L1X", "Look up TMP117 and say what needs checking")),  # chips
)  # end of help

for _h in HELP:  # each help entry
    REGISTRY.add_help(_h)  # register it
