"""Help topics for the Mechanical CAD workspace (no Qt needed).

Topics are plain markdown files in axiom-studio/docs/help/cad/. Format of one file:

    # Title of the topic
    Tools: Extrude, Extruded cut        (ribbon button names this page explains; optional)
    Keywords: boss, depth, sketch       (extra search words; optional)

    Body in markdown...

Search is a simple word match (title counts most, then keywords and tool names, then the body).
"""  # module purpose

from __future__ import annotations  # modern hints

import re  # parsing
from dataclasses import dataclass, field  # records
from pathlib import Path  # paths

def _find_dir() -> Path:  # axiom-studio/docs/help/cad in a checkout, <app>/docs/help/cad in the packaged app (see packaging/axiom-studio.spec)
    here = Path(__file__).resolve()  # this file
    for up in (3, 2):  # checkout (src/axiom/workspaces), packaged (_internal/axiom/workspaces)
        cand = here.parents[up] / "docs" / "help" / "cad"  # candidate
        if cand.is_dir():  # found
            return cand  # it
    return here.parents[3] / "docs" / "help" / "cad"  # default (missing: the help panel shows an honest empty list)


HELP_DIR = _find_dir()  # where the markdown pages are
INDEX = "getting-started"  # the topic shown first


@dataclass  # plain record
class Topic:  # one help page
    id: str  # file name without .md
    title: str  # first heading
    tools: list[str] = field(default_factory=list)  # ribbon buttons it explains
    keywords: list[str] = field(default_factory=list)  # extra search words
    body: str = ""  # markdown shown to the user (title line included)
    roadmap: list[str] = field(default_factory=list)  # roadmap rows whose notes become the "Known limits" section


def parse(topic_id: str, text: str) -> Topic:  # one file's text
    lines = text.splitlines()  # lines
    title = next((ln.lstrip("# ").strip() for ln in lines if ln.startswith("#")), topic_id)  # first heading
    tools, keywords, roadmap, keep = [], [], [], []  # parsed
    for ln in lines:  # each line
        low = ln.lower()  # compare
        if low.startswith("tools:"):  # meta line
            tools = [t.strip() for t in ln.split(":", 1)[1].split(",") if t.strip()]  # names
        elif low.startswith("keywords:"):  # meta line
            keywords = [t.strip() for t in ln.split(":", 1)[1].split(",") if t.strip()]  # words
        elif low.startswith("roadmap:"):  # meta line: roadmap rows whose notes are the known limits
            roadmap = [t.strip() for t in ln.split(":", 1)[1].split(";") if t.strip()]  # item names
        else:  # shown text
            keep.append(ln)  # keep
    return Topic(topic_id, title, tools, keywords, "\n".join(keep).strip() + "\n", roadmap)  # topic


def render(topic: Topic, items) -> str:  # markdown to show: the page, then the live Roadmap notes as "Known limits" (never out of date)
    if not topic.roadmap:  # no limits section
        return topic.body  # as is
    state = {"done": "works", "partial": "partly", "planned": "planned"}  # words
    lines = ["", "## Known limits (from the Roadmap)", ""]  # heading
    for name in topic.roadmap:  # each roadmap row
        item = next((i for i in items if i.name == name), None)  # find it
        if item is None:  # renamed or removed
            continue  # skip
        lines.append(f"- **{item.name}** ({state.get(item.status, item.status)}): {item.note or 'no extra notes.'}")  # one line
    return topic.body + "\n".join(lines) + "\n"  # page and limits


def load_topics(folder: Path | None = None) -> dict[str, Topic]:  # every topic, by id
    folder = folder or HELP_DIR  # default place
    out: dict[str, Topic] = {}  # result
    for f in sorted(folder.glob("*.md")) if folder.exists() else []:  # each file
        out[f.stem] = parse(f.stem, f.read_text(encoding="utf-8"))  # parse
    return out  # topics


def search(topics: dict[str, Topic], query: str) -> list[Topic]:  # topics that match every word, best first
    words = [w for w in re.split(r"\W+", query.lower()) if w]  # query words
    if not words:  # nothing typed
        return list(topics.values())  # all
    scored = []  # (score, topic)
    for t in topics.values():  # each topic
        score = 0  # total
        for w in words:  # each word must hit somewhere
            s = 3 * (w in t.title.lower()) + 2 * (any(w in k.lower() for k in t.keywords) or any(w in k.lower() for k in t.tools)) + (w in t.body.lower())  # weighted
            if not s:  # a word is missing
                score = 0  # not a match
                break  # next topic
            score += s  # add
        if score:  # matched
            scored.append((-score, t.title, t))  # sort key
    return [t for _s, _title, t in sorted(scored, key=lambda x: (x[0], x[1]))]  # best first


def topic_for_tool(topics: dict[str, Topic], label: str) -> Topic | None:  # the page for a ribbon button
    low = label.strip().lower()  # compare
    return next((t for t in topics.values() if any(low == n.lower() for n in t.tools)), None)  # first page that lists it


def fallback(label: str, roadmap_note: str = "", status: str = "") -> Topic:  # honest page for a tool with no help file yet
    note = f"\n\nRoadmap state: {status}. {roadmap_note}" if status else ""  # roadmap text
    return Topic("no-help", label, [label], [], f"# {label}\n\nThere is no help page for this tool yet.{note}\n")  # topic
