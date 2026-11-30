import json

from app.models import Signals
from app.pages import PageResult
from app.scoring import Entry, Reputable, brand_confirmed, load_reputable, reliable_domains, score
from tests.conftest import make_event

FOUR_DOMAINS = {"a.test", "b.test", "c.test", "d.test"}
BRAND = Entry("Acme", ["Acme Live"], "acme.example")


def sig(**overrides):
    return Signals(**overrides)


def test_reputable_event_scores_40():
    assert score(sig(reputable_match=True, brand_confirmed=True)).total == 40


def test_no_credibility_is_excluded():
    assert not score(sig()).eligible


def test_unconfirmed_brand_is_excluded():
    assert not score(sig(reputable_match=True, brand_confirmed=False)).eligible


def test_coverage_only_is_eligible():
    result = score(sig(coverage_domains={"timeout.com"}))
    assert (result.total, result.eligible) == (10, True)


def test_coverage_caps_at_30():
    assert score(sig(coverage_domains=FOUR_DOMAINS)).total == 30


def test_interest_caps_at_20():
    assert score(sig(coverage_domains={"a.test"}, pasted_post_count=9)).total == 30


def test_interest_alone_is_excluded():
    assert not score(sig(pasted_post_count=4)).eligible


def test_sentiment_points():
    base = dict(coverage_domains={"a.test"})
    assert score(sig(sentiment="positive", **base)).total == 20
    assert score(sig(sentiment="mixed", **base)).total == 15


def test_negative_is_excluded():
    assert not score(sig(reputable_match=True, brand_confirmed=True, sentiment="negative")).eligible


def test_unknown_still_eligible_with_no_points():
    result = score(sig(coverage_domains={"timeout.com"}, sentiment="unknown"))
    assert (result.total, result.eligible) == (10, True)


def test_luma_only_unknown_host_excluded(sites):
    domains = reliable_domains(["https://listing.example/e/1"], sites)
    assert domains == set()
    assert not score(sig(coverage_domains=domains)).eligible


def test_reliable_domains_merge_subdomains(sites):
    urls = ["https://www.reliable.example/a", "https://reliable.example/b"]
    assert reliable_domains(urls, sites) == {"reliable.example"}


def reputable():
    return Reputable([BRAND, Entry("BAM", [], "bam.example")])


def test_match_on_organizer_alias():
    assert reputable().match(make_event(organizer="acme live")).name == "Acme"


def test_match_on_venue():
    assert reputable().match(make_event(venue="BAM Howard Gilman Opera House")).name == "BAM"


def test_short_name_does_not_match_inside_a_word():
    assert reputable().match(make_event(venue="Bamboo Lounge")) is None


def test_no_match_returns_none():
    assert reputable().match(make_event()) is None


def test_load_reputable_reads_file(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(json.dumps([{"name": "Acme", "aliases": [], "official_domain": "acme.example"}]))
    assert load_reputable(str(path)).match(make_event(organizer="Acme")).official_domain == "acme.example"


def test_shipped_reputable_list_loads():
    assert load_reputable().match(make_event(venue="Carnegie Hall")).name == "Carnegie Hall"


def page(text):
    return PageResult(200, text, "", False)


def test_api_event_confirms_brand_directly():
    assert brand_confirmed(make_event(source_type="api", organizer="Acme"), BRAND, [])


def test_official_domain_confirms_brand():
    assert brand_confirmed(make_event(url="https://www.acme.example/e", organizer="Acme"), BRAND, [])


def test_name_dropped_on_listing_is_not_confirmed():
    event = make_event(url="https://listing.example/e", organizer="Acme")
    assert not brand_confirmed(event, BRAND, [])


def test_reliable_page_naming_brand_and_event_confirms():
    event = make_event(name="Winter Bash", url="https://listing.example/e", organizer="Acme")
    assert brand_confirmed(event, BRAND, [page("Acme hosts Winter Bash this week")])


def test_reliable_page_naming_only_the_brand_does_not_confirm():
    event = make_event(name="Winter Bash", url="https://listing.example/e", organizer="Acme")
    assert not brand_confirmed(event, BRAND, [page("Acme opens a new store")])


def test_one_word_event_name_cannot_confirm_a_brand():
    event = make_event(name="Show", url="https://listing.example/e", organizer="Acme")
    assert not brand_confirmed(event, BRAND, [page("Acme news. A show opened nearby.")])


def test_empty_page_cannot_confirm_a_brand():
    event = make_event(name="Winter Bash", url="https://listing.example/e", organizer="Acme")
    assert not brand_confirmed(event, BRAND, [page("")])


def test_brand_far_from_event_name_does_not_confirm():
    event = make_event(name="Winter Bash", url="https://listing.example/e", organizer="Acme")
    filler = "unrelated words " * 100
    assert not brand_confirmed(event, BRAND, [page(f"Acme opened a store. {filler} Winter Bash is on.")])


def test_alias_inside_an_event_name_is_not_a_match():
    gardens = Reputable([Entry("Madison Square Garden", ["The Garden"], "msg.example")])
    assert gardens.match(make_event(name="The Garden Party", venue="Brooklyn Botanic")) is None


def test_full_brand_name_in_event_name_is_a_match():
    assert reputable().match(make_event(name="Acme Winter Bash")).name == "Acme"


def test_brand_inside_the_event_name_cannot_confirm_itself():
    event = make_event(name="Acme Winter Bash", url="https://listing.example/e")
    assert not brand_confirmed(event, BRAND, [page("Acme Winter Bash is on Friday")])


def test_shipped_list_has_no_generic_aliases():
    names = [name for entry in load_reputable().entries for name in entry.aliases]
    assert not {"The Garden", "The Beacon", "Nets"} & set(names)


def test_official_city_feed_is_eligible_but_not_popular():
    result = score(sig(feeds={"nyc_parks"}))
    assert result.eligible and result.total == 20
    assert result.total < 40


def test_campus_club_feed_is_eligible_but_below_city_feed():
    result = score(sig(feeds={"nyu_engage"}))
    assert result.eligible and result.total == 10


def test_ticketing_feed_alone_earns_no_listing_points():
    assert not score(sig(feeds={"ticketmaster"})).eligible


def test_official_feed_adds_to_other_signals():
    assert score(sig(feeds={"nyc_parks"}, reputable_match=True, brand_confirmed=True)).total == 60


def test_each_extra_feed_adds_10_with_no_limit():
    # Best official listing (20) plus 10 for each feed after the first.
    assert score(sig(feeds={"nyc_parks", "nyu_engage"})).total == 30
    assert score(sig(feeds={"nyc_parks", "nyu_engage", "ticketmaster", "a", "b"})).total == 60


def test_two_feeds_are_enough_credibility_on_their_own():
    result = score(sig(feeds={"ticketmaster", "some_new_feed"}))
    assert (result.total, result.eligible) == (10, True)


def test_famous_name_must_be_in_the_event_name():
    library = Reputable([Entry("New York Public Library", ["NYPL"], "nypl.org")])
    assert library.named_in(make_event(name="Author Talk at the New York Public Library"))
    assert not library.named_in(make_event(name="Chair Yoga", venue="NYPL - Eastchester Library"))
    assert not library.named_in(make_event(name="NYPL Chair Yoga"))


# Real events from the Build 4 frozen set (tests/eval/events.json). The first two scored 60
# from 40 brand points they shouldn't get; the rest are genuine and keep them.
def shipped_brand(event):
    entry = load_reputable().match(event)
    return entry is not None and brand_confirmed(event, entry, [])


def test_campus_club_outing_to_a_famous_museum_gets_no_brand_points():
    event = make_event(
        name="Afternoon at the MET",
        venue="The Metropolitan Museum of Art",
        organizer="Hellenic Heritage Association - All-University",
        url="https://engage.nyu.edu/event/12998270",
        source="nyu_engage",
        source_type="api",
    )
    assert not shipped_brand(event)


def test_city_feed_talk_about_a_famous_venue_gets_no_brand_points():
    event = make_event(
        name="Saving Radio City Music Hall: An Author Talk with Rosemary Novellino-Mearns",
        venue="Fort Totten Park",
        organizer="NYC Parks",
        url="https://www.nycgovparks.org/events/2026/12/05/saving-radio-city",
        source="nyc_parks",
        source_type="api",
    )
    assert not shipped_brand(event)


def test_feed_events_at_famous_venues_still_get_brand_points():
    knicks = make_event(
        name="New York Knicks vs. Atlanta Hawks",
        venue="Madison Square Garden",
        organizer="NBA REGULAR SEASON",
        url="https://www.ticketmaster.com/event/1",
        source="ticketmaster",
        source_type="api",
    )
    spectacular = make_event(
        name="Radio City Christmas Spectacular",
        venue="Radio City Music Hall",
        url="https://www.nyc.gov/events/1",
        source="nyc_calendar",
        source_type="api",
    )
    met = make_event(
        name="Gallery Talk",
        venue="The Metropolitan Museum of Art",
        url="https://www.metmuseum.org/events/1",
    )
    benefit = make_event(
        name="Lincoln Center 2026 Family Benefit",
        venue="David Geffen Hall",
        url="https://www.lincolncenter.org/event/1",
    )
    assert all(shipped_brand(e) for e in (knicks, spectacular, met, benefit))
