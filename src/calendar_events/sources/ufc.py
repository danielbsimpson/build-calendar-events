"""UFC source.

No stable free official API exists, so this source scrapes the public UFC events
schedule at https://www.ufc.com/events. Each event card exposes a
`data-main-card-timestamp` (UTC epoch seconds) attribute, which gives an exact,
timezone-safe start time. Network access is isolated in `_fetch_raw`; `_parse`
is pure so it can be unit-tested offline.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .. import http
from ..models import Event
from .base import Source, register

BASE_URL = "https://www.ufc.com"
EVENTS_URL = "https://www.ufc.com/events"
UPCOMING_SECTION_SELECTOR = "#events-list-upcoming"
NEXT_PAGE_SELECTOR = "a[rel='next']"
MAX_PAGES = 10

# Detail-page fight-card selectors (confirmed against live markup 2026-09).
FIGHT_SELECTOR = ".c-listing-fight"
CORNER_NAME_SELECTOR = ".c-listing-fight__corner-name"
WEIGHT_CLASS_SELECTOR = ".c-listing-fight__class-text"

logger = logging.getLogger(__name__)

# Numbered PPV events have URL slugs like ufc-332 / cryptocom-ufc-331.
_PPV_SLUG = re.compile(r"ufc-\d+")


@register("ufc")
class UFCSource(Source):
    def fetch(self, look_ahead_days: int) -> list[Event]:
        """Fetch upcoming UFC events within the look-ahead window."""
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=look_ahead_days)

        visited: set[str] = {EVENTS_URL}
        seen_uids: set[str] = set()
        collected: list[Event] = []

        page_events, next_url = self._extract_page(self._fetch_raw())
        while True:
            for event in page_events:
                if event.uid not in seen_uids:
                    seen_uids.add(event.uid)
                    collected.append(event)

            if (
                not next_url
                or next_url in visited
                or len(visited) >= MAX_PAGES
                or not page_events
                or not any(e.start >= now for e in page_events)
                or all(e.start > cutoff for e in page_events)
            ):
                break

            visited.add(next_url)
            page_events, next_url = self._extract_page(self._fetch_page(next_url))

        in_window = [e for e in collected if now <= e.start <= cutoff]
        # Enrich only in-window events so detail-page fetches stay bounded.
        return [self._enrich(e) for e in in_window]

    def _fetch_raw(self) -> str:
        return self._fetch_page(EVENTS_URL)

    def _fetch_page(self, url: str) -> str:
        if not http.robots_allows(url):
            raise PermissionError(f"robots.txt disallows fetching {url}")
        return http.get(url).text

    def _fetch_event_page(self, url: str) -> str:
        return http.get(url).text

    def _extract_page(self, html: str) -> tuple[list[Event], str | None]:
        """Parse one schedule page into (events, next_page_url)."""
        ppv_only = bool(self.options.get("ppv_only", False))
        soup = BeautifulSoup(html, "html.parser")
        container = soup.select_one(UPCOMING_SECTION_SELECTOR) or soup

        events: list[Event] = []
        for card in container.select(".c-card-event--result"):
            try:
                event = self._parse_card(card)
            except Exception as exc:  # skip a malformed card, keep going
                logger.warning("Skipping unparseable UFC card: %s", exc)
                continue
            if event is None:
                continue
            if ppv_only and not _PPV_SLUG.search(event.url or ""):
                continue
            events.append(event)

        next_link = container.select_one(NEXT_PAGE_SELECTOR)
        href = next_link.get("href") if next_link else None
        next_url = urljoin(EVENTS_URL, href) if href else None
        return events, next_url

    def _parse(self, html: str, look_ahead_days: int) -> list[Event]:
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=look_ahead_days)
        events, _ = self._extract_page(html)
        in_window = [e for e in events if now <= e.start <= cutoff]
        # Enrich only in-window events so detail-page fetches stay bounded.
        return [self._enrich(e) for e in in_window]

    def _enrich(self, event: Event) -> Event:
        """Add the full fight card to the description, falling back on failure."""
        enrichment = self.options.get("enrichment")
        if not getattr(enrichment, "fight_card", False) or not event.url:
            return event
        try:
            bouts = self._parse_fight_card(self._fetch_event_page(event.url))
        except Exception as exc:  # never abort the run over enrichment
            logger.warning("UFC fight-card enrichment failed for %s: %s", event.title, exc)
            return event
        if not bouts:
            return event
        name = event.title.removeprefix("🥊 UFC: ")
        description = self._build_description(name, event.location, bouts, None)
        if getattr(enrichment, "use_llm", False):
            from ..enrich import llm  # lazy import: only when enabled

            description = llm.polish(description, enrichment)
        return replace(event, description=description)

    def _parse_fight_card(self, html: str) -> list[str]:
        """Return ordered bout strings '<red> vs <blue> - <weight class>'."""
        soup = BeautifulSoup(html, "html.parser")
        bouts: list[str] = []
        for fight in soup.select(FIGHT_SELECTOR):
            names = [
                _normalize_ws(n.get_text(" ", strip=True))
                for n in fight.select(CORNER_NAME_SELECTOR)
            ]
            names = [n for n in names if n]
            if len(names) < 2:  # need both corners to form a matchup
                continue
            weight_el = fight.select_one(WEIGHT_CLASS_SELECTOR)
            weight = _clean_weight(weight_el.get_text(strip=True)) if weight_el else ""
            bout = f"{names[0]} vs {names[1]}"
            if weight:
                bout += f" - {weight}"
            bouts.append(bout)
        return bouts

    def _build_description(
        self,
        name: str,
        location: str | None,
        bouts: list[str],
        watch: str | None,
    ) -> str:
        """Compose a description: headline, bout list, and optional venue/watch."""
        lines = [name, ""]
        lines.extend(f"\u2022 {bout}" for bout in bouts)
        if location:
            lines.append("")
            lines.append(f"Venue: {location}")
        if watch:
            lines.append(f"Watch: {watch}")
        return "\n".join(lines)

    def _parse_card(self, card) -> Event | None:
        headline = card.select_one("h3.c-card-event--result__headline a")
        date_el = card.select_one(".c-card-event--result__date")
        if headline is None or date_el is None:
            return None

        name = headline.get_text(strip=True)
        url = urljoin(BASE_URL, headline.get("href", ""))
        timestamp = date_el.get("data-main-card-timestamp")
        if not timestamp:
            return None
        start = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)

        location = self._location(card)
        return Event(
            source="ufc",
            title=f"🥊 UFC: {name}",
            start=start,
            location=location,
            url=url,
            external_id=self._external_id(name, url, start),
        )

    @classmethod
    def _external_id(cls, name: str, url: str, start: datetime) -> str:
        """Stable identity for the event.

        Prefer the event page's URL slug (e.g. ``ufc-336``): it stays constant
        as the headliner goes from "TBD vs TBD" to an announced matchup, so the
        event updates in place for subscribers instead of being replaced. Fall
        back to the old name+date scheme only when no slug is available.
        """
        slug = cls._url_slug(url)
        if slug:
            return slug
        return cls._slugify(f"{name}-{start.date().isoformat()}")

    @staticmethod
    def _url_slug(url: str | None) -> str:
        """Return a UFC event's URL slug (the segment after ``/event/``), or ''.

        Real event URLs look like ``https://www.ufc.com/event/ufc-336``; the
        slug is the event's stable identity. Anything not under ``/event/`` has
        no usable identity and yields ''.
        """
        if not url:
            return ""
        parts = urlparse(url).path.strip("/").split("/")
        if len(parts) >= 2 and parts[0] == "event" and parts[1]:
            return parts[1]
        return ""

    @staticmethod
    def _location(card) -> str | None:
        loc_el = card.select_one(".c-card-event--result__location")
        if loc_el is None:
            return None
        venue_el = loc_el.select_one("h5")
        venue = venue_el.get_text(strip=True) if venue_el else None
        locality = loc_el.get_text(" ", strip=True)
        if venue:
            locality = locality.replace(venue, "", 1)
        locality = re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", locality)).strip(" ,")
        parts = [p for p in (venue, locality) if p]
        return ", ".join(parts) or None

    @staticmethod
    def _slugify(text: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
        return slug or "ufc-event"


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s{2,}", " ", text).strip()


def _clean_weight(text: str) -> str:
    """Turn 'Featherweight Bout' into 'Featherweight'."""
    return _normalize_ws(re.sub(r"\bbout\b\s*$", "", text, flags=re.I))

