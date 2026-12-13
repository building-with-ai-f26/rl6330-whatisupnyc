"""What search engines see: which pages they may index, the sitemap, and event data Google can read."""
import json
import re
from datetime import datetime

from app import db
from app.models import Score
from app.newsletter import NY
from tests.conftest import make_event
from tests.test_main import client_for

NOINDEX = '<meta name="robots" content="noindex">'


def an_event(conn, **changes):
    fields = dict(name="Jazz & Blues", url="https://reliable.example/e/jazz", image_url="https://cdn.example/jazz.jpg")
    return db.save_event(conn, make_event(**{**fields, **changes}), Score(40, True))


def event_data(html: str) -> dict:
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert found, "no structured data on the page"
    return json.loads(found.group(1))


def test_start_page_describes_itself_to_search_engines(conn, sites):
    html = client_for(conn, sites).get("/").text
    assert "<title>whatisupnyc: NYC events picked for you</title>" in html
    assert '<meta name="description" content="' in html
    assert '<link rel="canonical" href="https://testserver/">' in html
    assert '<meta property="og:title"' in html and '<meta property="og:description"' in html
    assert NOINDEX not in html


def test_event_page_has_a_canonical_address_and_event_data(conn, sites):
    event_id = an_event(conn, end=datetime(2026, 11, 7, 23, tzinfo=NY))
    html = client_for(conn, sites).get(f"/e/{event_id}").text
    assert f'<link rel="canonical" href="https://testserver/e/{event_id}">' in html
    assert NOINDEX not in html
    data = event_data(html)
    assert data["@type"] == "Event"
    assert data["name"] == "Jazz & Blues"
    assert data["startDate"] == "2026-11-07T20:00:00-05:00"
    assert data["endDate"] == "2026-11-07T23:00:00-05:00"
    assert data["location"]["name"] == "Beacon Theatre"
    assert data["location"]["address"]["addressLocality"] == "New York"
    assert data["image"] == ["https://cdn.example/jazz.jpg"]
    assert data["url"] == f"https://testserver/e/{event_id}"


def test_event_data_cannot_break_out_of_its_script(conn, sites):
    event_id = an_event(conn, name="</script><script>alert(1)</script>")
    html = client_for(conn, sites).get(f"/e/{event_id}").text
    assert "<script>alert(1)" not in html
    assert event_data(html)["name"] == "</script><script>alert(1)</script>"


def test_private_pages_ask_not_to_be_indexed(conn, sites):
    client = client_for(conn, sites)
    for path in ("/signin", "/forgot", "/e/999999"):
        assert NOINDEX in client.get(path).text, path


def test_robots_txt_keeps_crawlers_to_public_pages(conn, sites):
    response = client_for(conn, sites).get("/robots.txt")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert "Sitemap: https://testserver/sitemap.xml" in text
    for path in ("/newsletter", "/preferences", "/lists", "/api/"):
        assert f"Disallow: {path}" in text
    assert "Disallow: /e/" not in text


def test_sitemap_lists_the_start_page_and_upcoming_events(conn, sites):
    shown = an_event(conn, url="https://reliable.example/e/a")
    past = an_event(conn, url="https://reliable.example/e/b", start=datetime(2026, 10, 1, 20, tzinfo=NY))
    weak = db.save_event(conn, make_event(url="https://reliable.example/e/c"), Score(0, False, "no credibility"))
    response = client_for(conn, sites).get("/sitemap.xml")
    assert response.status_code == 200 and "xml" in response.headers["content-type"]
    xml = response.text
    assert "<loc>https://testserver/</loc>" in xml
    assert f"<loc>https://testserver/e/{shown}</loc>" in xml
    assert f"/e/{past}<" not in xml and f"/e/{weak}<" not in xml
