import json
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from app.models import CandidateEvent, Score, Signals
from app.pages import PageResult
from app.sites import Sites

REPUTABLE_POINTS = 40
# Listed by the organization that runs the event. All stay below the Popular cutoff, so everyday
# park events land under Upcoming. City, federal and cultural institutions get 20; campus listings
# get 10, so campus events rank below city events.
OFFICIAL_FEED_POINTS = {
    "nyc_parks": 20,
    "nyu_engage": 10,
    "nps": 20,
    "nyc_calendar": 20,
    # Muse (POST /api/intake): events found by hand and sent with a key only the builder gave out.
    "intake": 20,
    # WordPress event feeds (app/sources/wp_events.py), one source per site.
    "wp:movingimage.org": 20,
    "wp:scandinaviahouse.org": 20,
    "wp:zincbar.com": 20,
    "wp:nytransitmuseum.org": 20,
    "wp:greenwichhouse.org": 20,
    "wp:bargemusic.org": 20,
    "wp:mocada.org": 20,
    "wp:uniondocs.org": 20,
    "wp:stannswarehouse.org": 20,
    "wp:bricktheater.com": 20,
    "wp:riversideparknyc.org": 20,
    "wp:casaitaliananyu.org": 10,
    "wp:hunter.cuny.edu": 10,
}
# Campus listings name the place a student group meets or visits, not who runs the event.
CAMPUS_FEEDS = {"nyu_engage", "wp:casaitaliananyu.org", "wp:hunter.cuny.edu"}
# Each feed after the first that lists the same event. No limit for now.
POINTS_PER_EXTRA_FEED = 10
POINTS_PER_COVERAGE_DOMAIN = 10
MAX_COVERAGE_POINTS = 30
POINTS_PER_PASTED_POST = 5
MAX_INTEREST_POINTS = 20
MIN_CONFIRMING_NAME_WORDS = 2
BRAND_NEAR_EVENT_CHARS = 300
SENTIMENT_POINTS = {"positive": 10, "mixed": 5, "unknown": 0, "negative": 0}


def score(signals: Signals) -> Score:
    reputation = REPUTABLE_POINTS if signals.reputable_match and signals.brand_confirmed else 0
    official = max((OFFICIAL_FEED_POINTS.get(feed, 0) for feed in signals.feeds), default=0)
    overlap = POINTS_PER_EXTRA_FEED * max(0, len(signals.feeds) - 1)
    coverage = min(MAX_COVERAGE_POINTS, POINTS_PER_COVERAGE_DOMAIN * len(signals.coverage_domains))
    interest = min(MAX_INTEREST_POINTS, POINTS_PER_PASTED_POST * signals.pasted_post_count)
    total = reputation + official + overlap + coverage + interest + SENTIMENT_POINTS[signals.sentiment]
    if signals.sentiment == "negative":
        return Score(total, False, "negative sentiment")
    if reputation == 0 and official == 0 and overlap == 0 and coverage == 0:
        return Score(total, False, "no credibility signal")
    return Score(total, True, None)


def reliable_domains(urls: list[str], sites: Sites) -> set[str]:
    return {domain_of(url) for url in urls if sites.is_reliable(url)}


def domain_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def normalize(text: str) -> str:
    text = re.sub(r"[’']", "", text.lower())
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", text).split()) + " "


@dataclass
class Entry:
    name: str
    aliases: list[str]
    official_domain: str

    def names(self) -> list[str]:
        return [self.name, *self.aliases]


class Reputable:
    def __init__(self, entries: list[Entry]):
        self.entries = entries

    def match(self, event: CandidateEvent) -> Entry | None:
        # Aliases like "The Garden" are too generic to trust inside an event's own name.
        name = normalize(event.name)
        for entry in self.entries:
            if normalize(entry.name) in name or runs_or_hosts(entry, event):
                return entry
        return None

    def named_in(self, event: CandidateEvent) -> Entry | None:
        # Fame counts only from the event's own name. A venue like one of the library's
        # many branches doesn't make a routine class famous.
        name = normalize(event.name)
        return next((entry for entry in self.entries if normalize(entry.name) in name), None)


def runs_or_hosts(entry: Entry, event: CandidateEvent) -> bool:
    fields = normalize(f"{event.organizer or ''} | {event.venue}")
    return any(normalize(n) in fields for n in entry.names())


def load_reputable(path: str = "data/reputable.json") -> Reputable:
    with open(path) as f:
        return Reputable([Entry(e["name"], e["aliases"], e["official_domain"]) for e in json.load(f)])


def brand_confirmed(event: CandidateEvent, entry: Entry, coverage_pages: list[PageResult]) -> bool:
    # A feed's venue or organizer field is trusted. A brand only in the title (a talk about
    # Radio City) or a campus listing's venue (a club trip to the Met) must be confirmed below.
    if event.source_type == "api" and event.source not in CAMPUS_FEEDS and runs_or_hosts(entry, event):
        return True
    domain = domain_of(event.url)
    if domain == entry.official_domain or domain.endswith(f".{entry.official_domain}"):
        return True
    event_name = normalize(event.name)
    if len(event_name.split()) < MIN_CONFIRMING_NAME_WORDS:
        return False
    for page in coverage_pages:
        text = normalize(page.text)
        position = text.find(event_name)
        if position == -1:
            continue
        # Leave out the event's own name, so a brand in its title can't confirm itself.
        before = text[max(0, position - BRAND_NEAR_EVENT_CHARS) : position]
        after = text[position + len(event_name) : position + len(event_name) + BRAND_NEAR_EVENT_CHARS]
        nearby = f"{before} | {after}"
        if any(normalize(name) in nearby for name in entry.names()):
            return True
    return False
