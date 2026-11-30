"""The start page's moving strip of upcoming events a visitor can tap to add to their first list.

Up to 20 checked events, no NYU campus listings, one night per show: big events with a picture (highest
points first, at most 2 per category), with pop-ups spread through them, then Muse's holiday events and
markets, then more big events. Readers never see the points."""
import logging
import re
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta

from app import db
from app.models import ScoredEvent
from app.pictures import is_copy

log = logging.getLogger(__name__)

MAX_CARDS = 20
MAX_BIG = 14
MAX_POP_UPS = 6
BIG_FROM_POINTS = 30
PER_CATEGORY = 2
# One pop-up after every this many big events.
BIG_BETWEEN_POP_UPS = 2
LEFT_OUT_SOURCES = {"nyu_engage"}
MUSE_SOURCE = "intake"
POP_UP = re.compile(r"\bpop[- ]?up", re.IGNORECASE)
MUSE_KINDS = re.compile(r"holiday|market", re.IGNORECASE)
SAMPLE_SALE = re.compile(r"sample sale", re.IGNORECASE)
# The production server is far from the database, so the start page reads the strip at most this often.
KEEP_FOR = timedelta(minutes=10)
RETRY_AFTER = timedelta(minutes=1)


def _text(item: ScoredEvent) -> str:
    return f"{item.event.category or ''} {item.event.name}"


def _category(item: ScoredEvent) -> str:
    first = (item.event.category or "").split(",")[0].strip().casefold()
    return first or item.event.source


def _is_pop_up(item: ScoredEvent) -> bool:
    return bool(POP_UP.search(_text(item)))


def _is_big(item: ScoredEvent) -> bool:
    return bool(item.event.image_url) and item.score.total >= BIG_FROM_POINTS and not _is_pop_up(item)


def _is_muse_fill(item: ScoredEvent) -> bool:
    return (item.event.source == MUSE_SOURCE and bool(MUSE_KINDS.search(item.event.category or ""))
            and not SAMPLE_SALE.search(_text(item)) and not _is_pop_up(item))


def choose(events: list[ScoredEvent]) -> list[ScoredEvent]:
    """The strip's events, in the order shown, from the events the site recommends."""
    # Best first, then the earliest night of a show.
    pool = sorted(
        (e for e in events if e.event.source not in LEFT_OUT_SOURCES and "postponed" not in e.event.name.casefold()),
        key=lambda e: (-e.score.total, e.event.start),
    )
    taken: list[ScoredEvent] = []

    def free(item: ScoredEvent) -> bool:
        # Not another night, or another listing, of a show already on the strip.
        name = item.event.name.casefold()
        return not any(t.event.name.casefold() == name or is_copy(t.event, item.event) for t in taken)

    def take(candidates, limit: int, per_category: Counter | None = None) -> list[ScoredEvent]:
        kept = []
        for item in candidates:
            if len(kept) >= limit:
                break
            if not free(item) or (per_category is not None and per_category[_category(item)] >= PER_CATEGORY):
                continue
            if per_category is not None:
                per_category[_category(item)] += 1
            kept.append(item)
            taken.append(item)
        return kept

    per_category: Counter[str] = Counter()
    big = [e for e in pool if _is_big(e)]
    shown_big = take(big, MAX_BIG, per_category)
    # Pop-ups all score about the same, so ones with a picture go first.
    pop_ups = take(sorted((e for e in pool if _is_pop_up(e)), key=lambda e: not e.event.image_url), MAX_POP_UPS)

    cards: list[ScoredEvent] = []
    waiting = list(pop_ups)
    for n, item in enumerate(shown_big, start=1):
        cards.append(item)
        if n % BIG_BETWEEN_POP_UPS == 0 and waiting:
            cards.append(waiting.pop(0))
    cards += waiting

    muse = sorted((e for e in pool if _is_muse_fill(e)), key=lambda e: not e.event.image_url)
    cards += take(muse, MAX_CARDS - len(cards))
    cards += take(big, MAX_CARDS - len(cards), per_category)
    return cards


class Strip:
    """Keeps the strip for KEEP_FOR, so most start-page visits never wait on the database."""

    def __init__(self, load: Callable[[object, datetime], list[ScoredEvent]] = db.eligible_events):
        self._load = load
        self._made_at: datetime | None = None
        self._cards: list[ScoredEvent] = []

    def events(self, conn, now: datetime) -> list[ScoredEvent]:
        if self._made_at is None or now - self._made_at >= KEEP_FOR or now < self._made_at:
            try:
                self._cards = choose(self._load(conn, now))
                self._made_at = now
            except Exception:
                # The start page must never fail because of the strip: keep the last one (or none) and
                # try the database again in a minute.
                log.exception("Couldn't load the start page's strip")
                self._made_at = now - KEEP_FOR + RETRY_AFTER
        return [item for item in self._cards if not item.event.is_over(now)]
