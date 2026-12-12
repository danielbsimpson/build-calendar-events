"""Tests for the UFC source parser (offline, fixture-based)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from calendar_events.sources.ufc import EVENTS_URL, UFCSource

FIXTURE = Path(__file__).parent / "fixtures" / "ufc_events.html"
FAR_AHEAD = 400_000  # days; keeps far-future fixture events


def _load() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def _card(name: str, slug: str, timestamp: int = 4081312800) -> str:
    """A minimal UFC event card with a given headline name and URL slug."""
    return (
        '<div class="c-card-event--result">'
        '<h3 class="c-card-event--result__headline">'
        f'<a href="/event/{slug}">{name}</a></h3>'
        '<div class="c-card-event--result__date tz-change-data" '
        f'data-main-card-timestamp="{timestamp}"></div>'
        "</div>"
    )


def test_parse_extracts_events():
    events = UFCSource()._parse(_load(), FAR_AHEAD)
    # Two valid events; the malformed card is skipped.
    assert len(events) == 2

    ppv = next(e for e in events if "VOLKANOVSKI" in e.title)
    assert ppv.title == "🥊 UFC: VOLKANOVSKI VS EVLOEV"
    assert ppv.start.tzinfo == timezone.utc
    assert ppv.url == "https://www.ufc.com/event/ufc-333"
    assert ppv.location == "Etihad Arena, Abu Dhabi United Arab Emirates"
    assert ppv.external_id == "ufc-333"


def test_ppv_only_keeps_numbered_events():
    events = UFCSource({"ppv_only": True})._parse(_load(), FAR_AHEAD)
    assert len(events) == 1
    assert events[0].url.endswith("/ufc-333")


def test_malformed_card_is_skipped_not_raised(caplog):
    events = UFCSource()._parse(_load(), FAR_AHEAD)
    assert all("BROKEN" not in e.title for e in events)


def test_window_filter_drops_far_future():
    events = UFCSource()._parse(_load(), 1)
    assert events == []


def test_external_id_uses_url_slug():
    events = UFCSource()._parse(_card("Van vs Kape", "ufc-336"), FAR_AHEAD)
    assert len(events) == 1
    assert events[0].external_id == "ufc-336"


def test_uid_stable_when_headliner_announced():
    # Same event page (slug), headliner goes from TBD to an announced matchup.
    tbd = UFCSource()._parse(_card("TBD vs TBD", "ufc-336"), FAR_AHEAD)[0]
    announced = UFCSource()._parse(_card("Van vs Kape", "ufc-336"), FAR_AHEAD)[0]

    # Identity is stable, so a subscriber's event updates in place...
    assert announced.uid == tbd.uid
    # ...and the content hash changes, so SEQUENCE bumps (a real update).
    assert announced.content_hash != tbd.content_hash


def test_external_id_falls_back_to_name_and_date_without_slug():
    # A card whose link has no event slug falls back to the old scheme.
    card = _card("Some Fight", "").replace('href="/event/"', 'href="/events"')
    event = UFCSource()._parse(card, FAR_AHEAD)[0]
    assert event.external_id.startswith("some-fight-")


def test_fetch_follows_upcoming_pagination(monkeypatch):
    now = datetime.now(timezone.utc)
    ts1 = int((now + timedelta(days=10)).timestamp())
    ts2 = int((now + timedelta(days=20)).timestamp())
    past_ts = int((now - timedelta(days=10)).timestamp())

    page0_html = (
        '<div id="events-list-upcoming">'
        + _card("Main Event One", "ufc-401", ts1)
        + '<a class="button" href="?page=1" rel="next">Load More</a>'
        + "</div>"
        + '<div id="events-list-past">'
        + _card("Old Fight", "ufc-100", past_ts)
        + '<a class="button" href="?page=99" rel="next">Load More</a>'
        + "</div>"
    )
    page1_html = (
        '<div id="events-list-upcoming">'
        + _card("Main Event Two", "ufc-402", ts2)
        + "</div>"
    )

    fetched_urls: list[str] = []
    source = UFCSource()
    monkeypatch.setattr(source, "_fetch_raw", lambda: page0_html)

    def fake_fetch_page(url: str) -> str:
        fetched_urls.append(url)
        assert url == f"{EVENTS_URL}?page=1"
        return page1_html

    monkeypatch.setattr(source, "_fetch_page", fake_fetch_page)

    events = source.fetch(120)
    assert [e.external_id for e in events] == ["ufc-401", "ufc-402"]
    assert fetched_urls == [f"{EVENTS_URL}?page=1"]


def test_fetch_stops_at_cutoff_and_deduplicates(monkeypatch):
    now = datetime.now(timezone.utc)
    ts_in_1 = int((now + timedelta(days=5)).timestamp())
    ts_in_2 = int((now + timedelta(days=15)).timestamp())
    ts_far = int((now + timedelta(days=200)).timestamp())

    pages = {
        f"{EVENTS_URL}?page=1": (
            '<div id="events-list-upcoming">'
            + _card("Main Event One", "ufc-401", ts_in_1)  # duplicate across pages
            + _card("Main Event Two", "ufc-402", ts_in_2)
            + '<a class="button" href="?page=2" rel="next">Load More</a>'
            + "</div>"
        ),
        f"{EVENTS_URL}?page=2": (
            '<div id="events-list-upcoming">'
            + _card("Far Future Event", "ufc-403", ts_far)
            + '<a class="button" href="?page=3" rel="next">Load More</a>'
            + "</div>"
        ),
    }
    page0 = (
        '<div id="events-list-upcoming">'
        + _card("Main Event One", "ufc-401", ts_in_1)
        + '<a class="button" href="?page=1" rel="next">Load More</a>'
        + "</div>"
    )

    fetched_urls: list[str] = []
    source = UFCSource()
    monkeypatch.setattr(source, "_fetch_raw", lambda: page0)

    def fake_fetch_page(url: str) -> str:
        fetched_urls.append(url)
        return pages[url]

    monkeypatch.setattr(source, "_fetch_page", fake_fetch_page)

    events = source.fetch(120)
    assert [e.external_id for e in events] == ["ufc-401", "ufc-402"]
    assert fetched_urls == [f"{EVENTS_URL}?page=1", f"{EVENTS_URL}?page=2"]
