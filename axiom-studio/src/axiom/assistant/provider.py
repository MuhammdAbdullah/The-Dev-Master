"""Choosing the model client from Settings, plus simple providers for tests and offline use."""  # module purpose

from __future__ import annotations  # allow modern type hints

from typing import Any, Protocol  # interface type

from .agent import AssistantContext  # what the assistant may see (re-exported here for older imports)
from .changeset import ChangeSet  # proposal
from .llm import AnthropicClient, LLMClient  # model clients

__all__ = ["AssistantContext", "AssistantProvider", "OfflineProvider", "ScriptedProvider", "client_from_settings"]  # public names


class AssistantProvider(Protocol):  # a provider that answers with a whole change set in one step (tests and demos)
    name: str  # provider id

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet: ...  # ask and get a change set


class OfflineProvider:  # used when the assistant cannot run: explains why
    name = "offline"  # provider id

    def __init__(self, reason: str) -> None:  # remember why it is offline
        self.reason = reason  # text shown to the user

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet:  # always answers without changes
        return ChangeSet("No change", [], "", self.reason)  # explain why nothing happened


class ScriptedProvider:  # returns a fixed change set (tests and demos)
    name = "scripted"  # provider id

    def __init__(self, answer: dict[str, Any]) -> None:  # the answer to return
        self.answer = answer  # stored JSON
        self.calls: list[tuple[str, AssistantContext]] = []  # every request, for tests to inspect

    def propose(self, prompt: str, context: AssistantContext) -> ChangeSet:  # return the stored answer
        self.calls.append((prompt, context))  # record the call
        return ChangeSet.from_json(self.answer)  # build the change set


def client_from_settings(settings: Any, keys: Any) -> LLMClient | OfflineProvider:  # the client Settings ask for, or an offline reason
    if settings.ai_offline:  # user turned it off
        return OfflineProvider("The assistant is in offline mode. Turn it on in Settings.")  # explain
    if settings.ai_budget_state() == "paused":  # monthly limit reached
        return OfflineProvider("The monthly AI limit is reached. Raise it in Settings to continue.")  # explain
    if settings.ai_provider != "anthropic":  # only Claude is built in so far
        return OfflineProvider(f"Provider '{settings.ai_provider}' is not built in yet. Choose Anthropic (Claude) in Settings.")  # explain
    key = keys.get(settings.ai_provider)  # user's key from Credential Manager
    if not key:  # no key yet
        return OfflineProvider("Add your API key in Settings to use the assistant.")  # explain
    return AnthropicClient(key, settings.ai_model)  # Claude with the user's key
