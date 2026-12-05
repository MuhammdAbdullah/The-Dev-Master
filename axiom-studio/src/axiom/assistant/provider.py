"""AI providers. Claude (Anthropic API) is the default and uses the user's own API key."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # parse the structured answer
from dataclasses import dataclass  # simple record
from typing import Any, Protocol  # interface type

from .changeset import CHANGESET_SCHEMA, ChangeSet  # the answer format

SYSTEM_PROMPT = (  # standing instructions for the assistant inside Axiom Studio
    "You are the assistant inside Axiom Studio, a desktop app for electronics, firmware, CAD, PLC and robotics. "  # role
    "You see only the context given: the open project summary, the active workspace and the selection. "  # scope
    "Propose changes as operations; the user previews them and presses Apply. "  # preview rule
    "Never propose flashing a board, downloading to a PLC or starting a motor; the user does those. "  # hardware rule
    "Never call anything safe, certified, approved or compliant. State the limits of any result in 'limits'. "  # honesty rule
    "If nothing should change, return an empty ops list and answer in 'message'."  # plain answers
)  # end of system prompt


@dataclass  # plain record
class AssistantContext:  # what the assistant is allowed to see
    workspace: str  # active workspace title
    selection: list[str]  # labels of selected objects
    project_summary: dict[str, Any]  # small summary of the model (names, counts)

    def header(self) -> str:  # text for the panel header: "what it can see"
        sel = ", ".join(self.selection) if self.selection else "nothing selected"  # selection text
        return f"Sees: {self.project_summary.get('name', 'project')} · {self.workspace} · {sel}"  # one line


class AssistantProvider(Protocol):  # interface every provider follows
    name: str  # provider id, for example "anthropic"

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet: ...  # ask and get a change set


class AnthropicProvider:  # Claude through the official Anthropic Python SDK
    name = "anthropic"  # provider id

    def __init__(self, api_key: str, model: str = "claude-opus-5-5") -> None:  # store settings, create the client lazily
        self.api_key = api_key  # the user's own key (from Credential Manager, never from a file)
        self.model = model  # model id chosen in Settings
        self._client = None  # created on first use so the app starts without the SDK

    def _get_client(self):  # create the SDK client once
        if self._client is None:  # first call
            import anthropic  # official SDK, imported only when the assistant is used
            self._client = anthropic.Anthropic(api_key=self.api_key)  # client with the user's key
        return self._client  # reuse it

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet:  # one request, structured answer
        client = self._get_client()  # SDK client
        user_text = json.dumps({"request": prompt, "workspace": context.workspace, "selection": context.selection, "project": context.project_summary})  # everything it may see
        response = client.beta.messages.create(  # beta endpoint so refusals can fall back server-side
            model=self.model,  # chosen model
            max_tokens=16000,  # room for a full answer
            system=SYSTEM_PROMPT,  # standing rules
            messages=[{"role": "user", "content": user_text}],  # the request
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": CHANGESET_SCHEMA}},  # structured change set
            betas=["server-side-fallback-2026-07-01"],  # enable refusal fallback
            fallbacks="default",  # let the API pick a fallback model if the request is declined
        )  # end of request
        if response.stop_reason == "refusal":  # whole chain declined
            return ChangeSet("No change", [], "", "The assistant declined this request.")  # plain message, no ops
        text = next((b.text for b in response.content if b.type == "text"), "{}")  # the JSON answer
        return ChangeSet.from_json(json.loads(text))  # validated change set


class OfflineProvider:  # used when the assistant is off or no key is set
    name = "offline"  # provider id

    def __init__(self, reason: str) -> None:  # remember why it is offline
        self.reason = reason  # text shown to the user

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet:  # always answers without changes
        return ChangeSet("No change", [], "", self.reason)  # explain why nothing happened


class ScriptedProvider:  # used by tests and demos: returns a fixed change set
    name = "scripted"  # provider id

    def __init__(self, answer: dict[str, Any]) -> None:  # the answer to return
        self.answer = answer  # stored JSON
        self.calls: list[tuple[str, AssistantContext]] = []  # every request, for tests to inspect

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet:  # return the stored answer
        self.calls.append((prompt, context))  # record the call
        return ChangeSet.from_json(self.answer)  # build the change set
