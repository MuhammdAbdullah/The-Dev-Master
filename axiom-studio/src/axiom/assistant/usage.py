"""Usage and estimated cost of assistant requests, kept per month next to settings.json (never with the key)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # month keys and time stamps
import json  # usage file format
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths

from ..core.settings import Settings, settings_dir  # settings and their folder

PRICES_PER_MTOK: dict[str, tuple[float, float, float]] = {  # model -> (input, output, cache read) in USD per million tokens (list prices, Nov 2026)
    "claude-fable-5-2": (8.0, 40.0, 0.20),  # Fable 5.2
    "claude-opus-5-5": (4.0, 20.0, 0.20),  # Opus 5.5 (default)
    "claude-opus-5": (5.0, 25.0, 0.50),  # Opus 5
    "claude-opus-4-8": (5.0, 25.0, 0.50),  # Opus 4.8
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),  # Sonnet 5.5
    "claude-sonnet-5": (2.0, 10.0, 0.20),  # Sonnet 5
    "claude-haiku-5-5": (0.10, 0.50, 0.01),  # Haiku 5.5
}  # end of table
CACHE_WRITE_FACTOR = 1.25  # five-minute cache writes cost 1.25 x the input price
PRICE_NOTE = "Estimate from list prices; your Anthropic Console bill is the real figure."  # shown beside every cost


@dataclass  # plain record
class Usage:  # tokens of one API response
    model: str  # model that answered
    input_tokens: int = 0  # uncached input
    output_tokens: int = 0  # output (thinking included)
    cache_read_tokens: int = 0  # input served from the prompt cache
    cache_write_tokens: int = 0  # input written to the prompt cache

    def cost_usd(self) -> float:  # estimated cost
        price_in, price_out, price_read = PRICES_PER_MTOK.get(self.model, PRICES_PER_MTOK["claude-opus-5-5"])  # unknown models priced like the default
        return (self.input_tokens * price_in + self.output_tokens * price_out + self.cache_read_tokens * price_read  # parts
                + self.cache_write_tokens * price_in * CACHE_WRITE_FACTOR) / 1_000_000  # per million

    def __add__(self, other: "Usage") -> "Usage":  # sum two usages (same model kept from the left)
        return Usage(self.model or other.model, self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens,  # tokens
                     self.cache_read_tokens + other.cache_read_tokens, self.cache_write_tokens + other.cache_write_tokens)  # cache tokens


@dataclass  # plain record
class MonthRecord:  # one month of usage
    month: str  # "2026-12"
    requests: int = 0  # API calls
    cost_usd: float = 0.0  # estimated spend
    input_tokens: int = 0  # all input (cached included)
    output_tokens: int = 0  # all output
    by_workspace: dict[str, float] = field(default_factory=dict)  # spend per workspace id


class UsageTracker:  # keeps the monthly totals and feeds Settings' budget
    """Writes assistant_usage.json in the settings folder; the API key is never part of it."""  # class purpose

    def __init__(self, settings: Settings, folder: Path | None = None, today: datetime.date | None = None) -> None:  # load or start
        self.settings = settings  # user settings (limit and spent figure)
        self.folder = folder  # settings folder (None = default)
        self._today = today  # fixed date for tests
        self.path = (folder or settings_dir()) / "assistant_usage.json"  # file
        self.months: dict[str, MonthRecord] = {}  # month -> record
        if self.path.exists():  # saved before
            try:  # damaged files must not stop the app
                data = json.loads(self.path.read_text(encoding="utf-8"))  # read
                self.months = {m["month"]: MonthRecord(**m) for m in data.get("months", [])}  # records
            except Exception:  # unreadable
                self.months = {}  # start again
        self._sync_settings()  # month rollover

    def month_key(self) -> str:  # "YYYY-MM" for today
        day = self._today or datetime.date.today()  # date
        return f"{day.year:04d}-{day.month:02d}"  # key

    def current(self) -> MonthRecord:  # this month's record
        key = self.month_key()  # this month
        if key not in self.months:  # first use this month
            self.months[key] = MonthRecord(key)  # new record
        return self.months[key]  # record

    def _sync_settings(self) -> None:  # make Settings show this month's spend (resets on a new month)
        self.settings.ai_spent_this_month_usd = round(self.current().cost_usd, 4)  # figure used by the budget check

    def record(self, usage: Usage, workspace: str = "") -> float:  # add one response; returns its cost
        cost = usage.cost_usd()  # estimate
        rec = self.current()  # this month
        rec.requests += 1  # count
        rec.cost_usd += cost  # add
        rec.input_tokens += usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens  # all input
        rec.output_tokens += usage.output_tokens  # output
        if workspace:  # per workspace
            rec.by_workspace[workspace] = rec.by_workspace.get(workspace, 0.0) + cost  # add
        self._sync_settings()  # budget figure
        self.save()  # keep it
        return cost  # for the panel

    def state(self) -> str:  # ok, warn or paused (from Settings' monthly limit)
        return self.settings.ai_budget_state()  # same rule as Settings

    def summary(self) -> str:  # one line for the panel
        rec = self.current()  # this month
        limit = self.settings.ai_monthly_limit_usd  # limit
        tail = f" of ${limit:.2f}" if limit > 0 else ""  # limit text
        return f"This month: ${rec.cost_usd:.2f}{tail} · {rec.requests} requests"  # text

    def save(self) -> None:  # write the usage file and Settings
        self.path.parent.mkdir(parents=True, exist_ok=True)  # folder
        data = {"note": PRICE_NOTE, "months": [asdict(m) for m in self.months.values()]}  # content
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")  # write
        try:  # settings may live elsewhere in tests
            self.settings.save(self.folder)  # persist the spent figure
        except OSError:  # read-only folder
            pass  # the usage file is still written
