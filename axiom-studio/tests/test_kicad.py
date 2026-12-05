"""Tests for the KiCad adapter: S-expressions, schematic/board reading, model sync and write-back."""  # module purpose

import shutil  # copy fixtures
from pathlib import Path  # paths

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.engines import kicad, sexpr  # adapter under test

FIX = Path(__file__).parent / "fixtures"  # fixture folder


def test_sexpr_round_trip():  # parse -> dump -> parse gives the same tree
    text = (FIX / "led.kicad_sch").read_text()  # fixture text
    tree = sexpr.parse(text)  # parse
    again = sexpr.parse(sexpr.dump(tree))  # dump and parse again
    assert again == tree  # identical
    assert isinstance(sexpr.find(tree, "paper")[1], str) and not isinstance(sexpr.find(tree, "paper")[1], sexpr.Sym)  # quoted stays quoted


def test_sexpr_escapes():  # quotes and backslashes survive
    tree = [sexpr.Sym("property"), "Note", 'He said "hi"\\ok']  # tricky string
    assert sexpr.parse(sexpr.dump(tree)) == tree  # unchanged


def test_read_schematic():  # symbols, labels and wires are found
    info = kicad.read_schematic(FIX / "led.kicad_sch")  # parse fixture
    refs = {s.reference: s for s in info.symbols}  # by reference
    assert refs["R1"].value == "330"  # value read
    assert refs["R1"].footprint.startswith("Resistor_SMD")  # footprint read
    assert refs["#PWR01"].power  # power symbol recognised
    assert ("label", "LED_STATUS") in info.labels  # local label
    assert ("global_label", "MOTOR_L_IN1") in info.labels  # global label
    assert info.wires == 1  # one wire


def test_read_pcb():  # footprints, nets, outline, layers
    info = kicad.read_pcb(FIX / "buggy.kicad_pcb")  # parse fixture
    refs = {f.reference: f for f in info.footprints}  # by reference
    assert refs["R1"].at == (120.5, 80.25, 90.0)  # KiCad 8 property style
    assert refs["U1"].value == "STM32F411CEU6"  # KiCad 6/7 fp_text style
    assert "MOTOR_L_IN1" in info.nets  # nets read
    assert info.outline_mm == (50.0, 40.0, 150.0, 120.0)  # board outline
    assert info.copper_layers == 4  # 4-layer board


def test_import_then_export_round_trip(tmp_path):  # KiCad -> model -> KiCad
    p = Project.create(tmp_path / "proj", "LED")  # new project
    sch = p.path("pcb/led.kicad_sch")  # copy into the project
    shutil.copy(FIX / "led.kicad_sch", sch)  # copy fixture
    report = kicad.import_schematic(p, sch)  # import
    assert set(report.added) >= {"R1", "R2", "LED_STATUS", "MOTOR_L_IN1"}  # parts and signals added
    assert p.model.part_by_designator("#PWR01") is None  # power symbol skipped
    assert p.model.files["kicad_sch"] == "pcb/led.kicad_sch"  # file remembered
    again = kicad.import_schematic(p, sch)  # import again
    assert again.added == [] and again.unchanged == 2  # nothing duplicated
    p.model.part_by_designator("R1").value = "470"  # change value in Axiom
    sig = p.model.signal_by_name("LED_STATUS")  # the label's signal
    p.cmd_rename_signal(sig.id, "LED_RUN")  # rename once in Axiom
    changes = kicad.export_to_schematic(p, sch)  # write back to KiCad
    assert "R1: Value = 470" in changes  # value written
    assert "label LED_STATUS -> LED_RUN" in changes  # label renamed
    info = kicad.read_schematic(sch)  # read the written file
    assert {s.reference: s.value for s in info.symbols}["R1"] == "470"  # KiCad file updated
    assert ("label", "LED_RUN") in info.labels  # label updated
    p.undo.undo()  # undo the rename
    p.undo.undo()  # undo the second import (empty) or first import step


def test_import_is_one_undo_step(tmp_path):  # whole import undone with one Ctrl Z
    p = Project.create(tmp_path / "proj", "LED")  # new project
    kicad.import_schematic(p, FIX / "led.kicad_sch")  # import
    assert p.model.part_by_designator("R1")  # imported
    p.undo.undo()  # one undo
    assert not p.model.parts and not p.model.signals  # everything gone


def test_new_kicad_project_is_readable(tmp_path):  # files we create can be read back
    files = kicad.new_kicad_project(tmp_path / "board", "rb1", (120, 90))  # create project
    assert kicad.read_schematic(files["sch"]).symbols == []  # empty schematic parses
    assert kicad.read_pcb(files["pcb"]).outline_mm == (0.0, 0.0, 120.0, 90.0)  # outline written


def test_cli_commands_and_missing_engine(tmp_path):  # command lines are right; missing KiCad gives a clear error
    cli = kicad.KiCadCli(exe=None)  # pretend not installed
    cli.exe = None  # make sure
    assert cli.command("sch", "erc")[1:] == ["sch", "erc"]  # arguments kept
    with pytest.raises(RuntimeError, match="kicad-cli was not found"):  # clear message
        cli.erc(FIX / "led.kicad_sch", tmp_path / "erc.json")  # try to run


def test_parse_check_report(tmp_path):  # ERC JSON report rows
    report = tmp_path / "erc.json"  # fake report in kicad-cli's format
    report.write_text('{"sheets":[{"path":"/","violations":[{"severity":"error","description":"Pin not connected","items":[{"description":"Symbol R2 Pin 1"}]}]}]}')  # one violation
    rows = kicad.parse_check_report(report)  # parse it
    assert rows == [("error", "Pin not connected Symbol R2 Pin 1")]  # one row


@pytest.mark.skipif(not kicad.KiCadCli().available, reason="kicad-cli not installed here")  # real engine only
def test_real_kicad_cli_erc(tmp_path):  # runs only where KiCad is installed
    out = kicad.KiCadCli().erc(FIX / "led.kicad_sch", tmp_path / "erc.json")  # real ERC
    assert out.exists()  # report written
