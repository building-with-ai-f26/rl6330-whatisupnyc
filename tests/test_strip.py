"""The start page's moving strip: which events it shows, and how long it keeps them."""
from datetime import datetime, timedelta

from app import strip
from app.models import Score, ScoredEvent
from tests.conftest import NY, make_event

NOW = datetime(2026, 11, 2, 12, tzinfo=NY)
PICTURE = "https://reliable.example/p.jpg"
_ids = iter(range(1, 10_000))


def scored(name, points=40, picture=PICTURE, category="Music", source="ticketmaster", day=0, start=None):
    start = start or datetime(2026, 11, 10, 20, tzinfo=NY) + timedelta(days=day)
    event = make_event(name=name, category=category, source=source, image_url=picture, start=start)
    return ScoredEvent(next(_ids), event, Score(points, True))


def names(events):
    return [e.event.name for e in events]


def test_big_events_need_a_picture_and_30_points_highest_first():
    events = [scored("Low", 29), scored("Mid", 50, category="Sports"), scored("No picture", 90, picture=None),
              scored("Top", 80, category="Theater")]
    assert names(strip.choose(events)) == ["Top", "Mid"]


def test_at_most_two_per_category_and_the_category_is_its_first_part():
    events = [scored(f"Concert {n}", 90 - n, category=f"Music, Rock {n}") for n in range(4)]
    events.append(scored("No category", 50, category=None, source="nyc_parks"))
    assert names(strip.choose(events)) == ["Concert 0", "Concert 1", "No category"]


def test_fourteen_big_events_then_muse_then_more_big_events():
    events = [scored(f"Big {n}", 90 - n, category=f"Kind {n}") for n in range(20)]
    events.append(scored("Winter Village", 20, category="Holiday Market", source="intake"))
    assert names(strip.choose(events)) == (
        [f"Big {n}" for n in range(14)] + ["Winter Village"] + [f"Big {n}" for n in range(14, 19)]
    )


def test_campus_listings_postponed_shows_and_repeat_nights_are_left_out():
    events = [
        scored("Campus Talk", 90, source="nyu_engage", category="Talks"),
        scored("Big Show (Postponed)", 90, category="Theater"),
        scored("Knicks vs Celtics", 80, category="Sports", day=3),
        scored("Knicks vs Celtics", 80, category="Sports", day=1),
        scored("Macy's Parade Balloon Inflation", 70, category="Holiday", day=2),
        scored("Macy's Thanksgiving Day Parade Balloon Inflation", 60, category="Parade", day=2),
    ]
    chosen = strip.choose(events)
    assert names(chosen) == ["Knicks vs Celtics", "Macy's Parade Balloon Inflation"]
    assert chosen[0].event.start.day == 11  # the earliest night


def test_pop_ups_come_after_every_two_big_events_pictures_first():
    big = [scored(f"Big {n}", 90 - n, category=f"Kind {n}") for n in range(5)]
    pops = [
        scored("Plain Pop-Up Shop", 20, picture=None, category="Shopping"),
        scored("Brand popup", 20, category="Shopping"),
        scored("Cafe", 20, category="Pop-up, Food"),
    ]
    assert names(strip.choose(big + pops)) == [
        "Big 0", "Big 1", "Brand popup", "Big 2", "Big 3", "Cafe", "Big 4", "Plain Pop-Up Shop",
    ]


def test_at_most_six_pop_ups():
    pops = [scored(f"Pop-up {n}", 20, category=f"Kind {n}") for n in range(9)]
    assert len(strip.choose(pops)) == 6


def test_empty_slots_fill_from_muse_holiday_events_and_markets_not_sample_sales():
    big = [scored("Big", 90, category="Music")]
    muse = [
        scored("Winter Village", 20, category="Holiday Market", source="intake"),
        scored("No picture fair", 25, picture=None, category="Holiday", source="intake"),
        scored("Designer Sample Sale", 20, category="Market, Sample sale", source="intake"),
        scored("Muse comedy", 20, category="Comedy", source="intake"),
        scored("Not Muse market", 30, category="Market", source="nyc_parks", picture=None),
    ]
    assert names(strip.choose(big + muse)) == ["Big", "Winter Village", "No picture fair"]


def test_never_more_than_twenty():
    events = ([scored(f"Big {n}", 90, category=f"Kind {n}") for n in range(20)]
              + [scored(f"Pop-up {n}", 20, category=f"Pop {n}") for n in range(10)]
              + [scored(f"Market {n}", 20, category="Market", source="intake") for n in range(10)])
    chosen = strip.choose(events)
    assert len(chosen) == 20 and sum("Pop-up" in name for name in names(chosen)) == 6


def test_the_strip_is_kept_ten_minutes():
    loads = []

    def load(conn, now):
        loads.append(now)
        return [scored("Big", 90)]

    cache = strip.Strip(load)
    assert names(cache.events("conn", NOW)) == ["Big"]
    cache.events("conn", NOW + timedelta(minutes=9))
    assert len(loads) == 1
    cache.events("conn", NOW + timedelta(minutes=10))
    assert len(loads) == 2


def test_a_kept_strip_drops_events_that_are_over():
    cache = strip.Strip(lambda conn, now: [scored("Soon", 90, start=NOW + timedelta(minutes=5))])
    assert names(cache.events("conn", NOW)) == ["Soon"]
    assert cache.events("conn", NOW + timedelta(minutes=6)) == []


def test_a_database_error_keeps_the_last_strip_and_never_breaks_the_start_page():
    answers = [[scored("Knicks", 90)], RuntimeError("database down"), RuntimeError("database down")]

    def load(conn, now):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    cache = strip.Strip(load)
    assert names(cache.events(None, NOW)) == ["Knicks"]
    # Ten minutes later the reload fails: the last strip stays up.
    assert names(cache.events(None, NOW + timedelta(minutes=11))) == ["Knicks"]
    # A fresh server whose first load fails shows no strip rather than an error page.
    assert strip.Strip(lambda conn, now: (_ for _ in ()).throw(RuntimeError("down"))).events(None, NOW) == []
