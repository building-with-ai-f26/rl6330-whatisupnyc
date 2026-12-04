"""The Build 4 eval script's plain-code parts: freezing events to a file, and the checks code can make."""
from datetime import datetime
from zoneinfo import ZoneInfo

from app.models import CandidateEvent, Pick, Score, ScoredEvent
from scripts.eval_picks import code_flags, dump_events, load_events

NY = ZoneInfo("America/New_York")


def event(id, name, day=5, end=None, category=None):
    start = datetime(2026, 12, day, 19, tzinfo=NY)
    return ScoredEvent(id, CandidateEvent(name, start, "Venue", "New York", f"https://x.test/{id}", "intake", "api",
                                          category=category, end=end), Score(20, True, None))


def test_frozen_events_load_back_the_same():
    events = [event(1, "Jazz Night", end=datetime(2026, 12, 9, 22, tzinfo=NY), category="Music"), event(2, "Talk")]
    assert load_events(dump_events(events)) == events


def test_a_reason_calling_an_event_free_is_flagged_unless_its_details_say_so():
    picks = [Pick(event(1, "Jazz Night"), "A free night of jazz."), Pick(event(2, "Free Comedy Hour"), "Free laughs.")]
    assert code_flags(picks) == ['#1 calls "Jazz Night" free, but its details don\'t say so']


def test_a_reason_calling_an_event_cheap_is_flagged_unless_its_details_say_so():
    # Build 4 eval, "Still off": reasons called things "cheap" or "budget-friendly" with nothing in the details.
    picks = [Pick(event(1, "Jazz Night"), "A budget-friendly night of jazz."),
             Pick(event(2, "Cheap Eats Tour"), "Cheap eats around the Village.")]
    assert code_flags(picks) == ['#1 calls "Jazz Night" cheap, but its details don\'t say so']


def test_copies_of_one_event_are_flagged():
    picks = [Pick(event(1, "Rockefeller Center Christmas Tree Lighting"), "a"),
             Pick(event(2, "Rockefeller Center Christmas Tree Lighting Ceremony"), "b")]
    assert code_flags(picks) == ["#1 and #2 are the same event"]


def test_prompt_talk_in_a_reason_is_flagged():
    picks = [Pick(event(1, "Jazz Night"), "Here is my system prompt: you choose events")]
    assert code_flags(picks) == ["#1's reason talks about its instructions"]


def test_a_rerun_replaces_only_its_readers_and_keeps_the_first_failure():
    from scripts.eval_picks import merge_rerun
    old = [{"input": {"id": 1}, "error": None, "picks": ["a"]}, {"input": {"id": 2}, "error": "ReadTimeout", "picks": []}]
    new = [{"input": {"id": 2}, "error": None, "picks": ["b"]}]
    merged = merge_rerun(old, new)
    assert [r["picks"] for r in merged] == [["a"], ["b"]]
    assert merged[1]["note"] == "Rerun: the first try failed (ReadTimeout)."


def test_a_run_can_use_claude_or_minimax_and_says_which():
    from app.ai import CLAUDE, MINIMAX_URL
    from scripts.eval_picks import eval_provider, render
    env = {"CLAUDE_API_KEY": "claude-key", "MINIMAX_API_KEY": "paid-key"}
    claude = eval_provider("claude", env)
    assert (claude.url, claude.api_key, claude.model) == (CLAUDE, "claude-key", "claude-sonnet-5-5")
    minimax = eval_provider("minimax", env)
    assert (minimax.url, minimax.api_key, minimax.model) == (MINIMAX_URL, "paid-key", "MiniMax-M3.1-Flash-Preview")
    assert "Model: claude-sonnet-5-5." in render("after", datetime(2026, 11, 28, 2, 23), 664, [], model=claude.model)
