"""User settings: theme, mode, layout preset, AI provider, memory limits. The AI key lives in the OS keychain."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # settings file format
import os  # environment variables for the settings folder
import sys  # detect Windows
from dataclasses import asdict, dataclass, field, fields  # simple record
from pathlib import Path  # file paths

KEYRING_SERVICE = "Axiom Studio"  # name shown in Windows Credential Manager


def settings_dir() -> Path:  # folder where settings.json lives
    override = os.environ.get("AXIOM_SETTINGS_DIR")  # tests and portable installs can override
    if override:  # an override was given
        return Path(override)  # use it
    if sys.platform == "win32":  # Windows
        return Path(os.environ.get("APPDATA", Path.home())) / "Axiom Studio"  # %APPDATA%\Axiom Studio
    return Path.home() / ".config" / "axiom-studio"  # Linux and macOS


@dataclass  # plain record
class Settings:  # everything on the Settings screen except the secret key
    theme: str = "dark"  # dark or light: the shell, and every workspace when workspace_themes is off
    workspace_themes: bool = True  # each workspace uses the colours of the tool it follows (off: one theme everywhere)
    mode: str = "pro"  # pro (engineer), field (electrician), learn (student)
    layout_preset: str = "familiar"  # familiar (per workspace) or unified
    reduce_motion: bool = False  # follow the Windows "reduce animations" setting
    ai_provider: str = "anthropic"  # which AI provider to use
    ai_model: str = "claude-opus-5-5"  # default Claude model
    ai_offline: bool = False  # true turns the assistant off
    ai_monthly_limit_usd: float = 20.0  # pause the assistant at this monthly spend
    ai_spent_this_month_usd: float = 0.0  # estimated spend so far this month
    ram_limit_gb: int = 16  # total memory cap for Axiom Studio and its engines
    solver_ram_gb: int = 10  # share of the cap for heavy solvers
    recent_projects: list[str] = field(default_factory=list)  # most recent first
    engine_paths: dict[str, str] = field(default_factory=dict)  # overrides such as {"openocd": "C:/..."}
    shortcut_overrides: dict[str, list[str]] = field(default_factory=dict)  # keys the user changed, by action id (defaults are not stored)

    def ai_budget_state(self) -> str:  # ok, warn (80 %) or paused (100 %)
        if self.ai_monthly_limit_usd <= 0:  # no limit set
            return "ok"  # never pause
        used = self.ai_spent_this_month_usd / self.ai_monthly_limit_usd  # fraction used
        if used >= 1.0:  # at or over the limit
            return "paused"  # assistant pauses
        if used >= 0.8:  # 80 % or more
            return "warn"  # show a warning
        return "ok"  # under 80 %

    def save(self, folder: Path | None = None) -> Path:  # write settings.json
        folder = folder or settings_dir()  # default settings folder
        folder.mkdir(parents=True, exist_ok=True)  # make sure it exists
        target = folder / "settings.json"  # file path
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")  # write as JSON
        return target  # where it was written

    @classmethod  # alternative constructor
    def load(cls, folder: Path | None = None) -> "Settings":  # read settings.json or use defaults
        target = (folder or settings_dir()) / "settings.json"  # file path
        if not target.exists():  # first run
            return cls()  # defaults
        data = json.loads(target.read_text(encoding="utf-8"))  # read the file
        names = {f.name for f in fields(cls)}  # accepted keys
        return cls(**{k: v for k, v in data.items() if k in names})  # ignore unknown keys


class ApiKeyStore:  # keeps the AI key out of every file Axiom Studio writes
    """Stores the key in Windows Credential Manager (through keyring); falls back to memory only."""  # class purpose

    def __init__(self, use_keyring: bool = True) -> None:  # choose the backend
        self._memory: dict[str, str] = {}  # in-memory fallback, lost when the app closes
        self._keyring = None  # keyring module if available
        if use_keyring:  # caller allows the OS keychain
            try:  # keyring may be missing or have no backend
                import keyring  # OS keychain access
                from keyring.backends.fail import Keyring as FailKeyring  # the "no backend" marker
                if not isinstance(keyring.get_keyring(), FailKeyring):  # a real backend exists
                    self._keyring = keyring  # use it
            except Exception:  # any import or backend problem
                self._keyring = None  # fall back to memory

    @property  # read-only helper
    def persistent(self) -> bool:  # true if the key survives a restart
        return self._keyring is not None  # only with a real keychain

    def set(self, provider: str, key: str) -> None:  # store a key
        if self._keyring:  # keychain available
            self._keyring.set_password(KEYRING_SERVICE, provider, key)  # save in Credential Manager
        else:  # no keychain
            self._memory[provider] = key  # keep in memory only

    def get(self, provider: str) -> str | None:  # read a key
        if self._keyring:  # keychain available
            return self._keyring.get_password(KEYRING_SERVICE, provider)  # read from Credential Manager
        return self._memory.get(provider)  # read from memory

    def clear(self, provider: str) -> None:  # delete a key
        if self._keyring:  # keychain available
            try:  # deleting a missing key raises
                self._keyring.delete_password(KEYRING_SERVICE, provider)  # remove it
            except Exception:  # key was not there
                pass  # nothing to delete
        self._memory.pop(provider, None)  # also clear the memory copy


def mask_key(key: str | None) -> str:  # show a key safely, for example "sk-ant-…a1b2"
    if not key:  # no key set
        return "not set"  # plain text
    return f"{key[:7]}…{key[-4:]}" if len(key) > 12 else "set"  # first 7 and last 4 characters only
