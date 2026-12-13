"""What the real ranking does with the demo dataset (pure domain, no network).

The lexical and popularity signals alone (the embedding provider disabled) must already give the
three personas different top 3 lists, and the cold-start customer the popularity list. Sales are
what the seed creates: the tickets of every persona purchase.
"""

from collections import Counter
from datetime import UTC, datetime

from demo import dataset
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.profile import Purchase
from recommendations_service.domain.ranking import RankingResult, recommend

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
OWNERS = {o.key: f"owner-{o.key}" for o in dataset.ORGANIZERS}


def catalog() -> dict[str, EventInfo]:
    result = {}
    for e in dataset.EVENTS:
        start, end = dataset.schedule(e, NOW)
        result[e.key] = EventInfo(
            e.key, e.name, e.venue, e.description, OWNERS[e.organizer], start, end_at=end
        )
    return result


def sales() -> dict[str, int]:
    sold: Counter[str] = Counter()
    for persona in dataset.PERSONAS:
        for purchase in persona.purchases:
            sold[purchase.event] += purchase.tickets
    return dict(sold)


def ranking_for(persona: dataset.Persona, limit: int = 3) -> RankingResult:
    events = catalog()
    return recommend(
        events=list(events.values()),
        now=NOW,
        limit=limit,
        purchases=[Purchase(p.event, p.tickets, NOW) for p in persona.purchases],
        purchased_events={p.event: events[p.event] for p in persona.purchases},
        sales=sales(),
    )


def top3(persona: dataset.Persona) -> list[str]:
    return [item.event.id for item in ranking_for(persona).items]


def test_every_persona_gets_three_items_that_it_did_not_buy():
    for persona in dataset.PERSONAS:
        keys = top3(persona)
        assert len(keys) == 3
        assert not set(keys) & {p.event for p in persona.purchases}


def test_the_three_personas_get_three_different_top_3_lists():
    lists = [tuple(top3(persona)) for persona in dataset.PERSONAS]
    assert len(set(lists)) == 3
    assert len({frozenset(keys) for keys in lists}) == 3


def test_each_top_3_holds_an_event_of_the_persona_theme():
    themes = {
        "demo-jazz": ("jazz-",),
        "demo-escena": ("teatro-", "standup-", "comedia-"),
        "demo-futbol": ("futbol-", "basquet-"),
    }
    for persona in dataset.PERSONAS:
        keys = top3(persona)
        assert any(k.startswith(themes[persona.username]) for k in keys), (persona.username, keys)


def test_the_cold_start_customer_gets_the_popularity_list_best_sellers_first():
    result = ranking_for(dataset.COLD_START, limit=5)
    assert result.strategy == "popularity"
    sold = sales()
    tickets = [sold[item.event.id] for item in result.items]
    assert tickets == sorted(tickets, reverse=True)
    assert result.items[0].event.id == max(sold, key=lambda k: sold[k])


def test_the_personas_rank_with_the_hybrid_strategy():
    for persona in dataset.PERSONAS:
        assert ranking_for(persona).strategy == "hybrid"
