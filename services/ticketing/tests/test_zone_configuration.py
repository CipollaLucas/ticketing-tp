"""Zone configuration validates inventory before passing it to one atomic write."""

from uuid import uuid4

import pytest

from ticketing_service.zone_configuration import configure_zone


class RecordingWriter:
    def __init__(self):
        self.writes = []

    def create_if_closed(self, zone, seats):
        self.writes.append((zone, seats))


def test_numbered_zone_persists_exactly_the_identifiers_returned():
    writer = RecordingWriter()
    event_id = uuid4()
    zone, seats = configure_zone(
        writer,
        event_id,
        name="Balcony",
        mode="numbered",
        price_minor=25,
        currency="ARS",
        capacity=None,
        seat_labels=("A1", "A2"),
    )
    assert writer.writes == [(zone, seats)]
    assert zone.event_id == event_id
    assert [seat.label for seat in seats] == ["A1", "A2"]
    assert all(seat.zone_id == zone.id for seat in seats)
    assert len({seat.id for seat in seats}) == 2


@pytest.mark.parametrize("labels", [(), ("A1", "A1"), (" ",)])
def test_invalid_numbered_seats_never_reach_writer(labels):
    writer = RecordingWriter()
    with pytest.raises(ValueError):
        configure_zone(
            writer,
            uuid4(),
            name="Balcony",
            mode="numbered",
            price_minor=25,
            currency="ARS",
            capacity=None,
            seat_labels=labels,
        )
    assert not writer.writes
