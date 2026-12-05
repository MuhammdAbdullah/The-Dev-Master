"""AI assistant panel at the bottom right of every workspace: ask, preview, apply, undo."""  # module purpose

from __future__ import annotations  # allow modern type hints

from typing import Callable  # type for the context getter

from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QListWidget, QPlainTextEdit, QPushButton,  # more widgets
                               QVBoxLayout)  # layout

from ..assistant.changeset import ChangeSet  # proposals
from ..assistant.provider import (AnthropicProvider, AssistantContext,  # providers
                                  AssistantProvider, OfflineProvider)  # more providers
from .context import AppContext  # shared state


class AssistantPanel(QFrame):  # the chat panel
    """Never changes the project until the user presses Apply."""  # class purpose

    def __init__(self, ctx: AppContext, get_context: Callable[[], AssistantContext]) -> None:  # build the panel
        super().__init__()  # Qt frame setup
        self.ctx = ctx  # shared state
        self.get_context = get_context  # returns what the assistant may see right now
        self.provider_override: AssistantProvider | None = None  # tests can inject a provider
        self.pending: ChangeSet | None = None  # proposal waiting for Apply
        self.setObjectName("Panel")  # panel style
        self.setFixedWidth(380)  # panel width
        layout = QVBoxLayout(self)  # vertical layout
        self.header = QLabel("Assistant")  # "what it can see" line
        self.header.setWordWrap(True)  # wrap long headers
        layout.addWidget(self.header)  # add header
        self.log = QPlainTextEdit()  # chat history
        self.log.setReadOnly(True)  # user cannot edit it
        layout.addWidget(self.log, 2)  # add, takes most space
        self.preview = QListWidget()  # list of proposed changes
        layout.addWidget(QLabel("Preview (nothing changes until Apply)"))  # label
        layout.addWidget(self.preview, 1)  # add preview list
        buttons = QHBoxLayout()  # Apply / Discard / Undo
        self.apply_btn = QPushButton("Apply")  # apply button
        self.apply_btn.setObjectName("Primary")  # primary style
        self.discard_btn = QPushButton("Discard")  # discard button
        self.undo_btn = QPushButton("Undo last")  # undo button
        for b in (self.apply_btn, self.discard_btn, self.undo_btn):  # each button
            buttons.addWidget(b)  # add it
        layout.addLayout(buttons)  # add the button row
        self.input = QLineEdit()  # prompt entry
        self.input.setPlaceholderText("Ask or describe a change")  # hint
        layout.addWidget(self.input)  # add it
        self.input.returnPressed.connect(self.ask)  # Enter sends
        self.apply_btn.clicked.connect(self.apply)  # wire Apply
        self.discard_btn.clicked.connect(self.discard)  # wire Discard
        self.undo_btn.clicked.connect(self.undo)  # wire Undo
        self._set_pending(None)  # start with nothing pending

    def provider(self) -> AssistantProvider:  # choose the provider for this request
        if self.provider_override:  # tests or demos
            return self.provider_override  # use it
        s = self.ctx.settings  # short name
        if s.ai_offline:  # user turned it off
            return OfflineProvider("The assistant is in offline mode. Turn it on in Settings.")  # explain
        if s.ai_budget_state() == "paused":  # monthly limit reached
            return OfflineProvider("The monthly AI limit is reached. Raise it in Settings to continue.")  # explain
        key = self.ctx.keys.get(s.ai_provider)  # user's key
        if not key:  # no key yet
            return OfflineProvider("Add your API key in Settings to use the assistant.")  # explain
        return AnthropicProvider(key, s.ai_model)  # Claude with the user's key

    def refresh_header(self) -> None:  # update "what it can see"
        self.header.setText(self.get_context().header())  # one line

    def ask(self) -> None:  # send the typed prompt
        prompt = self.input.text().strip()  # typed text
        if not prompt:  # nothing typed
            return  # do nothing
        self.input.clear()  # empty the entry
        self.log.appendPlainText(f"You: {prompt}")  # show the prompt
        try:  # network and API errors must not crash the app
            change_set = self.provider().propose(prompt, self.get_context())  # ask the provider
        except Exception as exc:  # any failure
            self.log.appendPlainText(f"Assistant error: {exc}")  # show it plainly
            return  # nothing pending
        if change_set.message:  # reply text
            self.log.appendPlainText(f"Assistant: {change_set.message}")  # show reply
        self._set_pending(change_set if change_set.ops else None)  # preview if it proposes changes

    def _set_pending(self, change_set: ChangeSet | None) -> None:  # show or clear the preview
        self.pending = change_set  # remember it
        self.preview.clear()  # empty the list
        if change_set:  # something to preview
            self.preview.addItems(change_set.preview_lines())  # one row per change
            for problem in change_set.validate(self.ctx.project):  # blocking problems
                self.preview.addItem(f"▲ Cannot apply: {problem}")  # show them
        can_apply = bool(change_set) and not change_set.validate(self.ctx.project)  # only valid sets can apply
        self.apply_btn.setEnabled(can_apply)  # enable Apply
        self.discard_btn.setEnabled(bool(change_set))  # enable Discard

    def apply(self) -> None:  # apply the pending change set as one undo step
        if not self.pending:  # nothing pending
            return  # do nothing
        self.pending.apply(self.ctx.project, self.get_context().workspace)  # one compound command
        self.log.appendPlainText(f"Applied: {self.pending.title} (Ctrl Z undoes all of it)")  # confirm
        self.ctx.log(f"Assistant applied: {self.pending.title}")  # console note
        self._set_pending(None)  # clear preview

    def discard(self) -> None:  # drop the pending change set
        self.log.appendPlainText("Discarded.")  # confirm
        self._set_pending(None)  # clear preview

    def undo(self) -> None:  # undo the last step (same as Ctrl Z)
        cmd = self.ctx.project.undo.undo()  # undo it
        if cmd:  # something was undone
            self.log.appendPlainText(f"Undone: {cmd.name}")  # confirm
