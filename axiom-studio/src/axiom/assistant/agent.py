"""The assistant's tool loop: ask the model, run read tools, collect proposed operations, and stop with one change set for the preview."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # context block
from dataclasses import dataclass, field  # simple records
from typing import Any, Callable  # type hints

from . import builtin  # noqa: F401  registers the built-in tools
from .changeset import ChangeOp, ChangeSet  # proposal records
from .env import AssistantEnv  # what tools act on
from .llm import LLMClient  # model client
from .tools import REGISTRY, ToolRegistry, merge_ops, run_tool  # tools
from .usage import Usage, UsageTracker  # cost tracking

MAX_ROUNDS = 12  # most model calls for one request (stops runaway loops)
MAX_HISTORY_TURNS = 8  # earlier user requests kept in the conversation

SYSTEM_PROMPT = """You are the assistant inside Axiom Studio, one desktop app for electronics, firmware, touchscreens, CAD, analysis, PLC, factory automation and robotics.
Users are engineers, electricians and students; match their level and keep replies short and plain.

How you work:
- Use the read tools to learn the facts you need from the project; do not guess part values, pins, tags or file contents.
- To change anything, call the propose tools. They only queue operations; the user sees a preview and presses Apply, and one Ctrl Z undoes all of it.
- When a propose tool says "Not queued", fix the problem and call it again, or explain why you cannot.
- When you proposed changes, call describe_change once with a short title and honest limits.
- Finish with a short reply: what you queued or found, and what the user should check or run next.

Rules you always follow:
- Never flash a board, download to a PLC, start a motor or switch any real hardware; say the user does those steps themselves.
- Never call a design safe, certified, approved or compliant with any standard. Results are estimates; state what limits them.
- Only touch what the request asks for. If a request is unclear, ask one short question instead of guessing."""  # standing instructions (kept byte-stable for the prompt cache)


@dataclass  # plain record
class AssistantContext:  # what the assistant is allowed to see right now
    workspace: str  # active workspace title
    selection: list[str]  # labels of selected objects
    project_summary: dict[str, Any]  # small summary of the model (names, counts)
    workspace_id: str = "hub"  # active workspace id (chooses the tools)

    def header(self) -> str:  # text for the panel header: "what it can see"
        sel = ", ".join(self.selection) if self.selection else "nothing selected"  # selection text
        return f"Sees: {self.project_summary.get('name', 'project')} · {self.workspace} · {sel}"  # one line


@dataclass  # plain record
class AgentResult:  # what one request produced
    change_set: ChangeSet  # proposal (may have no ops)
    usage: Usage  # tokens over every round
    cost_usd: float = 0.0  # estimated cost of this request
    rounds: int = 0  # model calls made
    tool_log: list[str] = field(default_factory=list)  # tool calls, for the panel's activity line


class Agent:  # one conversation in the panel
    """Keeps the conversation (append-only) and runs the tool loop for each request."""  # class purpose

    def __init__(self, client: LLMClient, env: AssistantEnv, tracker: UsageTracker | None = None, registry: ToolRegistry | None = None) -> None:  # set up
        self.client = client  # model client
        self.env = env  # project access
        self.tracker = tracker  # cost tracking (None in some tests)
        self.registry = registry or REGISTRY  # tools
        self.messages: list[dict[str, Any]] = []  # conversation so far
        self.next_note = ""  # note added to the next request (what happened to the last proposal)

    def reset(self) -> None:  # start a new conversation
        self.messages = []  # forget it
        self.next_note = ""  # no note

    def note_outcome(self, text: str) -> None:  # tell the model next time what the user did with its proposal
        self.next_note = text  # stored

    def _user_block(self, prompt: str, ctx: AssistantContext) -> str:  # request text with the context the model may see
        help_ = self.registry.help_for(ctx.workspace_id).guidance  # workspace guidance
        context = {"workspace": ctx.workspace, "workspace_id": ctx.workspace_id, "selection": ctx.selection, "project": ctx.project_summary}  # what it sees
        parts = [f"<context>{json.dumps(context)}</context>"]  # context first
        if help_:  # workspace guidance
            parts.append(f"<workspace_guidance>{help_}</workspace_guidance>")  # guidance
        if self.next_note:  # outcome of the last proposal
            parts.append(f"<last_proposal>{self.next_note}</last_proposal>")  # note
        parts.append(prompt)  # the request itself
        return "\n".join(parts)  # one text

    def _trim(self) -> None:  # start a fresh conversation after many turns (history is never edited, only restarted)
        starts = [m for m in self.messages if m["role"] == "user" and isinstance(m["content"], str) and m["content"].startswith("<context>")]  # earlier requests
        if len(starts) >= MAX_HISTORY_TURNS:  # long conversation
            self.messages = []  # new conversation keeps requests small and valid

    def run(self, prompt: str, ctx: AssistantContext, should_stop: Callable[[], bool] | None = None) -> AgentResult:  # one user request
        self._trim()  # bounded history
        self.messages.append({"role": "user", "content": self._user_block(prompt, ctx)})  # the request
        self.next_note = ""  # used
        tools = self.registry.for_workspace(ctx.workspace_id)  # tools here
        api_tools = [t.api_dict() for t in tools]  # API shape
        by_name = {t.name: t for t in tools}  # lookup
        self.env.pending = []  # nothing queued yet
        title, limits = "", ""  # from describe_change
        total = Usage(getattr(self.client, "model", ""))  # tokens over every round
        cost = 0.0  # estimated cost
        log: list[str] = []  # tool calls
        text = ""  # final reply
        rounds = 0  # calls made
        for rounds in range(1, MAX_ROUNDS + 1):  # bounded loop
            if self.tracker and self.tracker.state() == "paused":  # monthly limit reached mid-request
                text = "Stopped: the monthly AI limit was reached. Raise it in Settings to continue."  # plain message
                break  # stop
            if should_stop and should_stop():  # user pressed Stop
                text = "Stopped."  # plain message
                break  # stop
            resp = self.client.create(SYSTEM_PROMPT, self.messages, api_tools)  # ask the model
            total = total + resp.usage  # add tokens
            if self.tracker:  # record cost
                cost += self.tracker.record(resp.usage, ctx.workspace_id)  # this round
            else:  # no tracker
                cost += resp.usage.cost_usd()  # estimate only
            self.messages.append({"role": "assistant", "content": resp.content})  # keep every block unchanged
            text = resp.text() or text  # newest text
            if resp.stop_reason == "refusal":  # the whole chain declined
                text = "The assistant declined this request."  # plain message
                self.env.pending = []  # nothing from a declined turn
                break  # stop
            if resp.stop_reason == "max_tokens" and not resp.tool_calls():  # cut off mid-answer
                text = (text + "\n[Answer cut off: ask for a smaller step.]").strip()  # say so
                break  # stop
            calls = resp.tool_calls()  # tools requested
            if not calls:  # finished
                break  # done
            results = []  # tool_result blocks for one user message
            for call in calls:  # each call (results go back together)
                spec = by_name.get(call["name"])  # the tool
                if spec is None:  # not offered here
                    results.append({"type": "tool_result", "tool_use_id": call["id"], "content": f"Tool {call['name']} is not available in this workspace.", "is_error": True})  # error
                    continue  # next
                res = run_tool(spec, call.get("input") or {}, self.env)  # validate and run
                log.append(f"{call['name']}{' (failed)' if res.error else ''}")  # activity
                if res.title or res.limits:  # describe_change
                    title, limits = res.title or title, res.limits or limits  # keep
                if res.ops and not res.error:  # queued changes
                    self.env.pending = merge_ops(self.env.pending, res.ops)  # newest state wins
                block = {"type": "tool_result", "tool_use_id": call["id"], "content": res.text}  # result block
                if res.error:  # failure
                    block["is_error"] = True  # mark it
                results.append(block)  # keep
            self.messages.append({"role": "user", "content": results})  # all results in one message
        else:  # loop ran out
            text = (text + "\n[Stopped after the step limit; the preview holds what was proposed so far.]").strip()  # say so
            self.messages.append({"role": "user", "content": "(Step limit reached; the user will see the preview.)"})  # keep roles alternating
            self.messages.append({"role": "assistant", "content": [{"type": "text", "text": "Understood."}]})  # placeholder answer
        if self.messages and self.messages[-1]["role"] == "user" and not isinstance(self.messages[-1]["content"], str):  # stopped right after tool results
            self.messages.append({"role": "assistant", "content": [{"type": "text", "text": text or "Stopped."}]})  # close the turn so the next request is valid
        ops: list[ChangeOp] = list(self.env.pending)  # everything queued
        cs = ChangeSet(title or (ops[0].describe().lstrip("+~-▲ ")[:60] if ops else "No change"), ops, limits, text, ctx.workspace_id)  # proposal
        self.env.pending = []  # clear for the next request
        return AgentResult(cs, total, cost, rounds, log)  # result
