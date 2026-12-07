import re
from datetime import timedelta

from app import db
from app.ai import AIUnavailable
from app.main import AI_BUSY
from tests.test_main import NOW, ana_id, client_for, open_list, signed_in_ana
from tests.test_saved_lists import Clock, add_events
from tests.fakes import ChoosingAI


def ready(conn, sites, clock=None, how_many=2):
    """Ana, signed in, with today's list (Jazz Night and Comedy Cellar) made."""
    add_events(conn, "Jazz Night", "Comedy Cellar", "Museum Late", "Park Walk")
    with conn.connection() as c:
        c.execute("update events set image_url = 'https://cdn.example/jazz.jpg' where name = 'Jazz Night'")
    ai = ChoosingAI(how_many)
    client = client_for(conn, sites, ai, clock=clock)
    signed_in_ana(client)
    open_list(client)
    ids = {e.event.name: e.id for e in db.eligible_events(conn, NOW - timedelta(days=30))}
    return client, ai, ids


def test_dashboard_shows_cards_with_pictures_and_reasons(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    assert f'id="event-{ids["Jazz Night"]}"' in html
    assert 'src="https://cdn.example/jazz.jpg"' in html
    assert "Fits: Comedy Cellar" in html
    assert '<img src=""' not in html and 'src="None"' not in html  # no picture: a plain block instead


def test_replays_blank_out_the_readers_name_on_the_list_page(conn, sites):
    add_events(conn, "Jazz Night", "Comedy Cellar")
    client = client_for(conn, sites, ChoosingAI(2), posthog_key="phc_test")
    signed_in_ana(client)
    open_list(client)
    html = client.get("/newsletter").text
    assert 'maskTextSelector: ".ph-mask"' in html
    greeting = html[html.index('<p class="for'):]
    greeting = greeting[:greeting.index("</p>")]
    assert "Ana" in greeting and "ph-mask" in greeting
    # PostHog sends the page title with every pageview and shows it in replays: no name there.
    title = html[html.index("<title>"):html.index("</title>")]
    assert "Ana" not in title
    # List names are the reader's own words: blanked out in replays too.
    assert '<nav class="lists ph-mask"' in html or "<nav" not in html
    assert 'class="rename-form ph-mask"' in html or "rename-form" not in html


def test_dashboard_never_shows_scores(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text.lower()
    assert "score" not in html


def lists_of(conn, client):
    return [i for i, _ in db.reader_lists(conn, ana_id(client))]


def liked(conn, client, list_id=None):
    return db.marked_ids(conn, ana_id(client), list_id, "liked")


def test_like_and_unlike(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    response = client.post(f"/events/{jazz}/like")
    assert (response.status_code, response.headers["location"]) == (303, f"/newsletter#event-{jazz}")
    assert liked(conn, client) == [jazz]
    client.post(f"/events/{jazz}/unlike")
    assert liked(conn, client) == []


def test_old_save_buttons_still_like(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/save")
    assert liked(conn, client) == [jazz]
    client.post(f"/events/{jazz}/unsave")
    assert liked(conn, client) == []


def test_marks_land_on_the_list_being_viewed(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    client.post("/lists/new", data={"title": "Sport", "interests": "games", "days": ["Saturday"], "send_hour": "9"})
    first, sport = lists_of(conn, client)
    response = client.post(f"/events/{jazz}/like?list={sport}")
    assert response.headers["location"] == f"/newsletter?list={sport}#event-{jazz}"
    client.post(f"/events/{jazz}/going?list={sport}")
    assert liked(conn, client, sport) == [jazz] and liked(conn, client, first) == []
    assert db.marked_ids(conn, ana_id(client), sport, "going") == [jazz]


def test_marks_on_a_deleted_list_are_refused(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/like?list=999999").status_code == 404
    assert liked(conn, client) == []


def test_going_then_rate_then_change_the_rating(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/going").status_code == 303
    assert client.post(f"/events/{jazz}/rate", data={"rating": "4"}).status_code == 400  # hasn't happened yet
    clock.now = NOW + timedelta(days=4)  # the events were 3 days out
    assert client.post(f"/events/{jazz}/going").status_code == 400  # too late to say Going
    for bad in ("0", "6", "five", ""):
        assert client.post(f"/events/{jazz}/rate", data={"rating": bad}).status_code == 400
    assert client.post(f"/events/{jazz}/rate", data={"rating": "5"}).status_code == 303
    assert client.post(f"/events/{jazz}/rate", data={"rating": "3"}).status_code == 303
    assert db.ratings(conn, ana_id(client)) == {jazz: 3}


def test_rating_needs_going(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    clock.now = NOW + timedelta(days=4)
    assert client.post(f"/events/{ids['Jazz Night']}/rate", data={"rating": "4"}).status_code == 400
    assert db.ratings(conn, ana_id(client)) == {}


def test_didnt_go(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/going")
    assert client.post(f"/events/{jazz}/didntgo").status_code == 400  # hasn't happened yet
    clock.now = NOW + timedelta(days=4)
    assert client.post(f"/events/{jazz}/didntgo").status_code == 303
    assert db.marked_ids(conn, ana_id(client), None, "going") == []
    assert db.marked_ids(conn, ana_id(client), None, "skipped") == [jazz]
    assert client.post(f"/events/{jazz}/rate", data={"rating": "4"}).status_code == 400


def test_not_going_any_more(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/going")
    client.post(f"/events/{jazz}/notgoing")
    assert db.marked_ids(conn, ana_id(client), None, "going") == []


def test_the_page_has_no_more_like_this(conn, sites):
    # Like does the same job: liked events guide the list's next picks.
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    assert "More like" not in html and 'form="more"' not in html and 'id="more-bar"' not in html
    assert client.post("/newsletter/more", data={"event_ids": [ids["Jazz Night"]]}).status_code in (404, 405)


def test_links_to_the_list_show_that_it_is_opening(conn, sites):
    # The list is far from the server's database, so opening it takes a moment; the page says so at once.
    client, ai, ids = ready(conn, sites)
    client.post("/lists/new", data={"title": "Sport", "interests": "games", "days": ["Saturday"], "send_hour": "9"})
    pages = {"/newsletter": 2, "/": 1, "/preferences": 2, "/lists/new": 2}
    for path, links in pages.items():
        html = client.get(path).text
        assert html.count("data-opening") >= links, path
        assert 'id="opening"' in html, path


def test_share_buttons_point_at_the_public_event_page(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    assert f'data-share-url="https://testserver/e/{ids["Jazz Night"]}"' in html
    assert f'href="/e/{ids["Jazz Night"]}"' in html  # works without JavaScript too


def test_busy_ai_still_shows_the_last_list_as_cards(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    clock.now += timedelta(days=1)
    ai.error = AIUnavailable("busy")
    html = open_list(client).text
    assert AI_BUSY in html and f'id="event-{ids["Jazz Night"]}"' in html


def test_nothing_new_today_says_what_to_do(conn, sites):
    client = client_for(conn, sites, ChoosingAI())
    signed_in_ana(client)
    html = open_list(client).text
    assert "Nothing new to suggest today" in html and 'href="/preferences"' in html


def test_dashboard_links_to_the_email_version(conn, sites):
    client, ai, ids = ready(conn, sites)
    assert 'href="/newsletter/email"' in client.get("/newsletter").text


def test_event_actions_need_a_reader_and_this_site(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/save", headers={"Origin": "https://evil.example"}).status_code == 403
    client.cookies.clear()
    response = client.post(f"/events/{jazz}/save")
    assert (response.status_code, response.headers["location"]) == (303, "/signin")


def test_saved_events_the_site_stopped_recommending_are_hidden(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/save")
    with conn.connection() as c:
        c.execute("update events set eligible = false where id = %s", (jazz,))
    html = client.get("/newsletter").text
    saved_section = html[html.index('id="saved-grid"'):html.index("</section>", html.index('id="saved-grid"'))]
    assert f'id="saved-{jazz}"' not in saved_section


def test_a_picture_that_fails_to_load_leaves_the_plain_block(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    img = html[html.index('src="https://cdn.example/jazz.jpg"') - 10:html.index('src="https://cdn.example/jazz.jpg"') + 200]
    assert 'onerror="this.remove()"' in img


def test_a_running_event_is_not_rated_until_it_ends(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    with conn.connection() as c:
        c.execute("update events set ends_at = start + interval '10 days' where id = %s", (jazz,))
    client.post(f"/events/{jazz}/going")
    clock.now = NOW + timedelta(days=4)  # started, still running
    html = client.get("/newsletter").text
    assert f'id="rate-{jazz}"' not in html
    assert client.post(f"/events/{jazz}/rate", data={"rating": "5"}).status_code == 400


FETCH = {"X-Requested-With": "fetch"}


def test_buttons_on_the_page_answer_without_a_reload(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/like", headers=FETCH).json()["on"] is True
    assert liked(conn, client) == [jazz]
    assert client.post(f"/events/{jazz}/unlike", headers=FETCH).json()["on"] is False
    assert client.post(f"/events/{jazz}/going", headers=FETCH).json() == {"on": True}
    clock.now = NOW + timedelta(days=4)
    assert client.post(f"/events/{jazz}/rate", data={"rating": "4"}, headers=FETCH).json() == {"rating": 4}
    assert db.ratings(conn, ana_id(client)) == {jazz: 4}


def test_a_refused_button_still_says_why(conn, sites):
    client, ai, ids = ready(conn, sites)
    assert client.post(f"/events/{ids['Park Walk']}/save", headers=FETCH).status_code == 404


def test_the_page_updates_buttons_in_place_and_says_when_the_list_is_opening(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    assert f'action="/events/{ids["Jazz Night"]}/like" data-inplace' in html
    assert "Opening your list" in html


def test_saving_an_event_deleted_since_says_not_found(conn, sites):
    client, ai, ids = ready(conn, sites)
    gone = ids["Comedy Cellar"]
    with conn.connection() as c:
        c.execute("delete from events where id = %s", (gone,))
    assert client.post(f"/events/{gone}/save", headers=FETCH).status_code == 404


def rate_section(html):
    return html[html.index('id="rate"'):]


def test_rate_section_shows_only_going_events_that_happened(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz, comedy = ids["Jazz Night"], ids["Comedy Cellar"]
    client.post(f"/events/{jazz}/going")
    clock.now = NOW + timedelta(days=4)  # both happened; only Jazz was Going
    html = open_list(client).text
    assert f'id="rate-{jazz}"' in rate_section(html) and f'id="rate-{comedy}"' not in rate_section(html)
    client.post(f"/events/{jazz}/rate", data={"rating": "5"})
    html = client.get("/newsletter").text  # a rated event stays, with its rating, so it can be changed
    assert f'id="rate-{jazz}"' in rate_section(html)
    assert 'aria-label="Rate 5 out of 5" aria-pressed="true"' in html
    client.post(f"/events/{jazz}/didntgo")
    assert f'id="rate-{jazz}"' not in rate_section(client.get("/newsletter").text)


def test_a_new_list_starts_with_nothing_liked_or_to_rate(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/like")
    client.post(f"/events/{jazz}/going")
    client.post("/lists/new", data={"title": "Sport", "interests": "games", "days": ["Monday"], "send_hour": "9"})
    first, sport = lists_of(conn, client)
    clock.now = NOW + timedelta(days=4)
    html = open_list(client, f"/newsletter?list={sport}").text
    assert 'id="rate"' in html and f'id="saved-{jazz}"' not in html and f'id="rate-{jazz}"' not in html
    assert f'id="rate-{jazz}"' in rate_section(open_list(client).text)


def test_buttons_post_to_the_list_being_viewed(conn, sites):
    client, ai, ids = ready(conn, sites)
    client.post("/lists/new", data={"title": "Sport", "interests": "games", "days": ["Monday"], "send_hour": "9"})
    first, sport = lists_of(conn, client)
    html = open_list(client, f"/newsletter?list={sport}").text
    some = re.search(r'action="/events/(\d+)/like\?list=(\d+)"', html)
    assert some and some.group(2) == str(sport)
    assert f'/going?list={sport}"' in html
    assert 'action="/events/' not in re.sub(r'action="/events/\d+/\w+\?list=\d+"', "", html)


def test_rate_rows_have_didnt_go(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/going")
    clock.now = NOW + timedelta(days=4)
    html = open_list(client).text
    row = html[html.index(f'id="rate-{jazz}"'):]
    row = row[:row.index("</li>")]
    assert f'action="/events/{jazz}/didntgo"' in row and "Didn't go</button>" in row


def test_liked_section_and_rename_link(conn, sites):
    client, ai, ids = ready(conn, sites)
    client.post(f"/events/{ids['Jazz Night']}/like")
    html = client.get("/newsletter").text
    assert '<h2 id="saved-title" tabindex="-1">Liked</h2>' in html
    assert 'href="#saved">Liked (1)</a>' in html
    assert '<a class="rename" href="/preferences#title">Rename</a>' in html
    assert "Save for later" not in html


def test_query_words_cannot_change_what_a_button_does(conn, sites):
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/like?mark=bogus&on=0").status_code == 303
    assert liked(conn, client) == [jazz]
    client.post(f"/events/{jazz}/unlike?on=1")
    assert liked(conn, client) == []


def test_didnt_go_takes_back_the_rating(conn, sites):
    clock = Clock()
    client, ai, ids = ready(conn, sites, clock)
    jazz = ids["Jazz Night"]
    client.post(f"/events/{jazz}/going")
    clock.now = NOW + timedelta(days=4)
    client.post(f"/events/{jazz}/rate", data={"rating": "5"})
    client.post(f"/events/{jazz}/didntgo")
    assert db.ratings(conn, ana_id(client)) == {}


def test_old_list_pages_still_hear_saved(conn, sites):
    # A list page opened before Like reads "saved" from the answer.
    client, ai, ids = ready(conn, sites)
    jazz = ids["Jazz Night"]
    assert client.post(f"/events/{jazz}/save", headers=FETCH).json()["saved"] is True
    assert client.post(f"/events/{jazz}/unsave", headers=FETCH).json()["saved"] is False


def test_rename_on_the_list_page_keeps_the_list(conn, sites):
    client, ai, ids = ready(conn, sites)
    response = client.post("/lists/rename", data={"title": "  Late jazz  "})
    assert (response.status_code, response.headers["location"]) == (303, "/newsletter")
    assert db.get_profile(conn, ana_id(client)).title == "Late jazz"
    answer = client.post("/lists/rename", data={"title": "Jazz"}, headers={"X-Requested-With": "fetch"})
    assert answer.json() == {"title": "Jazz"}
    html = open_list(client).text
    assert ai.calls == 1  # the same list, not a new one
    assert 'action="/lists/rename"' in html and 'name="title" value="Jazz"' in html


def test_rename_needs_a_name_and_a_list_that_still_exists(conn, sites):
    client, ai, ids = ready(conn, sites)
    assert client.post("/lists/rename", data={"title": "   "}).status_code == 400
    assert client.post("/lists/rename?list=999999", data={"title": "Other"}).status_code == 404
    assert db.get_profile(conn, ana_id(client)).title != "Other"


def test_share_sheet_keeps_the_link_apart_from_the_words(conn, sites):
    client, ai, ids = ready(conn, sites)
    html = client.get("/newsletter").text
    assert "navigator.share({ title: title, url: url })" in html
