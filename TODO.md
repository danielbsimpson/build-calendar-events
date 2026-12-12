# TODO

Staged roadmap for **build-calendar-events**. Checkboxes track progress; the
scaffolding for everything in Milestone 0 already exists as stubs.

---

## Milestone 0 — Scaffolding (done)

- [x] Repository layout, README, and this TODO
- [x] `requirements.txt` + virtualenv workflow
- [x] Config loading (`config.yaml` + environment variables)
- [x] `Event` data model
- [x] JSON dedup store
- [x] `.ics` builder
- [x] SMTP email sender
- [x] Source base class + registry
- [x] CLI entry point (`main.py`) with `--dry-run`, `--source`, `--no-email`, `--force`

---

## Milestone 1 — MVP (manual run)

> Implementation plan: [plan/feature-mvp-sources-1.md](plan/feature-mvp-sources-1.md)

- [x] Implement the **F1** source using a public API (Ergast / Jolpica)
  - [x] Map race + session times (practice, qualifying, sprint, race) to events
  - [x] Correct timezone handling (store UTC, let the calendar localize)
- [x] Implement the **UFC** source
  - [x] Choose data source (API if available, else HTML scrape of the schedule)
  - [x] Parse event name, date/time, location, main card start
- [x] End-to-end manual run: scrape → dedup → build `.ics` → email to self
- [x] Verify generated `.ics` imports cleanly into Google Calendar / Apple Calendar / Outlook
  - Apple Calendar / iPhone testing (2026-09-12):
    - [x] Individual `PUBLISH` invites for this weekend's events — UFC (Silva vs Delgado) and F1 (Spanish GP) — imported correctly.
    - [ ] Batch send of all upcoming UFC + F1 events (`PUBLISH`): emails and `.ics` arrived and previewed correctly, but tapping "Done" did **not** add them (a PUBLISH preview needs "Add All to Calendar", not "Done"). **Failed test.**
    - [x] Switched to `METHOD:REQUEST` invitations (Accept/Decline): one future UFC test (Van vs Pantoja 2) accepted and added reliably — but lands in the default calendar and can't be moved to the colored "Sports" calendar (see BUG-001).
    - [x] Reverted to `PUBLISH` and made the `.ics` fully RFC 5545-compliant (see BUG-002): fixed `\r\r\n` line endings, added mandatory `DTSTAMP`, folded long lines to 75 octets, and hoisted `METHOD` ahead of `BEGIN:VEVENT`.
    - [x] Root cause of "nothing saves" isolated: the **Gmail iOS app** (and Files) won't pass a `text/calendar` attachment to Calendar; opening the same email in the **native iOS Mail app** exposes "Add to Calendar" and works.
- [x] Basic unit tests for `ics`, `store`, and each source's parser (with fixtures)
- [x] Sensible logging and clear console summary of what was sent

---

## Milestone 2 — Robustness & polish

> Implementation plan: [plan/feature-robustness-2.md](plan/feature-robustness-2.md)

- [x] Retry/backoff and timeouts on all network calls
- [x] Graceful handling when a single source fails (don't abort the whole run)
- [x] Respect `robots.txt` and add polite rate limiting / user-agent
- [x] Configurable look-ahead window (e.g. only events in the next N months)
- [x] Rich event details: location, broadcaster, card/session breakdown, reminders/alarms
      — reminders/alarms, UFC fight cards, F1 track/session/weather (+ optional local LLM): [plan/feature-event-enrichment-1.md](plan/feature-event-enrichment-1.md)
- [x] De-dup by stable content hash so rescheduled events send an update, not a duplicate
- [x] Optional: emit `METHOD:REQUEST` invites vs plain `PUBLISH` events
      — REQUEST adds reliably on iOS, but introduces a calendar-color tradeoff (see BUG-001)

---

## Milestone 3 — Automation

> Design: [docs/adr/0001-feed-first-sports-calendar.md](docs/adr/0001-feed-first-sports-calendar.md)

- [x] Publish a subscribable calendar feed (ICS URL) so events auto-update and
      the calendar can be colored on-device — combined F1 + UFC feed built by
      `python main.py feed` ([src/calendar_events/feed.py](src/calendar_events/feed.py)),
      hosted on GitHub Pages.
  - [ ] **BUG-001 / Stage 4 — iOS subscription refresh is the open risk.**
        Verified on-device 2026-10-22: subscribed to the hosted HTTPS feed,
        chose a color, and the colored F1 + UFC events added reliably with no
        Accept / "Add All" step (Stages 1-3) — the core add+color problem is
        solved. **Stage 4 not yet demonstrated:** after the 2026-10-25 "Van vs
        Kape" update went live, an iPhone subscription still showed the stale
        "TBD vs TBD" 9 days later (as of 2026-11-01) despite Fetch New Data set
        to 15 min. The feed itself was correct throughout (verified via the
        hosted URL). Root cause is iOS/iCloud subscribed-calendar refresh, which
        is client-controlled and, for iCloud-stored subscriptions, refreshed
        server-side on an opaque, often multi-day schedule not governed by the
        device Fetch setting.
        - Mitigation shipped 2026-11-01: feed now advertises
          `REFRESH-INTERVAL`/`X-PUBLISHED-TTL` (`feed_refresh_interval`, default
          `PT12H`) so clients are told how often to re-poll. This is a hint, not
          a guarantee, and may not un-stick an already-stale subscription.
        - Still to confirm: whether re-subscribing (and/or storing the
          subscription locally rather than in iCloud) yields acceptable refresh
          latency, and record the observed latency. If iOS refresh stays
          unacceptable, revisit the ADR (e.g. push/CalDAV delivery) rather than
          treat a plain subscribed .ics as a solved refresh path.
  - [x] **Stable UFC identity (release requirement from the ADR).** Fixed
        and published 2026-10-25: UFC `external_id` now derives from the event
        page URL slug (e.g. `ufc-336`) instead of the headliner name, so a
        "TBD vs TBD" card keeps its UID when the matchup is announced and
        updates in place (SEQUENCE bump) rather than being replaced. The
        publishing run re-ID'd the 8 already-published UFC events once
        (removed+added; F1's stable IDs unaffected); the hosted feed now carries
        the Jan 30 event as `ufc-c346c24883bcd9a5` ("Van vs Kape").
- [x] Support unattended scheduled runs (daily, updated from monthly) — GitHub Actions `schedule`
      (accepts the 60-day inactivity shutdown; re-enable from the Actions tab). Also handles UFC `#events-list-upcoming` pagination and verified F1 off-season / cross-year schedules.
- [x] Runner: cron example + GitHub Actions workflow
      ([.github/workflows/publish-feed.yml](.github/workflows/publish-feed.yml),
      [docs/cron-example.sh](docs/cron-example.sh)). The feed job needs no
      secrets; Pages deploy uses the workflow token with least privilege.
- [x] Persist dedup store between runs in CI — durable feed revision state
      (UIDs/`SEQUENCE`) on a dedicated `feed-state` branch
      ([src/calendar_events/feed_store.py](src/calendar_events/feed_store.py)).
- [x] Notification/summary even when there is nothing new — each run writes a
      per-source summary to the GitHub step summary (no CI SMTP).
- [x] Failure alerting when a source breaks — the feed build fails closed and
      the workflow fails, surfacing GitHub's run-failure notification.

Feed semantics (see the ADR): each successful run publishes the complete
in-window collection; if any source errors or returns no events (without
`--allow-empty`) the whole run is rejected and the last-good feed stays hosted;
a missing event is omitted but not treated as a cancellation. Email delivery
(`python main.py`) is retained as an explicit manual mode.

---

## Milestone 4 — More sports & sources

- [ ] Championship / big boxing fights
- [ ] UEFA Champions League fixtures
- [ ] NFL games (team filter)
- [ ] Per-source filters (e.g. only a favorite team/fighter)
- [ ] Source-specific config blocks in `config.yaml`

---

## Milestone 5 — Nice-to-haves

- [ ] Direct calendar integrations (Google Calendar API / CalDAV) as delivery options
- [ ] Web/HTML digest of upcoming events
- [ ] Dockerfile for reproducible runs
- [ ] Configurable event categories/colors
- [ ] Move dedup store to SQLite if the JSON file grows unwieldy

---

## Known issues

- **BUG-001 — Event color vs. reliable add on iOS (fix in progress, Milestone 3).**
  Apple Calendar colors events by their **containing calendar**, not by the `.ics`
  `COLOR` property, so per-event color does not work on iPhone.
  - `METHOD:REQUEST` invites add reliably via Accept, but iOS always files accepted
    invites in the **Default** calendar and won't let you move them afterward — so
    they can't live in the colored "Sports" calendar.
  - `METHOD:PUBLISH` events let you choose the calendar (and thus color) via
    "Add All to Calendar", but that flow proved unreliable in testing (tapping
    "Done" silently discards the event).
  - Workaround while deferred: temporarily set the iPhone **Default Calendar** to
    "Sports" before accepting REQUEST invites so they inherit its color.
  - **Fix: a subscribed calendar feed** whose color is set once on the device
    (Milestone 3). Verified on-device 2026-10-22 that subscribing to the hosted
    HTTPS feed and choosing a color adds the colored F1 + UFC events reliably
    with no Accept / "Add All" step. **Remaining to close:** confirm an updated
    event updates in place and a removed event disappears without
    re-subscribing (Stage 4).

- **BUG-002 — `.ics` not RFC 5545-compliant; events wouldn't save on iOS (resolved 2026-09-12).**
  Generated invites previewed on iPhone but couldn't be saved. Four spec
  violations were found and fixed in `src/calendar_events/ics.py`
  (+ `email_sender.py`):
  - **Line endings:** `Path.write_text` on Windows re-translated ics.py's `\r\n`
    into `\r\r\n`. Fixed by writing with `newline=""` and attaching the file as
    raw bytes (`read_bytes`) so CRLF survives.
  - **Missing `DTSTAMP`:** required on every `VEVENT`, but was only emitted for
    `METHOD:REQUEST`. Now added unconditionally.
  - **Unfolded long lines:** `DESCRIPTION`/`LOCATION` exceeded the 75-octet limit.
    Added UTF-8-aware folding (§3.1) that won't split multi-byte characters.
  - **`METHOD` placement:** ics.py emitted it after the event; it's now hoisted to
    a calendar-level property before `BEGIN:VEVENT`.
  - All handled by a new `serialize_calendar()` post-processor; covered by tests.
  - **Note:** the file was compliant after these fixes, but the *actual* blocker
    for adding events was client-side — the **Gmail iOS app / Files** don't offer
    "Add to Calendar"; the **native iOS Mail app** does.

## Known decisions

- **Delivery:** generate `.ics` files and email them via SMTP.
- **Data sources:** prefer public/free APIs, fall back to HTML scraping.
- **Dedup:** simple JSON file in `data/`.
- **Tooling:** `requirements.txt` + `venv`.
- **Config:** `config.yaml` for settings, environment variables for secrets.
