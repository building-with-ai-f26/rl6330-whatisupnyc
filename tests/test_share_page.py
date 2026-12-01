import io
from datetime import timedelta

import httpx
import pytest
from PIL import Image

from app import db, share_card
from app.models import Score
from tests.conftest import make_event
from tests.test_main import NOW, client_for, sign_up_ana
from tests.test_saved_lists import add_events


def an_event(conn, **changes):
    fields = dict(name="Jazz <b>Night</b>", url="https://reliable.example/e/jazz", image_url="https://cdn.example/jazz.jpg")
    return db.save_event(conn, make_event(**{**fields, **changes}), Score(40, True))


def test_share_page_shows_the_event_to_anyone(conn, sites):
    event_id = an_event(conn)
    client = client_for(conn, sites)
    html = client.get(f"/e/{event_id}").text
    assert "Jazz &lt;b&gt;Night&lt;/b&gt;" in html and "<b>Night</b>" not in html
    assert "Beacon Theatre" in html
    assert 'href="https://reliable.example/e/jazz"' in html
    assert 'src="https://cdn.example/jazz.jpg"' in html
    assert 'href="/"' in html  # make your own list


def test_share_page_has_link_preview_tags(conn, sites):
    event_id = an_event(conn)
    html = client_for(conn, sites).get(f"/e/{event_id}").text
    assert '<meta property="og:title" content="Jazz &lt;b&gt;Night&lt;/b&gt;">' in html
    assert f'<meta property="og:image" content="https://testserver/e/{event_id}/preview.jpg">' in html
    assert 'property="og:description"' in html


def test_share_page_without_its_own_picture_uses_ours(conn, sites):
    event_id = an_event(conn, image_url=None)
    html = client_for(conn, sites).get(f"/e/{event_id}").text
    # Our stand-in pictures carry words of their own, which would clash with the name set on top.
    assert '<section class="hero no-photo">' in html and '<img src="/static/pictures/' not in html


def test_unknown_event_is_404(conn, sites):
    assert client_for(conn, sites).get("/e/999999").status_code == 404


def test_share_page_shows_nothing_about_readers_or_scores(conn, sites):
    event_id = an_event(conn)
    client = client_for(conn, sites)
    sign_up_ana(client, name="Ana Sharer")
    html = client.get(f"/e/{event_id}").text
    assert "Ana Sharer" not in html and "score" not in html.lower()


def test_events_the_site_doesnt_recommend_are_not_shown(conn, sites):
    # Event numbers count up, so anyone could walk them; only eligible events get a public page.
    event_id = db.save_event(conn, make_event(name="Weak", url="https://reliable.example/w"), Score(0, False, "no credibility"))
    assert client_for(conn, sites).get(f"/e/{event_id}").status_code == 404


def event_ids(conn, *names, pictures=True):
    add_events(conn, *names)
    if pictures:
        with conn.connection() as c:
            c.execute("update events set category = name,"
                      " image_url = 'https://cdn.example/' || replace(name, ' ', '-') || '.jpg'")
    return {e.event.name: e.id for e in db.eligible_events(conn, NOW - timedelta(days=30))}


def png(width=800, height=600, colour=(200, 40, 40)):
    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture(autouse=True)
def previews_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("PREVIEW_DIR", str(tmp_path))
    # Test hosts don't exist; treat them as public addresses unless a test says otherwise.
    monkeypatch.setattr(share_card, "resolve", lambda host: ["93.184.216.34"])


def test_a_shared_link_with_words_glued_on_still_opens(conn, sites):
    # Some share targets put the message right after the link, and the words become part of it.
    jazz = event_ids(conn, "Jazz Night", "Comedy Cellar")["Jazz Night"]
    response = client_for(conn, sites).get(f"/e/{jazz}%20Jazz%20Night%20(found%20on%20whatisupnyc)")
    assert response.status_code == 200 and "Jazz Night" in response.text


def test_a_bad_shared_link_gets_a_page_not_code(conn, sites):
    client = client_for(conn, sites)
    for path in ("/e/abc", "/e/99999999999999999999999", "/e/%20", "/e/abc/calendar.ics", "/e/999999/preview.jpg"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert '"detail"' not in response.text, path


def test_the_shared_page_has_calendar_map_share_and_a_way_in(conn, sites):
    jazz = event_ids(conn, "Jazz Night", "Comedy Cellar")["Jazz Night"]
    html = client_for(conn, sites).get(f"/e/{jazz}").text
    assert f'href="/e/{jazz}/calendar.ics"' in html
    assert 'href="https://www.google.com/maps/search/?api=1&amp;query=Beacon+Theatre%2C+New+York"' in html
    assert f'data-share-url="https://testserver/e/{jazz}"' in html
    assert 'href="/">Make my list</a>' in html


def test_the_shared_page_suggests_other_events_but_not_itself(conn, sites):
    ids = event_ids(conn, "Jazz Night", "Comedy Cellar", "Museum Late")
    html = client_for(conn, sites).get(f"/e/{ids['Jazz Night']}").text
    more = html[html.index('id="more"'):]
    assert f'href="/e/{ids["Comedy Cellar"]}"' in more and f'href="/e/{ids["Museum Late"]}"' in more
    assert f'href="/e/{ids["Jazz Night"]}"' not in more


def test_the_preview_card_is_the_made_for_sharing_picture(conn, sites):
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    html = client_for(conn, sites).get(f"/e/{jazz}").text
    assert f'<meta property="og:image" content="https://testserver/e/{jazz}/preview.jpg">' in html
    assert '<meta property="og:image:width" content="1200">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html


def test_calendar_file(conn, sites):
    add_events(conn, "Jazz, Late; Night")
    event = db.eligible_events(conn, NOW - timedelta(days=30))[0]
    response = client_for(conn, sites).get(f"/e/{event.id}/calendar.ics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/calendar")
    assert "attachment" in response.headers["content-disposition"]
    text = response.text
    start = event.event.start.astimezone(share_card.UTC).strftime("%Y%m%dT%H%M%SZ")
    for line in ("BEGIN:VCALENDAR", "BEGIN:VEVENT", "SUMMARY:Jazz\\, Late\; Night", f"DTSTART:{start}",
                 "LOCATION:Beacon Theatre\\, New York", f"UID:event-{event.id}@whatisupnyc.com", "END:VCALENDAR"):
        assert line + "\r\n" in text, line


def test_preview_picture_draws_on_the_events_photo(conn, sites):
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    asked = []

    def outside(request):
        asked.append(str(request.url))
        return httpx.Response(200, content=png(), headers={"content-type": "image/png"})

    client = client_for(conn, sites, outside=outside)
    first = client.get(f"/e/{jazz}/preview.jpg")
    assert first.status_code == 200 and first.headers["content-type"] == "image/jpeg"
    picture = Image.open(io.BytesIO(first.content)).convert("RGB")
    assert picture.size == (1200, 630)
    assert picture.getpixel((600, 100))[0] > 150  # the red photo fills the top
    assert client.get(f"/e/{jazz}/preview.jpg").content == first.content
    assert asked == ["https://cdn.example/Jazz-Night.jpg"]  # made once, then kept


def test_preview_is_plain_black_when_the_photo_fails(conn, sites):
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    client = client_for(conn, sites, outside=lambda r: httpx.Response(404))
    response = client.get(f"/e/{jazz}/preview.jpg")
    assert response.status_code == 200
    picture = Image.open(io.BytesIO(response.content)).convert("RGB")
    assert picture.size == (1200, 630) and max(picture.getpixel((1100, 300))) < 8


def test_preview_never_fetches_from_private_addresses(conn, sites, monkeypatch):
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    monkeypatch.setattr(share_card, "resolve", lambda host: ["10.0.0.5"])
    asked = []
    client = client_for(conn, sites, outside=lambda r: (asked.append(r), httpx.Response(200, content=png()))[1])
    assert client.get(f"/e/{jazz}/preview.jpg").status_code == 200
    assert asked == []


def test_calendar_file_lines_cannot_be_added_through_event_text(conn, sites):
    event_id = db.save_event(conn, make_event(name="Jazz\rX-INJECTED:1", venue="Hall\r\nX-ALSO:1",
                                              url="https://reliable.example/a\r\nX-URL:1"), Score(40, True))
    text = client_for(conn, sites).get(f"/e/{event_id}/calendar.ics").text
    assert "X-INJECTED" not in text.replace("\\", "").split("SUMMARY:")[0]
    lines = text.split("\r\n")
    assert not any(line.startswith("X-") for line in lines)
    assert "\r" not in text.replace("\r\n", "")
    assert f"URL:https://testserver/e/{event_id}" in lines


def test_preview_refuses_a_picture_too_big_to_open(conn, sites):
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    out = io.BytesIO()
    Image.new("1", (10000, 5000), 1).save(out, "PNG")  # 50 million white pixels in a small file
    client = client_for(conn, sites, outside=lambda r: httpx.Response(200, content=out.getvalue()))
    response = client.get(f"/e/{jazz}/preview.jpg")
    assert max(Image.open(io.BytesIO(response.content)).convert("RGB").getpixel((1100, 300))) < 8


def test_preview_is_small_enough_for_whatsapp(conn, sites):
    # WhatsApp skips preview pictures over about 300 KB; a busy photo is the hardest case.
    jazz = event_ids(conn, "Jazz Night")["Jazz Night"]
    busy = Image.merge("RGB", [Image.effect_noise((1600, 1000), 60) for _ in range(3)])
    out = io.BytesIO()
    busy.save(out, "JPEG", quality=95)
    client = client_for(conn, sites, outside=lambda r: httpx.Response(200, content=out.getvalue()))
    response = client.get(f"/e/{jazz}/preview.jpg")
    assert response.headers["content-type"] == "image/jpeg" and len(response.content) < 300_000
