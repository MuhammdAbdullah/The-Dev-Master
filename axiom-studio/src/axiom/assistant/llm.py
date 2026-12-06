"""Model clients. AnthropicClient talks to Claude through the official SDK with the user's own key; FakeClient replays scripted answers offline."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # copies of scripted blocks
from dataclasses import dataclass, field  # simple records
from typing import Any, Protocol  # interface type

from .usage import Usage  # token counts

DEFAULT_MODEL = "claude-opus-5-5"  # default Claude model
FALLBACK_BETA = "server-side-fallback-2026-07-01"  # beta that lets the API retry a declined request on a fallback model


@dataclass  # plain record
class LLMResponse:  # what one model call returns, in plain dicts
    content: list[dict[str, Any]]  # content blocks (text, tool_use, thinking ...), passed back unchanged
    stop_reason: str  # end_turn, tool_use, max_tokens, refusal ...
    usage: Usage  # tokens used
    model: str = ""  # model that answered (may be the fallback model)

    def text(self) -> str:  # all text blocks joined
        return "\n".join(b.get("text", "") for b in self.content if b.get("type") == "text").strip()  # text

    def tool_calls(self) -> list[dict[str, Any]]:  # tool_use blocks
        return [b for b in self.content if b.get("type") == "tool_use"]  # filter


class LLMClient(Protocol):  # what the agent loop needs from a provider
    name: str  # provider id
    model: str  # model id

    def create(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse: ...  # one request


def redact(text: str, secret: str | None) -> str:  # remove a key from any text before it is shown or logged
    if secret and secret in text:  # key appears
        text = text.replace(secret, "[key hidden]")  # hide it
    return text  # safe text


class AnthropicClient:  # Claude through the official Anthropic Python SDK
    name = "anthropic"  # provider id

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, effort: str = "medium", max_tokens: int = 16000) -> None:  # settings; client made on first use
        self._api_key = api_key  # the user's own key: sent only to the Anthropic API by the SDK
        self.model = model or DEFAULT_MODEL  # model id from Settings
        self.effort = effort  # thinking depth (low, medium, high)
        self.max_tokens = max_tokens  # room for one answer
        self._client = None  # SDK client, created lazily so the app starts without network

    def _sdk(self):  # create the SDK client once
        if self._client is None:  # first call
            import anthropic  # official SDK, imported only when the assistant is used
            self._client = anthropic.Anthropic(api_key=self._api_key, max_retries=2, timeout=300.0)  # client with the user's key
        return self._client  # reuse it

    def create(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:  # one Messages API call
        import anthropic  # for typed errors
        try:  # turn SDK errors into plain messages without the key
            response = self._sdk().beta.messages.create(  # beta endpoint so a declined request can fall back server-side
                model=self.model,  # chosen model
                max_tokens=self.max_tokens,  # answer room
                system=system,  # standing rules (stable, cached)
                tools=tools,  # tools for this workspace (stable order, cached)
                messages=messages,  # conversation so far
                output_config={"effort": self.effort},  # thinking depth; adaptive thinking is on by default
                cache_control={"type": "ephemeral"},  # cache the stable prefix across the tool loop
                betas=[FALLBACK_BETA],  # enable refusal fallback
                fallbacks="default",  # let the API pick the fallback model by refusal category
            )  # end of request
        except anthropic.AuthenticationError:  # bad key
            raise RuntimeError("The API key was refused. Check it in Settings.") from None  # plain message
        except anthropic.PermissionDeniedError:  # key without access
            raise RuntimeError("This API key has no access to that model. Pick another model in Settings.") from None  # plain message
        except anthropic.NotFoundError:  # wrong model id
            raise RuntimeError(f"Model {self.model} was not found. Pick another model in Settings.") from None  # plain message
        except anthropic.RateLimitError:  # too many requests
            raise RuntimeError("The API rate limit was reached. Wait a minute and try again.") from None  # plain message
        except anthropic.APIConnectionError:  # no network
            raise RuntimeError("Could not reach the Anthropic API. Check the internet connection or turn on offline mode.") from None  # plain message
        except anthropic.APIStatusError as exc:  # any other API error
            raise RuntimeError(redact(f"API error {exc.status_code}: {exc.message}", self._api_key)) from None  # plain message
        u = response.usage  # token counts
        usage = Usage(response.model or self.model, u.input_tokens or 0, u.output_tokens or 0,  # tokens
                      getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0)  # cache tokens
        blocks = [b.to_dict() for b in response.content]  # plain dicts, passed back unchanged next turn
        return LLMResponse(blocks, response.stop_reason or "end_turn", usage, response.model or self.model)  # result


@dataclass  # plain record
class FakeClient:  # offline client for tests and demos: replays scripted turns and records every request
    turns: list[dict[str, Any]]  # each turn: {"text": "...", "tool_calls": [{"name": ..., "input": {...}}], "stop_reason": ...}
    model: str = "fake"  # model id shown in usage
    name: str = "fake"  # provider id
    requests: list[dict[str, Any]] = field(default_factory=list)  # every request (system, messages, tools) for tests to inspect
    tokens: tuple[int, int] = (1000, 200)  # input and output tokens reported per turn

    def create(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:  # next scripted turn
        self.requests.append({"system": system, "messages": json.loads(json.dumps(messages)), "tools": [t["name"] for t in tools]})  # record a copy
        turn = self.turns[min(len(self.requests) - 1, len(self.turns) - 1)] if self.turns else {"text": "OK."}  # scripted answer (last one repeats)
        n = len(self.requests)  # call number for ids
        blocks: list[dict[str, Any]] = []  # content
        if turn.get("text"):  # text part
            blocks.append({"type": "text", "text": turn["text"]})  # text block
        for i, call in enumerate(turn.get("tool_calls", [])):  # tool calls
            blocks.append({"type": "tool_use", "id": f"toolu_fake_{n}_{i}", "name": call["name"], "input": call.get("input", {})})  # tool_use block
        stop = turn.get("stop_reason") or ("tool_use" if turn.get("tool_calls") else "end_turn")  # stop reason
        return LLMResponse(blocks, stop, Usage(self.model, *self.tokens), self.model)  # result
