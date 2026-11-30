"""Tapping events in the start page's strip: they go with the sign-up and lead the first list."""
from datetime import timedelta

from app import db
from app.models import Score
from tests.conftest import make_event
from tests.fakes import ChoosingAI
from tests.test_main import GOOD, NOW, ana_id, client_for, open_list, sign_up_ana, signed_in_ana
from tests.test_saved_lists import Clock

PICTURE = "https://reliable.example/p.jpg"


def add(conn, name, points=40, eligible=True, days=3, **extra):
    event = make_event(name=name, start=NOW + timedelta(days=days), url=f"https://reliable.example/{name}", **extra)
    return db.save_event(conn, event, Score(points, eligible))


def test_tapped_events_are_saved_for_the_new_reader(conn, sites):
    knicks, jazz = add(conn, "Knicks Game"), add(conn, "Jazz Night")
    client = client_for(conn, sites)
    assert sign_up_ana(client, event_ids=[str(knicks), str(jazz)]).status_code == 303
    assert sorted(db.marked_ids(conn, ana_id(client), None, "liked")) == sorted([knicks, jazz])


def test_only_events_the_site_still_recommends_are_saved(conn, sites):
    good = add(conn, "Knicks Game")
    dropped = add(conn, "Dropped Show", eligible=False)
    over = add(conn, "Last Week", days=-3)
    client = client_for(conn, sites)
    response = sign_up_ana(client, event_ids=[str(good), str(good), str(dropped), str(over), "999999", "x"])
    assert response.status_code == 303
    assert db.marked_ids(conn, ana_id(client), None, "liked") == [good]


def test_at_most_twenty_tapped_events_are_kept(conn, sites):
    ids = [add(conn, f"Event {n}", days=3 + n) for n in range(25)]
    client = client_for(conn, sites)
    sign_up_ana(client, event_ids=[str(i) for i in ids])
    assert len(db.marked_ids(conn, ana_id(client), None, "liked")) == 20


def test_tapped_events_alone_are_enough_for_step_one(conn, sites):
    knicks = add(conn, "Knicks Game")
    client = client_for(conn, sites)
    assert sign_up_ana(client, interests="  ", event_ids=[str(knicks)]).status_code == 303
    assert db.marked_ids(conn, ana_id(client), None, "liked") == [knicks]


def test_no_interests_and_only_bogus_taps_is_refused(conn, sites):
    client = client_for(conn, sites)
    assert sign_up_ana(client, interests="", event_ids=["999999"]).status_code == 400


def test_an_email_that_already_has_an_account_saves_nothing(conn, sites):
    knicks = add(conn, "Knicks Game")
    client = client_for(conn, sites)
    sign_up_ana(client)
    client.cookies.clear()
    sign_up_ana(client, event_ids=[str(knicks)])
    assert db.marked_ids(conn, ana_id(client), None, "liked") == []


def test_the_first_list_starts_with_the_tapped_events(conn, sites):
    clock = Clock()
    others = [add(conn, name, points=90) for name in ("Big Concert", "Museum Late", "Park Walk")]
    knicks = add(conn, "Knicks Game", points=35)
    ai = ChoosingAI(how_many=16)
    client = client_for(conn, sites, ai, clock=clock)
    sign_up_ana(client, event_ids=[str(knicks)])
    open_list(client)
    picks = db.latest_issue(conn, ana_id(client)).picks
    assert picks[0].event_id == knicks and picks[0].reason == "You added this when you signed up."
    assert not picks[0].extra
    assert [p.event_id for p in picks].count(knicks) == 1
    assert {p.event_id for p in picks[1:]} == set(others)
    # The AI also sees it as taste.
    assert 'Reader liked or plans to go to these (suggest similar): ["Knicks Game"]' in ai.prompts[0]


def test_later_lists_do_not_pin_saved_events(conn, sites):
    clock = Clock()
    for name in ("Big Concert", "Museum Late", "Park Walk", "Comedy Cellar"):
        add(conn, name, points=90, days=5)
    ai = ChoosingAI(how_many=1)
    client = client_for(conn, sites, ai, clock=clock)
    signed_in_ana(client)
    open_list(client)
    saved = add(conn, "Knicks Game", points=35, days=5)
    db.like_all(conn, ana_id(client), db.reader_lists(conn, ana_id(client))[0][0], [saved], NOW)
    clock.now += timedelta(days=1)
    open_list(client)
    picks = db.latest_issue(conn, ana_id(client)).picks
    assert ai.calls == 2 and saved not in [p.event_id for p in picks]


def test_start_page_shows_the_strip_and_no_paste_box(conn, sites):
    add(conn, "Knicks Game", points=80, image_url=PICTURE, category="Sports")
    add(conn, "Holiday Pop-Up Shop", points=20, category="Shopping")
    html = client_for(conn, sites).get("/").text
    assert 'class="ticker"' in html and 'aria-label="Events coming up in NYC' in html
    assert "Knicks Game" in html and "Holiday Pop-Up Shop" in html
    # A pop-up without a picture gets the list page's own drawn picture.
    assert "/static/pictures/" in html
    assert 'aria-pressed="false"' in html and "Added to your list" in html
    # Readers never see points.
    assert "80" not in html.split('class="ticker"', 1)[1].split("</aside>", 1)[0]
    assert "Saw an event on social media" not in html and 'action="/paste' not in html


def test_start_page_without_events_has_no_strip(conn, sites):
    assert 'class="ticker"' not in client_for(conn, sites).get("/").text


def test_a_rejected_form_keeps_the_tapped_events(conn, sites):
    knicks = add(conn, "Knicks Game", points=80, image_url=PICTURE, category="Sports")
    html = sign_up_ana(client_for(conn, sites), email="", event_ids=[str(knicks)]).text
    assert f'<input type="hidden" name="event_ids" value="{knicks}">' in html
    assert f'data-id="{knicks}" aria-pressed="true"' in html


def test_the_strip_can_be_moved_by_hand_with_arrows_and_never_stops_on_a_tap(conn, sites):
    add(conn, "Knicks Game", points=80, image_url=PICTURE, category="Sports")
    html = client_for(conn, sites).get("/").text
    strip = html.split('class="ticker"', 1)[1].split("</aside>", 1)[0]
    # A scrollable row a visitor can swipe or drag, with arrow buttons to move it.
    assert 'class="tk-scroll"' in strip
    assert 'class="tk-arrow tk-prev" aria-label="Earlier events"' in strip
    assert 'class="tk-arrow tk-next" aria-label="More events"' in strip
    # The page's script moves it, so a tapped card keeping focus can't freeze a CSS animation.
    assert "@keyframes tk" not in html and ":focus-within .tk-track" not in html


def test_the_strip_starts_in_its_middle_so_a_swipe_back_from_the_first_card_never_sticks(conn, sites):
    add(conn, "Knicks Game", points=80, image_url=PICTURE, category="Sports")
    html = client_for(conn, sites).get("/").text
    # The row can't scroll before its start, and a swipe there reports no scroll at all, so the script
    # starts on the second copy of the cards (it looks the same) and keeps the row between half a copy
    # and one and a half copies from the start.
    assert "scroller.scrollLeft = copyWidth();" in html
    assert "copyWidth() * 1.5" in html and "copyWidth() * 0.5" in html
