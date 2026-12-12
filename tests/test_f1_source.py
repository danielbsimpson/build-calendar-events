"""Tests for the F1 source parser (offline, fixture-based)."""

import json
from datetime import datetime, timezone
from pathlib import Path

from calendar_events.sources import f1 as f1_module
from calendar_events.sources.f1 import F1Source

FIXTURE = Path(__file__).parent / "fixtures" / "f1_current.json"
FAR_AHEAD = 400_000  # days; keeps far-future fixture races


def _load() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parse_returns_future_races_only():
    events = F1Source()._parse(_load(), FAR_AHEAD)
    # Two future races kept; the year-2000 race is dropped as past.
    assert len(events) == 2
    titles = {e.title for e in events}
    assert titles == {"🏎️ F1: Future Grand Prix A", "🏎️ F1: Future Grand Prix B"}

    race_a = next(e for e in events if e.title == "🏎️ F1: Future Grand Prix A")
    assert race_a.start == datetime(2099, 6, 1, 13, 0, tzinfo=timezone.utc)
    assert race_a.start.tzinfo == timezone.utc
    assert race_a.location == "Future Circuit A, Testville, Testland"
    assert race_a.external_id == "f1-2099-1"
    assert race_a.uid.startswith("f1-")


def test_missing_time_defaults_to_1400z():
    events = F1Source()._parse(_load(), FAR_AHEAD)
    race_b = next(e for e in events if e.title == "🏎️ F1: Future Grand Prix B")
    assert race_b.start == datetime(2099, 6, 15, 14, 0, tzinfo=timezone.utc)


def test_include_sessions_adds_session_events():
    events = F1Source({"include_sessions": True})._parse(_load(), FAR_AHEAD)
    sessions = [e for e in events if e.external_id and e.external_id.count("-") > 2]
    # Race A defines FP1, FP2, FP3, Qualifying (4); Race B defines none.
    assert len(sessions) == 4
    labels = {e.title.split(":")[0] for e in sessions}
    assert labels == {"🏎️ F1 FP1", "🏎️ F1 FP2", "🏎️ F1 FP3", "🏎️ F1 Qualifying"}


def test_window_filter_drops_far_future():
    events = F1Source()._parse(_load(), 1)
    assert events == []


def test_parse_utc_defaults_and_timezone():
    dt = F1Source._parse_utc("2099-06-01", None)
    assert dt == datetime(2099, 6, 1, 14, 0, tzinfo=timezone.utc)
    dt2 = F1Source._parse_utc("2099-06-01", "09:30:00Z")
    assert dt2 == datetime(2099, 6, 1, 9, 30, tzinfo=timezone.utc)


def test_parse_sets_in_off_season_when_all_races_in_past():
    payload = {
        "MRData": {
            "RaceTable": {
                "season": "2026",
                "Races": [
                    {
                        "season": "2026",
                        "round": "23",
                        "raceName": "Abu Dhabi Grand Prix",
                        "date": "2000-12-06",
                        "time": "13:00:00Z",
                        "Circuit": {"circuitName": "Yas Marina", "Location": {}},
                    }
                ],
            }
        }
    }
    source = F1Source()
    events = source._parse(payload, FAR_AHEAD)
    assert events == []
    assert source.in_off_season is True


def test_parse_does_not_set_in_off_season_when_empty_or_future_beyond_window():
    source = F1Source()
    assert source._parse({}, FAR_AHEAD) == []
    assert source.in_off_season is False

    empty_races = {"MRData": {"RaceTable": {"season": "2026", "Races": []}}}
    assert source._parse(empty_races, FAR_AHEAD) == []
    assert source.in_off_season is False

    # Future races exist beyond the 1-day look-ahead window -> not off-season.
    assert source._parse(_load(), 1) == []
    assert source.in_off_season is False


def test_fetch_merges_next_season_and_deduplicates(monkeypatch):
    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 11, 12, 0, tzinfo=tz or timezone.utc)

    monkeypatch.setattr(f1_module, "datetime", _FakeDatetime)

    race_2026 = {
        "season": "2026",
        "round": "23",
        "raceName": "Abu Dhabi Grand Prix",
        "date": "2026-12-06",
        "time": "13:00:00Z",
        "Circuit": {"circuitName": "Yas Marina", "Location": {}},
    }
    race_2027 = {
        "season": "2027",
        "round": "1",
        "raceName": "Australian Grand Prix",
        "date": "2027-03-07",
        "time": "04:00:00Z",
        "Circuit": {"circuitName": "Albert Park", "Location": {}},
    }
    seasons = {
        "current": {"MRData": {"RaceTable": {"season": "2026", "Races": [race_2026]}}},
        2027: {
            "MRData": {
                "RaceTable": {
                    "season": "2027",
                    "Races": [race_2027, dict(race_2027)],  # duplicate round
                }
            }
        },
    }

    probed: list[str | int] = []
    source = F1Source()
    monkeypatch.setattr(
        source, "_fetch_season", lambda s: (probed.append(s), seasons[s])[1]
    )

    events = source.fetch(120)
    assert probed == ["current", 2027]
    assert [e.external_id for e in events] == ["f1-2027-1"]
    assert source.in_off_season is False


def test_fetch_january_rollover_probes_prior_season_for_off_season(monkeypatch):
    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 2, 12, 0, tzinfo=tz or timezone.utc)

    monkeypatch.setattr(f1_module, "datetime", _FakeDatetime)

    race_2026 = {
        "season": "2026",
        "round": "23",
        "raceName": "Abu Dhabi Grand Prix",
        "date": "2026-12-06",
        "time": "13:00:00Z",
        "Circuit": {"circuitName": "Yas Marina", "Location": {}},
    }
    seasons = {
        "current": {"MRData": {"RaceTable": {"season": "2027", "Races": []}}},
        2026: {"MRData": {"RaceTable": {"season": "2026", "Races": [race_2026]}}},
    }

    probed: list[str | int] = []
    source = F1Source()
    monkeypatch.setattr(
        source, "_fetch_season", lambda s: (probed.append(s), seasons[s])[1]
    )

    events = source.fetch(120)
    assert probed == ["current", 2026]
    assert events == []
    assert source.in_off_season is True
