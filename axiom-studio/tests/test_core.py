"""Tests for the shared project model, undo, navigation and settings."""  # module purpose

import json  # read saved files

import pytest  # test framework

from axiom.core.model import Part, PinAssignment, Signal, SystemModel  # model records
from axiom.core.navigation import NavigationHistory, SelectionItem  # navigation
from axiom.core.project import MODEL_FILE, Project  # project folder
from axiom.core.settings import ApiKeyStore, Settings, mask_key  # settings


def test_rename_signal_changes_every_view():  # one object, every view sees the new name
    m = SystemModel()  # empty model
    s = m.add_signal(Signal("sig-1", "PRESS_START"))  # add a signal
    m.add_part(Part("u1", "U1", "STM32F411"))  # add an MCU
    m.assign_pin(PinAssignment("sig-1", "u1", "PA0"))  # wire the signal to a pin
    seen = []  # collect change events
    m.changed.connect(lambda kind, oid: seen.append((kind, oid)))  # listen like a workspace would
    m.rename_signal("sig-1", "START_BTN")  # rename once
    assert m.signal_by_name("START_BTN") is s  # same object, new name
    assert m.pins_for_part("u1")[0].signal_id == "sig-1"  # pin still points to the same signal
    assert ("signal", "sig-1") in seen  # listeners were told


def test_rename_refuses_duplicate():  # two signals cannot share a name
    m = SystemModel()  # empty model
    m.add_signal(Signal("a", "A"))  # first signal
    m.add_signal(Signal("b", "B"))  # second signal
    with pytest.raises(ValueError):  # renaming B to A must fail
        m.rename_signal("b", "A")  # attempt the clash


def test_project_save_open_round_trip(tmp_path):  # save then open gives the same model
    p = Project.create(tmp_path / "buggy", "Robot buggy RB-1")  # new project folder
    p.cmd_add_part(Part("u1", "U1", "STM32F411CEU6"))  # add a part through undo
    p.model.add_signal(Signal("s1", "MOTOR_L_PWM"))  # add a signal
    p.save()  # write to disk
    data = json.loads((tmp_path / "buggy" / MODEL_FILE).read_text())  # read raw JSON
    assert data["name"] == "Robot buggy RB-1"  # name saved
    q = Project.open(tmp_path / "buggy")  # open it again
    assert q.model.part_by_designator("U1").value == "STM32F411CEU6"  # part survived
    assert (tmp_path / "buggy" / "firmware").is_dir()  # standard folders exist


def test_undo_redo_and_macro(tmp_path):  # undo one step, and a macro as one step
    p = Project.create(tmp_path / "p", "P")  # new project
    p.cmd_add_part(Part("r1", "R1", "10k"))  # first change
    assert "r1" in p.model.parts  # applied
    p.undo.undo()  # undo it
    assert "r1" not in p.model.parts  # reversed
    p.undo.redo()  # redo it
    assert "r1" in p.model.parts  # back again
    p.undo.begin_macro("Assistant: add two resistors")  # group the next changes
    p.cmd_add_part(Part("r2", "R2", "1k"))  # change one
    p.cmd_add_part(Part("r3", "R3", "2k"))  # change two
    p.undo.end_macro()  # close the group
    assert p.undo.history()[-1] == "Assistant: add two resistors"  # one named step
    p.undo.undo()  # one Ctrl Z
    assert "r2" not in p.model.parts and "r3" not in p.model.parts  # both gone
    assert "r1" in p.model.parts  # earlier change untouched


def test_navigation_back_forward():  # browser-style history
    nav = NavigationHistory("hub")  # start at the hub
    r1 = SelectionItem("part", "r1", "R1")  # carried selection
    nav.go("pcb", r1)  # go to PCB with R1
    nav.go("cad", r1)  # go to CAD carrying R1
    assert nav.back().workspace == "pcb"  # back to PCB
    assert nav.back().workspace == "hub"  # back to hub
    assert not nav.can_back()  # nothing further back
    assert nav.forward().workspace == "pcb"  # forward again
    nav.go("firmware")  # a new move
    assert not nav.can_forward()  # forward list is dropped


def test_settings_and_budget(tmp_path):  # settings save, load and budget states
    s = Settings(ai_monthly_limit_usd=10, ai_spent_this_month_usd=8.5)  # 85 % used
    assert s.ai_budget_state() == "warn"  # warning at 80 %
    s.ai_spent_this_month_usd = 10  # 100 % used
    assert s.ai_budget_state() == "paused"  # paused at 100 %
    s.save(tmp_path)  # write the file
    assert "sk-" not in (tmp_path / "settings.json").read_text()  # no key in the file
    assert Settings.load(tmp_path).ai_monthly_limit_usd == 10  # value survived


def test_api_key_memory_fallback():  # key store without a keychain
    store = ApiKeyStore(use_keyring=False)  # memory only
    store.set("anthropic", "sk-ant-api03-abcdefghijklmnop")  # store a fake key
    assert store.get("anthropic").startswith("sk-ant")  # read it back
    assert mask_key(store.get("anthropic")) == "sk-ant-…mnop"  # only ends shown
    store.clear("anthropic")  # delete it
    assert store.get("anthropic") is None  # gone


def test_discovery_finds_bundled_cmd_wrappers(tmp_path, monkeypatch):  # engines\wsl\bin\ros2.cmd (ROS 2 in WSL 2) is found like an .exe
    from axiom.engines import discovery  # engine finder
    (tmp_path / "wsl" / "bin").mkdir(parents=True)  # bundled WSL wrapper folder
    (tmp_path / "wsl" / "bin" / "ros2.cmd").write_text("@echo off\n")  # wrapper
    (tmp_path / "wsl" / "bin" / "ros2-extra.cmd").write_text("@echo off\n")  # similar name that must not match
    monkeypatch.setenv("AXIOM_ENGINES_DIR", str(tmp_path))  # point discovery at it
    assert discovery.find_engine("ros2") == str(tmp_path / "wsl" / "bin" / "ros2.cmd")  # exact wrapper found
