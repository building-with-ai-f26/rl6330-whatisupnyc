"""Each reader's list is made by the AI at most once a New York day, then saved and shown again.

A new list is made when the reader has none from today, or saved new preferences after their
latest list. Making one is the slow part (the free model takes about a minute); showing a
saved one is instant.
"""
from datetime import datetime

from app import db
from app.pictures import is_copy
from app.ai import AIClient, AIUnavailable
from app.models import Pick, SavedIssue, ScoredEvent, Subscriber
from app.newsletter import NY, Taste, choose_picks

# One AI call picks this many; the list shows the first PICKS_SHOWN and keeps the rest behind
# "Show more", already in the page, so showing them needs no wait.
PICKS_MADE = 16
PICKS_SHOWN = 8
# Why an event the reader tapped on the start page leads their first list.
ADDED_AT_SIGN_UP = "You added this when you signed up."


def _carried(conn: db.Database, reader: Subscriber, now: datetime) -> list[Pick]:
    """The picks "More like these" keeps: today's list for the reader's current preferences, without
    events that are over. An older list (left open overnight, or from before new preferences) isn't kept."""
    latest = db.latest_issue(conn, reader.id, reader.list_id)
    if latest is None or needs_new_list(latest, reader, now):
        return []
    return [Pick(p.event, p.reason, False, p.extra) for p in saved_picks(conn, latest) if not p.event.event.is_over(now)]


def _pinned(conn: db.Database, reader: Subscriber, events: list[ScoredEvent]) -> list[Pick]:
    """The reader's saved events the site still recommends, for the top of their first list: at sign-up
    these are the events they tapped on the start page."""
    saved = db.marked_ids(conn, reader.id, reader.list_id, "liked")
    if not saved:
        return []
    by_id = {event.id: event for event in events}
    return [Pick(by_id[i], ADDED_AT_SIGN_UP) for i in saved if i in by_id]


def needs_new_list(latest: SavedIssue | None, reader: Subscriber, now: datetime) -> bool:
    if latest is None or latest.made_on != now.astimezone(NY).date():
        return True
    return reader.changed_at is not None and reader.changed_at > latest.made_at


def saved_picks(conn: db.Database, latest: SavedIssue) -> list[Pick]:
    """The saved list's picks, in order, leaving out any event that no longer exists."""
    events = db.events_by_ids(conn, [saved.event_id for saved in latest.picks])
    return [Pick(events[saved.event_id], saved.reason, saved.more_like, saved.extra)
            for saved in latest.picks if saved.event_id in events]


def taste_for(conn: db.Database, reader: Subscriber, more_like_ids: list[int] | None = None) -> Taste:
    """This list's Liked and Going events, the reader's rated events, and any they asked for more like, by name."""
    liked, going = db.dashboard_data(conn, reader.id, reader.list_id)[:2]
    saved = list(dict.fromkeys(liked + going))
    rated = db.ratings(conn, reader.id)
    more = list(more_like_ids or [])
    events = db.events_by_ids(conn, saved + list(rated) + more)

    def names(ids):
        # Only events the site still recommends steer the AI.
        return [events[i].event.name for i in ids if i in events and events[i].score.eligible]

    return Taste(
        saved=names(saved),
        liked=names([i for i, stars in rated.items() if stars >= 4]),
        disliked=names([i for i, stars in rated.items() if stars <= 2]),
        more_like=names(more),
    )


def make_list(
    conn: db.Database, ai: AIClient, reader: Subscriber, now: datetime, more_like_ids: list[int] | None = None
) -> list[Pick]:
    """Asks the AI for a new list and saves it. If the AI is unavailable, nothing is saved.

    With more_like_ids ("More like these"), the new picks go on top of the reader's current list,
    which stays as it was, as long as it is still today's list for their current preferences."""
    events, sent = db.eligible_events(conn, now), db.sent_event_ids(conn, reader.id)
    current = _carried(conn, reader, now) if more_like_ids else []
    # A reader's first list (nothing shown to them yet) starts with the events they saved, which at
    # sign-up are the ones they tapped on the start page. Later lists don't pin them.
    pinned = [] if more_like_ids or sent else _pinned(conn, reader, events)
    # Never offer again what's on the list, shown or behind "Show more", nor another night of a
    # show already on it.
    kept = current + pinned
    skip = sent | {pick.event.id for pick in kept}
    names = {pick.event.event.name.casefold() for pick in kept}
    offer = [event for event in events if event.event.name.casefold() not in names
             and not any(is_copy(event.event, pick.event.event) for pick in kept)]
    taste = taste_for(conn, reader, more_like_ids)
    chosen = choose_picks(reader, offer, ai, now=now, max_picks=PICKS_MADE, sent_ids=skip, taste=taste)
    if not chosen and any(event.id not in skip for event in offer):
        # There were events to offer but no usable answer: try again next time, like a busy AI,
        # rather than saving an empty list for the rest of the day.
        raise AIUnavailable("the AI's answer had no usable picks")
    # Pinned events are always shown; the AI's picks fill the rest of the first PICKS_SHOWN.
    new = pinned + [Pick(p.event, p.reason, bool(more_like_ids), n + len(pinned) >= PICKS_SHOWN)
                    for n, p in enumerate(chosen)]
    if more_like_ids:
        # The AI can take a minute. Read the list again: another tab may have revealed picks or
        # added a batch meanwhile, and none of that should be lost or hidden again.
        new_ids, seen = {pick.event.id for pick in new}, db.sent_event_ids(conn, reader.id)
        current = [Pick(p.event, p.reason, False, p.extra and p.event.id not in seen)
                   for p in _carried(conn, reader, now) if p.event.id not in new_ids]
    picks = new + current
    db.save_issue(conn, reader.id, picks, now, reader.list_id)
    return picks
