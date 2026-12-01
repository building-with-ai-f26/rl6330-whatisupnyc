from app import db
from tests.test_main import NOW, client_for
from tests.test_saved_lists import add_events
from datetime import timedelta


def jazz_id(conn):
    add_events(conn, "Jazz Night", "Comedy Cellar")
    return {e.event.name: e.id for e in db.eligible_events(conn, NOW - timedelta(days=30))}["Jazz Night"]


def test_a_shared_link_with_words_glued_on_still_opens(conn, sites):
    # Some share targets put the message right after the link, and the words become part of it.
    jazz = jazz_id(conn)
    response = client_for(conn, sites).get(f"/e/{jazz}%20Jazz%20Night%20(found%20on%20whatisupnyc)")
    assert response.status_code == 200 and "Jazz Night" in response.text


def test_a_bad_shared_link_gets_a_page_not_code(conn, sites):
    client = client_for(conn, sites)
    for path in ("/e/abc", "/e/99999999999999999999999", "/e/%20"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert "Event not found" in response.text and '"detail"' not in response.text, path
