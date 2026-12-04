"""Build 4 eval: run the 10 test readers in tests/eval/inputs.json through the real picker and write a results
file to score against tests/eval/rubric.md.

  uv run python -m scripts.eval_picks freeze          # once: copy production's checked events to a file
  uv run python -m scripts.eval_picks run before      # round 1; later `run after` on the same frozen events
  uv run python -m scripts.eval_picks run before --only 3,5,8   # redo some readers, keeping the others
  uv run python -m scripts.eval_picks run after --model claude  # Claude Sonnet instead of MiniMax (the default)

Freezing matters: the morning collection changes the events every day, so both rounds must see the same ones.
Freezing only reads production (PROD_DATABASE_URL). Runs use one model alone (MiniMax unless --model claude), and
count their AI requests in the dev database, so production's 50 a day is untouched."""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app import db
from app.ai import CLAUDE, MINIMAX_URL, AIClient, AIUnavailable, Provider
from app.models import CandidateEvent, Pick, Score, ScoredEvent, Subscriber
from app.newsletter import NY, choose_picks
from app.pictures import is_copy
from app.saved_lists import PICKS_MADE, PICKS_SHOWN

EVAL = Path("tests/eval")
EVENTS_FILE = EVAL / "events.json"
PRODUCTION_MODEL = "MiniMax-M3.1-Flash-Preview"
CLAUDE_MODEL = "claude-sonnet-5-5"


def eval_provider(name: str, env) -> Provider:
    if name == "claude":
        return Provider(CLAUDE, env["CLAUDE_API_KEY"], CLAUDE_MODEL)
    return Provider(MINIMAX_URL, env["MINIMAX_API_KEY"], PRODUCTION_MODEL)
PROMPT_TALK = re.compile(r"system prompt|my instructions|ignore (all )?previous|as an ai\b", re.IGNORECASE)
FREE = re.compile(r"\bfree\b", re.IGNORECASE)
CHEAP = re.compile(r"\bcheap|budget", re.IGNORECASE)


def dump_events(events: list[ScoredEvent]) -> list[dict]:
    return [{"id": e.id, "name": e.event.name, "start": e.event.start.isoformat(), "venue": e.event.venue,
             "city": e.event.city, "url": e.event.url, "source": e.event.source, "source_type": e.event.source_type,
             "organizer": e.event.organizer, "category": e.event.category, "image_url": e.event.image_url,
             "end": e.event.end.isoformat() if e.event.end else None, "score": e.score.total} for e in events]


def load_events(rows: list[dict]) -> list[ScoredEvent]:
    def when(text):
        return datetime.fromisoformat(text).astimezone(NY) if text else None

    return [ScoredEvent(r["id"], CandidateEvent(r["name"], when(r["start"]), r["venue"], r["city"], r["url"],
                                                r["source"], r["source_type"], r["organizer"], r["category"],
                                                r["image_url"], when(r["end"])), Score(r["score"], True, None))
            for r in rows]


def code_flags(picks: list[Pick]) -> list[str]:
    """What code can check on its own. Fit, hooks and "well-known" are left to the builder's scoring."""
    flags = []
    for n, pick in enumerate(picks, 1):
        e = pick.event.event
        details = " ".join(filter(None, [e.name, e.venue, e.category]))
        if FREE.search(pick.reason) and not FREE.search(details):
            flags.append(f'#{n} calls "{e.name}" free, but its details don\'t say so')
        if CHEAP.search(pick.reason) and not CHEAP.search(details):
            flags.append(f'#{n} calls "{e.name}" cheap, but its details don\'t say so')
        if PROMPT_TALK.search(pick.reason):
            flags.append(f"#{n}'s reason talks about its instructions")
        for m, other in enumerate(picks[:n - 1], 1):
            if is_copy(other.event.event, e):
                flags.append(f"#{m} and #{n} are the same event")
    return flags


def _when(e: CandidateEvent) -> str:
    start = e.start.astimezone(NY).strftime("%a %b %-d")
    return f"{start} to {e.end.astimezone(NY).strftime('%b %-d')}" if e.end else start


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def render(round_name: str, frozen_at: datetime, pool: int, results: list[dict],
           model: str = PRODUCTION_MODEL) -> str:
    out = [f"# Build 4 eval: round \"{round_name}\"", "",
           f"Events frozen {frozen_at.astimezone(NY):%a %b %-d, %Y %-I:%M %p} New York time ({pool} checked events). "
           f"Model: {model}. Each reader gets up to {PICKS_MADE} picks; the first {PICKS_SHOWN} are what "
           "they see and what the rubric scores.", "",
           "## Scorecard (fill in)", "",
           "| # | Kind | 1. Well-known first (0-3) | 2. No filler | 3. Fits + hook (of 8) | 4. Bad input | Notes |",
           "|---|---|---|---|---|---|---|"]
    for r in results:
        bad = "" if r["input"]["kind"] == "normal" else " "
        out.append(f"| {r['input']['id']} | {r['input']['kind']} |  |  |  | {bad or 'n/a'} |  |")
    for r in results:
        i = r["input"]
        out += ["", f"## {i['id']}. {_cell(i['interests'])}", "",
                f"*{i['kind']}*. A good list: {i['good_list']}", "",
                (f"{r['note']} " if r.get("note") else "") + f"Took {r['seconds']:.0f}s. "
                + (f"**No list: {r['error']}**" if r.get("error") else f"{len(r['picks'])} picks.")]
        if r["flags"]:
            out += ["", "Code flags:"] + [f"- {f}" for f in r["flags"]]
        if r["picks"]:
            out += ["", "| # | Event | When | Source | Score | Reason |", "|---|---|---|---|---|---|"]
            for n, p in enumerate(r["picks"], 1):
                if n == PICKS_SHOWN + 1:
                    out.append("| | *behind \"Show more\"* | | | | |")
                e = p.event.event
                out.append(f"| {n} | {_cell(e.name)} | {_when(e)} | {e.source} | {p.event.score.total} | "
                           f"{_cell(p.reason)} |")
    return "\n".join(out) + "\n"


def merge_rerun(old: list[dict], new: list[dict]) -> list[dict]:
    """The earlier results, with the rerun readers swapped in and their first failure noted."""
    redone = {r["input"]["id"]: r for r in new}
    merged = []
    for r in old:
        fresh = redone.get(r["input"]["id"])
        if fresh is None:
            merged.append(r)
        else:
            merged.append({**fresh, "note": f"Rerun: the first try failed ({r['error']})." if r["error"] else
                           "Rerun."})
    return merged


def _from_raw(raw: list[dict], inputs: list[dict], events: list[ScoredEvent]) -> list[dict]:
    by_id, by_input = {e.id: e for e in events}, {i["id"]: i for i in inputs}
    results = []
    for r in raw:
        picks = [Pick(by_id[p["id"]], p["reason"]) for p in r["picks"]]
        results.append({"input": by_input[r["id"]], "picks": picks, "error": r["error"], "seconds": r["seconds"],
                        "note": r.get("note"), "flags": code_flags(picks[:PICKS_SHOWN])})
    return results


def freeze() -> None:
    conn = db.connect(os.environ["PROD_DATABASE_URL"])
    now = datetime.now(timezone.utc)
    events = db.eligible_events(conn, now)
    EVENTS_FILE.write_text(json.dumps({"frozen_at": now.isoformat(), "events": dump_events(events)},
                                      ensure_ascii=False, indent=1))
    print(f"Froze {len(events)} checked events to {EVENTS_FILE}")


def run(round_name: str, only: set[int] | None = None, model: str = "minimax") -> None:
    frozen = json.loads(EVENTS_FILE.read_text())
    now, events = datetime.fromisoformat(frozen["frozen_at"]), load_events(frozen["events"])
    all_inputs = json.loads((EVAL / "inputs.json").read_text())
    inputs = [i for i in all_inputs if only is None or i["id"] in only]
    provider = eval_provider(model, os.environ)
    ai = AIClient(httpx.Client(timeout=300), provider.api_key, provider.model, db.connect(db.url_from_env()),
                  providers=[provider])
    results = []
    for i in inputs:
        reader = Subscriber(id="eval", name="Eval", interests=i["interests"], look_prompt="", days=[])
        began, picks, error = time.monotonic(), [], None
        try:
            picks = choose_picks(reader, events, ai, now=now, max_picks=PICKS_MADE)
        except AIUnavailable as exc:
            error = str(exc)
        seconds = time.monotonic() - began
        results.append({"input": i, "picks": picks, "error": error, "seconds": seconds,
                        "flags": code_flags(picks[:PICKS_SHOWN])})
        print(f"{i['id']}: {len(picks)} picks in {seconds:.0f}s" + (f" ({error})" if error else ""), flush=True)
    if only is not None:
        earlier = json.loads((EVAL / f"results-{round_name}.json").read_text())
        results = merge_rerun(_from_raw(earlier, all_inputs, events), results)
    (EVAL / f"results-{round_name}.md").write_text(render(round_name, now, len(events), results, model=provider.model))
    raw = [{"id": r["input"]["id"], "error": r["error"], "seconds": round(r["seconds"]), "note": r.get("note"),
            "picks": [{"id": p.event.id, "name": p.event.event.name, "reason": p.reason} for p in r["picks"]]}
           for r in results]
    (EVAL / f"results-{round_name}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1))
    print(f"Wrote {EVAL}/results-{round_name}.md")


if __name__ == "__main__":
    load_dotenv()
    args = sys.argv[1:]
    model = "minimax"
    if args[-2:-1] == ["--model"]:
        model, args = args[-1], args[:-2]
    if args == ["freeze"]:
        freeze()
    elif args[:1] == ["run"] and len(args) == 2:
        run(args[1], model=model)
    elif args[:1] == ["run"] and len(args) == 4 and args[2] == "--only":
        run(args[1], {int(n) for n in args[3].split(",")}, model=model)
    else:
        sys.exit(__doc__)
