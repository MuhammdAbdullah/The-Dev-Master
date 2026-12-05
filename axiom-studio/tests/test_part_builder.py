"""Part builder tests (tested without a Windows GUI, offscreen Qt only)."""  # module purpose

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import part_builder as pb  # engine
from axiom.engines import sexpr  # KiCad file parser
from axiom.ui.context import AppContext  # shared state
from axiom.workspaces.part_builder import Workspace  # workspace
from axiom.workspaces.registry import by_id  # specs


def make_datasheet(path, pages):  # write a small text PDF by hand (base-14 Helvetica, no fonts needed on the test machine)
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", ""]  # catalog; page tree filled in below
    kids = []  # page object numbers
    for lines in pages:  # each page
        ops = "BT /F1 12 Tf 14 TL 50 800 Td " + " ".join("(" + l.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*" for l in lines) + " ET"  # text operators
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream")  # content stream
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {len(objs)} 0 R /Resources << /Font << /F1 FONT 0 R >> >> >>")  # page
        kids.append(len(objs))  # its number
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")  # font
    font = len(objs)  # font object number
    objs = [o.replace("FONT", str(font)) for o in objs]  # link pages to the font
    objs[1] = "<< /Type /Pages /Kids [" + " ".join(f"{k} 0 R" for k in kids) + f"] /Count {len(kids)} >>"  # page tree
    out, offsets = b"%PDF-1.4\n", []  # header and object offsets
    for i, o in enumerate(objs, start=1):  # each object
        offsets.append(len(out))  # where it starts
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")  # write it
    xref = len(out)  # cross-reference position
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{n:010d} 00000 n \n".encode() for n in offsets)  # table
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()  # trailer
    path.write_bytes(out)  # save
    return path  # file


def test_part_number_decoding():  # what a number alone tells us
    stm = pb.from_part_number("STM32F411CEU6")  # MCU
    assert stm.get("package") == "UFQFPN-48" and stm.values["package"].confidence == "high"  # decoded by ST rules
    assert stm.values["supply_max_v"].flagged  # typical value must be checked
    drv = pb.from_part_number("DRV8833PWPR")  # table part
    assert drv.get("package") == "HTSSOP-16" and len(drv.pins) == 17 and "pins" in drv.flagged()  # table values flagged
    res = pb.from_part_number("RC0603FR-0710KL")  # resistor
    assert res.get("package") == "CHIP-0603" and len(res.pins) == 2  # chip passive


@pytest.mark.parametrize("pn,pads", [("DRV8833", 17), ("AP2112K-3.3", 5), ("LM358DR", 8), ("NE555P", 8), ("STM32F411CEU6", 49), ("ICM-42688-P", 14), ("RC0603FR-0710KL", 2)])  # cases
def test_footprints_are_valid_and_pads_do_not_overlap(pn, pads):  # geometry sanity
    spec = pb.from_part_number(pn)  # decode
    got, _body, _kind = pb.make_pads(spec)  # pads
    assert len(got) == pads  # right count
    assert len({p.number for p in got}) == pads  # unique numbers
    for i, a in enumerate(got):  # every pair
        for b in got[i + 1:]:  # later pads
            overlap = abs(a.x - b.x) < (a.w + b.w) / 2 and abs(a.y - b.y) < (a.h + b.h) / 2  # rectangles touch
            assert not overlap, (pn, a, b)  # no shorts
    tree = sexpr.parse(pb.kicad_mod(spec))  # parses as KiCad S-expression
    assert sexpr.head(tree) == "footprint" and len(sexpr.find_all(tree, "pad")) == pads  # pads written
    sym = sexpr.parse(pb.kicad_sym(spec, "lib:fp"))  # symbol library
    assert sexpr.head(sym) == "kicad_symbol_lib"  # right file type


def test_datasheet_reading(tmp_path):  # values come with their page
    pdf = make_datasheet(tmp_path / "ds.pdf", [  # two pages
        ["ACME AX100 accelerometer", "Supply voltage 1.8 V to 3.6 V", "I2C interface, device address 0x1D"],  # page 1
        ["Package: QFN-16, 3 x 3 x 0.9 mm, 0.5 mm pitch", "Pin description", "1 VDD Power supply", "2 SCL Input clock",  # page 2
         "3 SDA I/O data", "4 GND Ground", "5 INT Output interrupt"]])  # pins
    spec = pb.read_datasheet(pb.pdf_pages(pdf), pb.PartSpec("AX100"))  # read
    assert spec.get("supply_min_v") == "1.8" and spec.get("supply_max_v") == "3.6"  # supply
    assert spec.values["supply_max_v"].source == "datasheet p.1"  # page link
    assert spec.get("i2c_address") == "0x1d" and spec.get("package") == "QFN-16"  # bus and package
    assert spec.get("body_mm") == "3x3x0.9" and spec.get("pitch_mm") == "0.5"  # size
    assert [p.name for p in spec.pins] == ["VDD", "SCL", "SDA", "GND", "INT"] and spec.pins_source == "datasheet p.2"  # pins
    assert [p.type for p in spec.pins] == ["power_in", "input", "bidirectional", "power_in", "output"]  # types
    assert "pins" in spec.flagged()  # still needs the user's check


def test_build_all_outputs(tmp_path):  # every file is written and honest
    spec = pb.from_part_number("ICM-42688-P")  # IMU
    files = pb.build_all(spec, tmp_path / "ICM-42688-P")  # write
    for role in ("step", "footprint", "symbol", "spice", "driver_h", "driver_c", "record"):  # every output
        assert files[role].exists(), role  # written
    assert files["step"].read_text().count("MANIFOLD_SOLID_BREP") == 15  # body + 14 leads
    c = files["driver_c"].read_text()  # driver
    assert "HAL_I2C_Mem_Read" in c and "WARNING: unconfirmed" in c  # I2C stub, flagged
    assert "0x47" in files["driver_h"].read_text()  # WHO_AM_I value
    assert ".subckt ICM_42688_P" in files["spice"].read_text()  # SPICE stub
    assert "Package_LGA:LGA-14" in files["symbol"].read_text()  # reviewed KiCad footprint preferred
    again = pb.PartSpec.from_json(files["record"].read_text())  # record round trip
    assert again.get("i2c_address") == "0x68" and len(again.pins) == 14  # same values


def test_workspace_flow(qtbot, tmp_path):  # look up, confirm, build, add to project
    project = Project.create(tmp_path / "p", "Parts")  # project
    ws = Workspace(by_id("parts"), AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # workspace
    qtbot.addWidget(ws)  # cleanup
    assert ws.spec.id == "parts"  # workspace spec untouched
    ws.lookup("VL53L1X")  # decode
    assert ws.values.rowCount() > 5 and not ws.btn_add.isEnabled()  # values shown, add blocked
    assert ws.add_to_project() is None  # refused while values are flagged
    ws.confirm_all()  # the user checks everything
    assert ws.btn_add.isEnabled()  # now allowed
    part = ws.add_to_project()  # add
    assert part.designator == "U1" and part.footprint == "Sensor_Distance:ST_VL53L1x"  # library footprint used
    assert project.path(part.model_3d).exists() and project.model.part_by_designator("U1")  # files and model
    assert ws.tree.topLevelItemCount() == 1  # library shows it
    project.undo.undo()  # one undo step
    assert not project.model.part_by_designator("U1")  # removed
