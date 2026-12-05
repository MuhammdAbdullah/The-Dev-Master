"""AI assistant panel at the bottom right of every workspace: ask, watch it work, preview, apply, undo."""  # module purpose

from __future__ import annotations  # allow modern type hints

import threading  # model calls run off the UI thread
from typing import Any, Callable, Iterable  # type hints

from PySide6.QtCore import QObject, Qt, Signal  # cross-thread signals
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QListWidget, QPlainTextEdit, QPushButton,  # more widgets
                               QSizePolicy, QVBoxLayout, QWidget)  # layout and base

from .agent import Agent, AgentResult, AssistantContext  # tool loop
from .changeset import ChangeSet  # proposals
from .env import AssistantEnv  # project access
from .llm import LLMClient, redact  # model clients
from .provider import AssistantProvider, OfflineProvider, client_from_settings  # provider choice
from .tools import REGISTRY  # suggestion chips
from .usage import PRICE_NOTE, UsageTracker  # cost tracking

FLUSH_METHODS = {"firmware": "save_file"}  # page methods that write unsaved editor text to disk before the assistant reads files


class _Relay(QObject):  # carries results from the worker thread to the UI thread
    done = Signal(object)  # AgentResult
    failed = Signal(str)  # error text


class AssistantPanel(QFrame):  # the chat panel
    """Never changes the project until the user presses Apply."""  # class purpose

    def __init__(self, ctx: Any, get_context: Callable[[], AssistantContext]) -> None:  # build the panel
        super().__init__()  # Qt frame setup
        self.ctx = ctx  # shared state
        self.get_context = get_context  # returns what the assistant may see right now
        self.provider_override: AssistantProvider | None = None  # tests can inject a one-step provider
        self.client_override: LLMClient | None = None  # tests can inject a model client (FakeClient)
        self.run_sync = False  # tests run requests on the UI thread
        self.pages: Callable[[], dict[str, QWidget]] = lambda: {}  # open workspace pages (set by the main window)
        self.reload_pages: Callable[[Iterable[str]], None] = lambda ids: None  # redraw pages after file changes (set by the main window)
        self.pending: ChangeSet | None = None  # proposal waiting for Apply
        self.busy = False  # a request is running
        self._stop = False  # user pressed Stop
        self._agent: Agent | None = None  # conversation
        self._agent_key: tuple = ()  # what the conversation was made for (project, client)
        self.tracker = UsageTracker(ctx.settings)  # monthly usage
        self.env = AssistantEnv(ctx.project, ctx, self._refresh)  # project access for Apply and previews
        self.relay = _Relay()  # thread relay
        self.relay.done.connect(self._finished)  # results
        self.relay.failed.connect(self._failed)  # errors
        self._build()  # widgets
        self._set_pending(None)  # start with nothing pending

    # ---- layout --------------------------------------------------------------------------------
    def _build(self) -> None:  # make the widgets
        self.setObjectName("Panel")  # panel style
        self.setFixedWidth(420)  # panel width
        layout = QVBoxLayout(self)  # vertical layout
        top = QHBoxLayout()  # header row
        self.header = QLabel("Assistant")  # "what it can see" line
        self.header.setWordWrap(True)  # wrap long headers
        self.new_btn = QPushButton("New chat")  # forget the conversation
        self.new_btn.setToolTip("Start a new conversation (the project is not changed)")  # hint
        top.addWidget(self.header, 1)  # header
        top.addWidget(self.new_btn)  # button
        layout.addLayout(top)  # add header row
        self.usage_label = QLabel("")  # cost line
        self.usage_label.setToolTip(PRICE_NOTE)  # honest note
        self.usage_label.setStyleSheet("color: #A9B1BF; font-size: 11px;")  # quiet style
        layout.addWidget(self.usage_label)  # add it
        self.log = QPlainTextEdit()  # chat history
        self.log.setReadOnly(True)  # user cannot edit it
        layout.addWidget(self.log, 3)  # add, takes most space
        self.chips = QWidget()  # suggestion buttons
        self.chips_layout = QVBoxLayout(self.chips)  # one per row
        self.chips_layout.setContentsMargins(0, 0, 0, 0)  # tight
        layout.addWidget(self.chips)  # add them
        self.preview_label = QLabel("Preview (nothing changes until Apply)")  # label
        layout.addWidget(self.preview_label)  # add it
        self.preview = QListWidget()  # list of proposed changes
        self.preview.setWordWrap(True)  # long lines wrap instead of scrolling sideways
        self.preview.currentRowChanged.connect(self._show_detail)  # show code or diff of the picked change
        layout.addWidget(self.preview, 1)  # add preview list
        self.detail = QPlainTextEdit()  # code, diff or values of the picked change
        self.detail.setReadOnly(True)  # view only
        self.detail.setPlaceholderText("Pick a change above to see its code, diff or values")  # hint
        self.detail.setStyleSheet("font-family: Consolas, 'DejaVu Sans Mono', monospace; font-size: 11px;")  # code font
        self.detail.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)  # grow
        layout.addWidget(self.detail, 3)  # add it (code needs the room)
        buttons = QHBoxLayout()  # Apply / Discard / Undo
        self.apply_btn = QPushButton("Apply")  # apply button
        self.apply_btn.setObjectName("Primary")  # primary style
        self.discard_btn = QPushButton("Discard")  # discard button
        self.undo_btn = QPushButton("Undo last")  # undo button
        for b in (self.apply_btn, self.discard_btn, self.undo_btn):  # each button
            buttons.addWidget(b)  # add it
        layout.addLayout(buttons)  # add the button row
        entry = QHBoxLayout()  # prompt row
        self.input = QLineEdit()  # prompt entry
        self.input.setPlaceholderText("Ask or describe a change")  # hint
        self.send_btn = QPushButton("Send")  # send or stop
        entry.addWidget(self.input, 1)  # entry
        entry.addWidget(self.send_btn)  # button
        layout.addLayout(entry)  # add it
        self.input.returnPressed.connect(self.ask)  # Enter sends
        self.send_btn.clicked.connect(self._send_or_stop)  # Send or Stop
        self.apply_btn.clicked.connect(self.apply)  # wire Apply
        self.discard_btn.clicked.connect(self.discard)  # wire Discard
        self.undo_btn.clicked.connect(self.undo)  # wire Undo
        self.new_btn.clicked.connect(self.new_chat)  # wire New chat

    # ---- what it can see -------------------------------------------------------------------------
    def refresh_header(self) -> None:  # update "what it can see", chips and the cost line
        ctx = self.get_context()  # current context
        self.header.setText(ctx.header())  # one line
        self.usage_label.setText(self.tracker.summary() + (" · near the limit" if self.tracker.state() == "warn" else ""))  # cost line
        while self.chips_layout.count():  # clear old chips
            item = self.chips_layout.takeAt(0)  # first
            if item.widget():  # a button
                item.widget().deleteLater()  # remove it
        if self.log.blockCount() > 1:  # a conversation is going on: room for the chat instead
            self.chips.hide()  # hide examples
            return  # done
        self.chips.show()  # show examples
        for text in REGISTRY.help_for(ctx.workspace_id).examples[:3]:  # up to three examples
            chip = QPushButton(text)  # one chip
            chip.setStyleSheet("text-align: left; padding: 3px 8px;")  # compact
            chip.clicked.connect(lambda _=False, t=text: self.input.setText(t))  # fill the entry
            self.chips_layout.addWidget(chip)  # add it

    # ---- asking ------------------------------------------------------------------------------------
    def _client(self) -> LLMClient | OfflineProvider:  # model client for this request
        if self.client_override is not None:  # tests or demos
            return self.client_override  # use it
        return client_from_settings(self.ctx.settings, self.ctx.keys)  # Claude with the user's key, or a reason

    def _agent_for(self, client: LLMClient) -> Agent:  # reuse the conversation unless the project or client changed
        key = (id(self.ctx.project), getattr(client, "name", ""), getattr(client, "model", ""))  # identity
        if self._agent is None or key != self._agent_key:  # first time or changed
            self.env = AssistantEnv(self.ctx.project, self.ctx, self._refresh)  # fresh environment
            self._agent = Agent(client, self.env, self.tracker)  # new conversation
            self._agent_key = key  # remember
        else:  # same conversation
            self._agent.client = client  # newest client (key may have been re-entered)
        return self._agent  # agent

    def _flush_pages(self) -> None:  # write unsaved editor text to disk so tools read what the user sees
        for wid, page in self.pages().items():  # open pages
            method = getattr(page, FLUSH_METHODS.get(wid, ""), None)  # save method, if any
            if callable(method):  # has one
                try:  # never block a request on this
                    method()  # save
                except Exception:  # page problem
                    pass  # ignore

    def _send_or_stop(self) -> None:  # Send button doubles as Stop while busy
        if self.busy:  # running
            self._stop = True  # ask the loop to stop after the current step
            self.send_btn.setText("Stopping…")  # feedback
        else:  # idle
            self.ask()  # send

    def ask(self) -> None:  # send the typed prompt
        prompt = self.input.text().strip()  # typed text
        if not prompt or self.busy:  # nothing typed or already running
            return  # do nothing
        self.input.clear()  # empty the entry
        self.log.appendPlainText(f"You: {prompt}")  # show the prompt
        context = self.get_context()  # what it may see
        if self.provider_override is not None:  # one-step provider (tests, demos)
            self._show_result(self.provider_override.propose(prompt, context), None)  # show it
            return  # done
        client = self._client()  # model client or offline reason
        if isinstance(client, OfflineProvider):  # cannot run
            self.log.appendPlainText(f"Assistant: {client.reason}")  # explain
            return  # nothing pending
        self._flush_pages()  # save open editors
        agent = self._agent_for(client)  # conversation
        if self.pending is not None:  # an unapplied proposal is replaced
            agent.note_outcome("The user did not apply your last proposal; it was replaced by this request.")  # tell the model
            self._set_pending(None)  # clear it
        self._set_busy(True)  # disable buttons
        self._stop = False  # fresh flag
        key = getattr(client, "_api_key", None)  # only used to hide the key in error text

        def work() -> None:  # runs on the worker thread (or inline in tests)
            try:  # never crash the app
                self.relay.done.emit(agent.run(prompt, context, lambda: self._stop))  # run the tool loop
            except Exception as exc:  # network or API problem
                self.relay.failed.emit(redact(str(exc), key))  # plain text, key hidden

        if self.run_sync:  # tests
            work()  # inline
        else:  # app
            threading.Thread(target=work, name="axiom-assistant", daemon=True).start()  # background

    def _set_busy(self, busy: bool) -> None:  # lock the panel while a request runs
        self.busy = busy  # flag
        self.send_btn.setText("Stop" if busy else "Send")  # Send doubles as Stop
        self.input.setEnabled(not busy)  # no typing while busy
        self.undo_btn.setEnabled(not busy)  # no undo mid-request
        if busy:  # running
            self.log.appendPlainText("Assistant is working…")  # feedback
            self.apply_btn.setEnabled(False)  # nothing to apply yet

    def _finished(self, result: AgentResult) -> None:  # worker finished (UI thread)
        self._set_busy(False)  # unlock
        self._show_result(result.change_set, result)  # show it

    def _failed(self, text: str) -> None:  # worker failed (UI thread)
        self._set_busy(False)  # unlock
        self.log.appendPlainText(f"Assistant error: {text}")  # show it plainly
        self.refresh_header()  # cost line

    def _show_result(self, change_set: ChangeSet, result: AgentResult | None) -> None:  # chat text, activity and preview
        if result and result.tool_log:  # tools were used
            self.log.appendPlainText("  used: " + ", ".join(result.tool_log))  # activity line
        if change_set.message:  # reply text
            self.log.appendPlainText(f"Assistant: {change_set.message}")  # show reply
        if result:  # a real request
            self.log.appendPlainText(f"  cost about ${result.cost_usd:.3f} ({result.usage.input_tokens + result.usage.cache_read_tokens + result.usage.cache_write_tokens} in, {result.usage.output_tokens} out tokens)")  # cost of this request
        self._set_pending(change_set if change_set.ops else None)  # preview if it proposes changes
        self.refresh_header()  # cost line

    # ---- preview ------------------------------------------------------------------------------------
    def _set_pending(self, change_set: ChangeSet | None) -> None:  # show or clear the preview
        self.pending = change_set  # remember it
        self.preview.clear()  # empty the list
        self.detail.clear()  # empty the detail view
        problems = change_set.validate(self.env_for_project()) if change_set else []  # blocking problems
        if change_set:  # something to preview
            self.preview.addItems(change_set.preview_lines())  # one row per change
            for problem in problems:  # blocking problems
                self.preview.addItem(f"▲ Cannot apply: {problem}")  # show them
        self.apply_btn.setEnabled(bool(change_set) and not problems and bool(change_set.changes()) and not self.busy)  # only valid sets with changes
        self.discard_btn.setEnabled(bool(change_set))  # enable Discard

    def env_for_project(self) -> AssistantEnv:  # environment for the project open right now
        if self.env.project is not self.ctx.project:  # another project was opened
            self.env = AssistantEnv(self.ctx.project, self.ctx, self._refresh)  # new environment
        return self.env  # environment

    def _show_detail(self, row: int) -> None:  # code, diff or values of one change
        if not self.pending or row < 0 or row >= len(self.pending.ops):  # limits or problem rows
            self.detail.clear()  # nothing to show
            return  # done
        op = self.pending.ops[row]  # picked change
        text = op.detail(self.env_for_project())  # preview text
        self.detail.setPlainText((f"Why: {op.reason}\n\n" if op.reason else "") + (text or op.describe()))  # show it

    # ---- apply, discard, undo ------------------------------------------------------------------------
    def _refresh(self, ids: Iterable[str]) -> None:  # redraw pages after a change to their files
        self.reload_pages(list(ids))  # main window decides how

    def apply(self) -> None:  # apply the pending change set as one undo step
        if not self.pending or self.busy:  # nothing pending or busy
            return  # do nothing
        try:  # an op may still fail (file locked, engine missing)
            self.pending.apply(self.env_for_project(), self.get_context().workspace_id)  # one compound command
        except Exception as exc:  # nothing changed (rolled back)
            self.log.appendPlainText(f"Could not apply: {exc}")  # say so
            return  # keep the preview
        self.log.appendPlainText(f"Applied: {self.pending.title} (Ctrl Z undoes all of it)")  # confirm
        self.ctx.log(f"Assistant applied: {self.pending.title}")  # console note
        if self._agent:  # conversation
            self._agent.note_outcome(f"The user applied your proposal '{self.pending.title}'.")  # tell the model next time
        self._set_pending(None)  # clear preview

    def discard(self) -> None:  # drop the pending change set
        if self._agent and self.pending:  # conversation
            self._agent.note_outcome(f"The user discarded your proposal '{self.pending.title}'.")  # tell the model next time
        self.log.appendPlainText("Discarded.")  # confirm
        self._set_pending(None)  # clear preview

    def undo(self) -> None:  # undo the last step (same as Ctrl Z)
        cmd = self.ctx.project.undo.undo()  # undo it
        if cmd:  # something was undone
            self.log.appendPlainText(f"Undone: {cmd.name}")  # confirm
            if self._agent:  # conversation
                self._agent.note_outcome(f"The user undid '{cmd.name}'.")  # tell the model next time

    def new_chat(self) -> None:  # forget the conversation (the project is not changed)
        if self._agent:  # conversation exists
            self._agent.reset()  # forget it
        self.log.clear()  # empty the log
        self._set_pending(None)  # clear preview
        self.log.appendPlainText("New conversation.")  # confirm
        self.refresh_header()  # show the example chips again
