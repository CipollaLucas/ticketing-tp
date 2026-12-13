"""The synthetic demo dataset (design D13): shape, consistency and the personas' histories.

Pure data, no network. The three personas must be distinguishable by what they bought, and no
event carries a category (the proposal defers categories to Stage III).
"""

import dataclasses
import re
from datetime import UTC, datetime, timedelta

from demo import dataset

IDENTITY_USERNAME = re.compile(r"^[a-z0-9_-]{3,50}$")
EVENTS_NAME_LIMIT, EVENTS_DESCRIPTION_LIMIT, EVENTS_VENUE_LIMIT = 200, 5000, 300
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def event_by_key() -> dict[str, dataset.DemoEvent]:
    return {e.key: e for e in dataset.EVENTS}


def test_the_dataset_has_about_two_dozen_events_from_three_organizers():
    assert len(dataset.EVENTS) == 24
    assert len(dataset.ORGANIZERS) == 3
    for organizer in dataset.ORGANIZERS:
        owned = [e for e in dataset.EVENTS if e.organizer == organizer.key]
        assert len(owned) >= 6, organizer.key


def test_every_event_has_all_the_required_fields_within_the_events_limits():
    for event in dataset.EVENTS:
        assert event.key and event.name.strip() and event.venue.strip()
        assert event.description.strip()
        assert len(event.name) <= EVENTS_NAME_LIMIT
        assert len(event.description) <= EVENTS_DESCRIPTION_LIMIT
        assert len(event.venue) <= EVENTS_VENUE_LIMIT
        assert event.zones, event.key
        assert event.duration_hours > 0


def test_keys_names_and_zone_names_are_unique():
    keys = [e.key for e in dataset.EVENTS]
    names = [e.name for e in dataset.EVENTS]
    assert len(set(keys)) == len(keys)
    assert len(set(names)) == len(names)
    for event in dataset.EVENTS:
        zone_names = [z.name for z in event.zones]
        assert len(set(zone_names)) == len(zone_names), event.key


def test_zones_have_a_positive_capacity_a_price_and_a_known_currency():
    for event in dataset.EVENTS:
        for zone in event.zones:
            assert zone.capacity >= 1
            assert zone.price_minor >= 0
            assert zone.currency in {"ARS", "USD", "EUR"}


def test_start_offsets_are_positive_so_every_event_starts_after_the_run():
    for event in dataset.EVENTS:
        assert event.starts_in_days >= 1, event.key
        start, end = dataset.schedule(event, NOW)
        assert start > NOW
        assert end > start
        assert start.tzinfo is not None and end.tzinfo is not None


def test_start_dates_move_with_the_run_time_not_with_a_calendar_date():
    event = dataset.EVENTS[0]
    first, _ = dataset.schedule(event, NOW)
    later, _ = dataset.schedule(event, NOW + timedelta(days=400))
    assert later - first >= timedelta(days=399)


def test_the_catalog_is_spread_over_several_venues_and_start_dates():
    assert len({e.venue for e in dataset.EVENTS}) >= 6
    assert len({e.starts_in_days for e in dataset.EVENTS}) >= 12


def test_there_are_no_categories_anywhere():
    for cls in (dataset.DemoEvent, dataset.Organizer, dataset.Persona, dataset.Purchase):
        names = {f.name for f in dataclasses.fields(cls)}
        assert not names & {"category", "categories", "type", "tags", "genre"}, cls


def test_texts_are_spanish():
    for event in dataset.EVENTS:
        assert re.search(r"\b(de|el|la|con|para|y)\b", event.description.lower()), event.key


def test_every_user_is_marked_as_a_demo_by_its_display_name():
    users = [*dataset.ORGANIZERS, *dataset.PERSONAS, dataset.COLD_START]
    for user in users:
        assert user.display_name.endswith("(demo)"), user.username


def test_usernames_fit_the_identity_rules_are_unique_and_clearly_demo():
    users = [o.username for o in dataset.ORGANIZERS]
    users += [p.username for p in dataset.PERSONAS] + [dataset.COLD_START.username]
    assert len(set(users)) == len(users)
    for username in users:
        assert IDENTITY_USERNAME.match(username), username
        assert username.startswith("demo-"), username


def test_no_dataclass_holds_a_password_or_a_token():
    for cls in (
        dataset.DemoEvent,
        dataset.Organizer,
        dataset.Persona,
        dataset.Purchase,
        dataset.Zone,
    ):
        for field in dataclasses.fields(cls):
            assert not re.search(r"pass|secret|token", field.name), (cls, field.name)


def test_there_are_three_personas_with_history_and_a_cold_start_customer_without():
    assert len(dataset.PERSONAS) == 3
    for persona in dataset.PERSONAS:
        assert 3 <= len(persona.purchases) <= 6, persona.username
    assert dataset.COLD_START.purchases == ()


def test_purchases_refer_to_existing_events_and_zones_within_capacity():
    events = event_by_key()
    for persona in dataset.PERSONAS:
        for purchase in persona.purchases:
            assert purchase.event in events, (persona.username, purchase.event)
            zones = {z.name: z for z in events[purchase.event].zones}
            assert purchase.zone in zones, (persona.username, purchase.event)
            assert 1 <= purchase.tickets <= min(zones[purchase.zone].capacity, 100)


def test_a_persona_never_buys_the_same_event_twice():
    for persona in dataset.PERSONAS:
        keys = [p.event for p in persona.purchases]
        assert len(set(keys)) == len(keys), persona.username


def test_the_three_histories_differ_and_do_not_share_any_event():
    histories = [{p.event for p in persona.purchases} for persona in dataset.PERSONAS]
    for i, first in enumerate(histories):
        for second in histories[i + 1 :]:
            assert not first & second


def test_each_persona_history_is_about_its_theme_in_the_event_text():
    events = event_by_key()
    themes = {
        "demo-jazz": "jazz",
        "demo-escena": "teatro|comedia|stand-up",
        "demo-futbol": "fútbol",
    }
    for persona in dataset.PERSONAS:
        pattern = re.compile(themes[persona.username])
        bought = [events[p.event] for p in persona.purchases]
        hits = [e for e in bought if pattern.search((e.name + " " + e.description).lower())]
        assert len(hits) >= 3, persona.username


def test_every_event_is_published_through_a_known_organizer():
    organizers = {o.key for o in dataset.ORGANIZERS}
    assert {e.organizer for e in dataset.EVENTS} == organizers
