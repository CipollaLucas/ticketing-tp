"""The catalog event as ranking sees it. Pure data."""

from dataclasses import dataclass
from datetime import datetime

from recommendations_service.domain.lexical import event_tokens

PUBLISHED = "published"


@dataclass(frozen=True)
class EventInfo:
    """An event of the catalog copy, as far as ranking needs it."""

    id: str
    name: str
    venue: str
    description: str
    owner_id: str
    start_at: datetime
    status: str = PUBLISHED
    end_at: datetime | None = None

    @property
    def tokens(self) -> list[str]:
        return event_tokens(self.name, self.venue, self.description, self.owner_id)
