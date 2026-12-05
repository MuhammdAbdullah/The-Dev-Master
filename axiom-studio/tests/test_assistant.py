"""Assistant tests: change sets, per-workspace tools, the tool loop with a fake model, cost tracking and the panel. No network, no key."""  # module purpose

import datetime  # fixed dates for the usage tracker
import json  # files

import pytest  # test framework

from axiom.assistant.agent import Agent, AssistantContext  # tool loop
from axiom.assistant.changeset import ChangeOp, ChangeSet  # proposals
from axiom.assistant.env import AssistantEnv  # project access
from axiom.assistant.llm import AnthropicClient, FakeClient, redact  # model clients
from axiom.assistant.tools import REGISTRY, check_input  # tools
from axiom.assistant.usage import Usage, UsageTracker  # cost
from axiom.core.model import Part  # model record
from axiom.core.project import Project  # projects
from axiom.core.settings import Settings  # settings


@pytest.fixture  # fresh project per test
def env(tmp_path):  # environment without a window
    project = Project.create(tmp_path / "proj", "Bench")  # new project
    project.model.add_part(Part("u1", "U1", "STM32F411CEU6", "Package_QFP:LQFP-48"))  # MCU
    project.model.add_part(Part("r1", "R1", "10k", "Resistor_SMD:R_0603"))  # resistor
    return AssistantEnv(project)  # environment


def ctx_for(wid: str, title: str = "") -> AssistantContext:  # context for a workspace id
    return AssistantContext(title or wid, [], {"name": "Bench"}, wid)  # context


def call(tool_name: str, **inp) -> dict:  # scripted tool call
    return {"name": tool_name, "input": inp}  # call dict


# ---- change sets ---------------------------------------------------------------------------------

def test_changeset_applies_as_one_undo_step(env):  # several ops, one Ctrl Z
    cs = ChangeSet("LED", [ChangeOp("add_part", {"designator": "D1", "value": "LED"}), ChangeOp("add_signal", {"name": "LED_STATUS"}),  # ops
                           ChangeOp("assign_pin", {"signal": "LED_STATUS", "designator": "U1", "pin": "PC13"}),  # pin
                           ChangeOp("set_part_fields", {"designator": "R1", "mpn": "RC0603FR-0710KL", "source": "PCB"})])  # BOM field
    assert cs.validate(env) == []  # valid (signal added earlier in the same set)
    cs.apply(env)  # apply
    m = env.model  # short name
    assert m.part_by_designator("D1") and m.signal_by_name("LED_STATUS") and m.parts["r1"].props["mpn"] == "RC0603FR-0710KL"  # all applied
    assert env.project.undo.history()[-1] == "Assistant: LED"  # one named step
    env.project.undo.undo()  # one Ctrl Z
    assert not m.part_by_designator("D1") and not m.signal_by_name("LED_STATUS") and "mpn" not in m.parts["r1"].props and not m.pins  # all gone


def test_changeset_refuses_hardware_and_bad_ops(env):  # validation blocks Apply
    assert ChangeSet("x", [ChangeOp("finding", {"text": "please flash the board now"})]).validate(env)  # hardware words refused
    assert ChangeSet("x", [ChangeOp("add_part", {"designator": "R1"})]).validate(env) == ["R1 already exists"]  # duplicate
    assert ChangeSet.from_json({"ops": [{"op": "format_disk", "args": {}}]}).ops == []  # unknown ops never reach the preview
    bad = ChangeSet("x", [ChangeOp("assign_pin", {"signal": "NOPE", "designator": "U1", "pin": "PA1"})])  # missing signal
    with pytest.raises(ValueError):  # apply refuses
        bad.apply(env)  # nothing changes
    assert env.project.undo.history() == []  # no step recorded


def test_write_file_is_sandboxed_and_undoable(env):  # files only in allowed folders, undo restores
    assert ChangeSet("x", [ChangeOp("write_file", {"path": "../evil.c", "text": "x"})]).validate(env)  # escape refused
    assert ChangeSet("x", [ChangeOp("write_file", {"path": "project.axiom.json", "text": "{}"})]).validate(env)  # model file refused
    assert ChangeSet("x", [ChangeOp("write_file", {"path": "pcb/board.kicad_pcb", "text": ""})]).validate(env)  # outside writable folders
    target = env.path("firmware/main.c")  # file
    target.parent.mkdir(parents=True, exist_ok=True)  # folder
    target.write_text("int main(void){return 0;}\n")  # old text
    cs = ChangeSet("fw", [ChangeOp("write_file", {"path": "firmware/main.c", "text": "int main(void){for(;;){}}\n"})])  # new text
    assert "-int main(void){return 0;}" in cs.ops[0].detail(env)  # preview is a diff
    cs.apply(env)  # apply
    assert "for(;;)" in target.read_text()  # written
    env.project.undo.undo()  # Ctrl Z
    assert target.read_text() == "int main(void){return 0;}\n"  # restored


# ---- tool registry -----------------------------------------------------------------------------

def test_tools_are_registered_per_workspace():  # each workspace gets its own set
    names = lambda w: {t.name for t in REGISTRY.for_workspace(w)}  # helper
    assert {"plc_write_block", "plc_set_tags"} <= names("plc") and "plc_write_block" not in names("cad")  # PLC only in PLC
    assert {"cad_set_parameters"} <= names("cad") and {"analysis_add_study"} <= names("analysis")  # mechanical
    assert {"fw_write_source"} <= names("firmware") and {"sim_set_netlist"} <= names("sim")  # electronics
    assert {"parts_build", "parts_lookup"} <= names("parts") and {"docs_get_bom"} <= names("docs")  # build
    assert {"project_overview", "describe_change", "add_parts"} <= names("robotics")  # common tools everywhere
    assert check_input(REGISTRY.get("add_parts").input_schema, {"parts": [{"designator": "R2", "colour": "red"}]})  # unknown field caught


# ---- the tool loop -----------------------------------------------------------------------------

def test_agent_reads_then_proposes_without_changing_anything(env, tmp_path):  # full loop with a fake model
    client = FakeClient([  # scripted turns
        {"text": "Let me look.", "tool_calls": [call("project_overview"), call("pcb_check_pin_map")]},  # two reads in one turn
        {"tool_calls": [call("add_parts", parts=[{"designator": "D1", "value": "LED red", "footprint": "LED_SMD:LED_0603"}, {"designator": "R5", "value": "1k"}]),  # parts
                        call("add_signals", signals=[{"name": "LED_STATUS"}]),  # signal
                        call("assign_pins", pins=[{"signal": "LED_STATUS", "designator": "U1", "pin": "PC13"}]),  # pin (signal from the call before)
                        call("describe_change", title="Add status LED", limits="1k assumes a 2 V red LED at 3.3 V")]},  # title
        {"text": "Queued an LED on PC13 with a 1k resistor. Check the LED colour."},  # final reply
    ])  # end turns
    tracker = UsageTracker(Settings(), tmp_path / "settings", datetime.date(2026, 12, 5))  # cost tracking
    result = Agent(client, env, tracker).run("add a status LED", ctx_for("pcb", "Circuit and PCB"))  # run
    cs = result.change_set  # proposal
    assert [o.op for o in cs.ops] == ["add_part", "add_part", "add_signal", "assign_pin"]  # queued in order
    assert cs.title == "Add status LED" and "2 V" in cs.limits and "PC13" in cs.message  # title, limits, reply
    assert env.model.part_by_designator("D1") is None  # nothing changed before Apply
    first = client.requests[0]  # first request
    assert "pcb_check_pin_map" in first["tools"] and "plc_write_block" not in first["tools"]  # workspace tools only
    assert '"workspace_id": "pcb"' in first["messages"][0]["content"]  # context sent
    results = client.requests[1]["messages"][-1]["content"]  # tool results of turn one
    assert [r["type"] for r in results] == ["tool_result", "tool_result"] and "STM32F411CEU6" in results[0]["content"]  # both results in one message
    assert result.rounds == 3 and result.cost_usd > 0 and tracker.current().requests == 3  # usage tracked
    cs.apply(env)  # user presses Apply
    assert env.model.part_by_designator("D1") and env.project.undo.history()[-1] == "Assistant: Add status LED"  # one step


def test_agent_gets_errors_back_and_can_fix_them(env):  # a refused proposal is reported to the model, not queued
    client = FakeClient([  # scripted turns
        {"tool_calls": [call("assign_pins", pins=[{"signal": "GHOST", "designator": "U1", "pin": "PA0"}])]},  # bad: signal missing
        {"tool_calls": [call("add_signals", signals=[{"name": "GHOST"}]), call("assign_pins", pins=[{"signal": "GHOST", "designator": "U1", "pin": "PA0"}])]},  # fixed
        {"text": "Done."},  # final
    ])  # end turns
    result = Agent(client, env).run("put GHOST on PA0", ctx_for("pcb"))  # run
    err = client.requests[1]["messages"][-1]["content"][0]  # first tool result
    assert err["is_error"] and "Not queued" in err["content"]  # error returned
    assert [o.op for o in result.change_set.ops] == ["add_signal", "assign_pin"]  # only the fixed version queued


def test_agent_refuses_tools_from_other_workspaces(env):  # PLC tools are not callable from CAD
    client = FakeClient([{"tool_calls": [call("plc_write_block", name="X", kind="PROGRAM", language="ST", body="")]}, {"text": "ok"}])  # wrong tool
    result = Agent(client, env).run("x", ctx_for("cad"))  # run
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"] and not result.change_set.ops  # refused


def test_plc_tools_compile_apply_and_undo(env):  # tags + ST block through the shared PLC session
    from axiom.engines.plc_project import PLC_FILE  # PLC file
    client = FakeClient([  # scripted turns
        {"tool_calls": [call("plc_set_tags", tags=[{"name": "Start_PB", "type": "BOOL", "address": "%IX0.0"}, {"name": "Stop_PB", "type": "BOOL", "address": "%IX0.1"},  # inputs
                                                     {"name": "Conveyor", "type": "BOOL", "address": "%QX0.0"}])]},  # output
        {"tool_calls": [call("plc_write_block", name="Main", kind="PROGRAM", language="ST", body="Conveyor := (Start_PB OR Conveyor) AND NOT Stop_PB")]},  # bad: missing ;
        {"tool_calls": [call("plc_write_block", name="Main", kind="PROGRAM", language="ST", body="Conveyor := (Start_PB OR Conveyor) AND NOT Stop_PB;")]},  # fixed
        {"text": "Latch written."},  # final
    ])  # end turns
    result = Agent(client, env).run("conveyor latch", ctx_for("plc"))  # run
    assert client.requests[2]["messages"][-1]["content"][0]["is_error"]  # compile error went back to the model
    ops = result.change_set.ops  # queued
    assert [o.op for o in ops] == ["plc_project"]  # newest PLC state replaces the older one
    assert "Main" in ops[0].detail(env) and "Conveyor :=" in ops[0].detail(env)  # preview shows the code
    sess = env.plc_session()  # shared session
    assert sess.plc.pou("Main") is None  # nothing changed yet
    result.change_set.apply(env)  # Apply
    assert sess.plc.pou("Main") and sess.plc.tag("Conveyor").address == "%QX0.0" and env.path(PLC_FILE).exists()  # applied and saved
    env.project.undo.undo()  # Ctrl Z
    assert sess.plc.pou("Main") is None and sess.plc.tag("Conveyor") is None  # restored


def test_firmware_cad_analysis_and_parts_ops(env):  # each workspace's file op applies and undoes
    client = FakeClient([  # scripted turns
        {"tool_calls": [call("fw_write_source", path="led.c", text="#include <stdint.h>\nvoid led_on(void) {}\n")]},  # firmware
        {"text": "ok"},  # final
    ])  # end turns
    fw = Agent(client, env).run("led driver", ctx_for("firmware")).change_set  # firmware proposal
    assert fw.ops[0].args["path"] == "firmware/led.c"  # placed in firmware/
    fw.apply(env)  # apply
    assert env.path("firmware/led.c").exists()  # written
    env.project.undo.undo()  # undo
    assert not env.path("firmware/led.c").exists()  # removed
    cad = Agent(FakeClient([{"tool_calls": [call("cad_set_parameters", params={"hole_d": 2.7}, summary="M2.5 holes")]}, {"text": "ok"}]), env).run("m2.5", ctx_for("cad")).change_set  # CAD proposal
    cad.apply(env)  # apply
    assert json.loads(env.path("cad/chassis_params.json").read_text())["hole_d"] == 2.7  # saved
    env.project.undo.undo()  # undo
    assert not env.path("cad/chassis_params.json").exists()  # back to defaults
    bad = FakeClient([{"tool_calls": [call("cad_set_parameters", params={"wheel_cut_depth": 60}, summary="deep")]}, {"text": "no"}])  # impossible plate
    assert not Agent(bad, env).run("x", ctx_for("cad")).change_set.ops and bad.requests[1]["messages"][-1]["content"][0]["is_error"]  # refused
    ana = Agent(FakeClient([{"tool_calls": [call("analysis_add_study", kind="static", name="Plate load", force_n=20, material="Aluminium 6061-T6")]}, {"text": "ok"}]), env).run("x", ctx_for("analysis")).change_set  # study
    ana.apply(env)  # apply
    saved = json.loads(env.path("analysis/studies.json").read_text())  # file
    assert saved[0]["name"] == "Plate load" and saved[0]["loads"][0]["vector"][2] == -20.0  # set up
    part = Agent(FakeClient([{"tool_calls": [call("parts_build", part_number="TMP117", values={"i2c_address": "0x48"})]}, {"text": "ok"}]), env).run("x", ctx_for("parts")).change_set  # part
    assert "Needs your check" in part.ops[0].detail(env)  # flagged values shown
    part.apply(env)  # apply
    rec = json.loads(env.path("parts/TMP117/part.json").read_text())  # built record
    assert rec["values"]["i2c_address"]["confidence"] == "low"  # AI value stays flagged
    env.project.undo.undo()  # undo
    assert not env.path("parts/TMP117").exists()  # removed


def test_bom_fields_reach_the_bom(env):  # docs workspace: set MPN, BOM shows it
    from axiom.engines.manufacturing import build_bom  # BOM builder
    cs = Agent(FakeClient([{"tool_calls": [call("set_part_fields", designator="R1", mpn="RC0603FR-0710KL", manufacturer="Yageo")]}, {"text": "ok"}]), env).run("x", ctx_for("docs")).change_set  # proposal
    cs.apply(env)  # apply
    line = next(l for l in build_bom(env.model) if "R1" in l.designators)  # R1 line
    assert line.mpn == "RC0603FR-0710KL" and line.manufacturer == "Yageo"  # filled


# ---- cost, budget, key ---------------------------------------------------------------------------

def test_usage_cost_month_rollover_and_pause(tmp_path, env):  # estimates, new month, monthly limit
    assert Usage("claude-opus-5-5", 1_000_000, 0).cost_usd() == pytest.approx(4.0)  # input price
    assert Usage("claude-opus-5-5", 0, 1_000_000, 1_000_000).cost_usd() == pytest.approx(20.2)  # output + cache read
    s = Settings(ai_monthly_limit_usd=0.01)  # tiny limit
    t = UsageTracker(s, tmp_path, datetime.date(2026, 11, 30))  # November
    t.record(Usage("claude-opus-5-5", 5000, 1000), "pcb")  # 0.04 USD
    assert s.ai_budget_state() == "paused" and t.current().by_workspace["pcb"] > 0  # over the limit
    client = FakeClient([{"text": "never"}])  # model
    result = Agent(client, env, t).run("hello", ctx_for("hub"))  # run while paused
    assert not client.requests and "limit" in result.change_set.message  # no request sent
    t2 = UsageTracker(Settings(ai_monthly_limit_usd=0.01), tmp_path, datetime.date(2026, 12, 1))  # December
    assert t2.current().cost_usd == 0 and t2.settings.ai_budget_state() == "ok"  # new month starts at zero
    assert "2026-11" in (tmp_path / "assistant_usage.json").read_text()  # history kept


class _FakeSdk:  # stands in for anthropic.Anthropic().beta.messages
    def __init__(self) -> None:  # record calls
        self.kwargs = {}  # last request
        self.beta = self  # client.beta
        self.messages = self  # client.beta.messages

    def create(self, **kwargs):  # one request
        self.kwargs = kwargs  # keep it
        from types import SimpleNamespace as NS  # quick objects
        block = NS(type="text", text="hi", to_dict=lambda: {"type": "text", "text": "hi"})  # one text block
        return NS(content=[block], stop_reason="end_turn", model="claude-opus-5-5", usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0))  # response


def test_anthropic_client_request_shape_and_key_hiding():  # what goes to the API (no network)
    client = AnthropicClient("sk-ant-api03-secret")  # default model
    sdk = _FakeSdk()  # fake SDK
    client._client = sdk  # inject
    resp = client.create("sys", [{"role": "user", "content": "x"}], [{"name": "t", "description": "d", "input_schema": {"type": "object"}}])  # call
    k = sdk.kwargs  # request
    assert k["model"] == "claude-opus-5-5" and k["fallbacks"] == "default" and k["cache_control"] == {"type": "ephemeral"} and k["tools"][0]["name"] == "t"  # shape
    assert "secret" not in json.dumps(k)  # the key is never part of the request body (the SDK sends it as a header to the API only)
    assert resp.text() == "hi" and resp.usage.input_tokens == 10  # parsed
    assert redact("bad key sk-ant-api03-secret", "sk-ant-api03-secret") == "bad key [key hidden]"  # hidden in errors


# ---- the panel in the real window ------------------------------------------------------------------

@pytest.fixture  # window with a fake model
def window(qtbot, tmp_path, monkeypatch):  # qtbot comes from pytest-qt
    from axiom.core.settings import ApiKeyStore  # key store
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    project = Project.create(tmp_path / "proj", "Panel test")  # new project
    win = MainWindow(AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # build the window
    win.confirm_close = False  # no dialog on close
    qtbot.addWidget(win)  # cleanup
    win.assistant.run_sync = True  # run requests inline
    return win  # window


def test_panel_sim_netlist_preview_apply_undo(window):  # Circuit simulation: netlist set by the assistant, page refreshes, Ctrl Z restores
    window.open_workspace("sim")  # go to simulation
    page = window.pages["sim"]  # its page
    before = page.editor.toPlainText()  # current netlist
    net = "* Divider\nV1 in 0 DC 5\nR1 in out 10k\nR2 out 0 10k\n.op\n.end\n"  # new netlist
    window.assistant.client_override = FakeClient([{"tool_calls": [call("sim_get_netlist"), call("sim_set_netlist", netlist=net)]},  # read then propose
                                                   {"tool_calls": [call("describe_change", title="Divider", limits="Ideal resistors and source")]}, {"text": "Queued a 5 V divider."}])  # finish
    window.toggle_assistant()  # Ctrl J
    assert window.assistant.chips_layout.count() > 0  # suggestion chips for this workspace
    window.assistant.input.setText("make a divider")  # type
    window.assistant.ask()  # send
    panel = window.assistant  # short name
    assert panel.pending and panel.apply_btn.isEnabled() and page.editor.toPlainText() == before  # preview only
    panel.preview.setCurrentRow(0)  # pick the change
    assert "+R1 in out 10k" in panel.detail.toPlainText()  # diff shown
    assert "cost about $" in panel.log.toPlainText() and "used: sim_get_netlist" in panel.log.toPlainText()  # cost and activity shown
    panel.apply()  # Apply
    assert "R2 out 0 10k" in page.editor.toPlainText()  # page refreshed
    window.undo()  # Ctrl Z
    assert page.editor.toPlainText() == before  # restored and refreshed


def test_panel_without_key_explains(window):  # no key: plain message, nothing sent
    window.toggle_assistant()  # open
    window.assistant.input.setText("hello")  # type
    window.assistant.ask()  # send
    assert "API key" in window.assistant.log.toPlainText()  # tells the user what to do
