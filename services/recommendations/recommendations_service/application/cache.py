"""Cache keys and TTLs (design D9), and the cache as one request sees it.

| Key                            | Content                                  | TTL   |
|--------------------------------|------------------------------------------|-------|
| `rec:v1:catalog`               | catalog copy and its sha256              | 60 s  |
| `rec:v1:popularity:90d`        | `{event_id: tickets}` and its sha256     | 300 s |
| `rec:v1:event:{id}`            | public detail of a purchased event       | 600 s |
| `rec:v1:qemb:{model}:{sha256}` | preference query vector                  | 24 h  |
| `rec:v1:list:{customer_id}`    | `{fingerprint, body}`                    | 120 s |
| `rec:v1:chat:rate:{customer_id}:{window}` | chat message count (an integer) | until the window ends |

The chat counter (`stage-ii-event-chat` design D10) is the only chat key: its name holds the
customer id and the window index, never message text, and it expires with its window.

Preference text and the cache:

- Keys never hold preference text: the query vector is addressed by a hash of the text.
- A list value may hold `reasons[].terms`, words derived from the customer's private preference
  text. This is accepted: the same terms are in the response the customer receives.

Rollback delay (accepted): a list HIT is served without asking the provider, so after the
embedding provider is switched off a HIT can still report the semantic signal as `ok` for up to
120 s (the list TTL). A MISS reports `disabled` at once.
"""

import logging
from typing import Literal

from recommendations_service.application.ports import CachePort, CacheUnavailable

logger = logging.getLogger(__name__)

KEY_PREFIX = "rec:v1"
CATALOG_KEY = f"{KEY_PREFIX}:catalog"
CATALOG_TTL_SECONDS = 60
POPULARITY_KEY = f"{KEY_PREFIX}:popularity:90d"
POPULARITY_TTL_SECONDS = 300
EVENT_TTL_SECONDS = 600
QUERY_EMBEDDING_TTL_SECONDS = 24 * 60 * 60
LIST_TTL_SECONDS = 120

CacheStatus = Literal["HIT", "MISS", "BYPASS"]
HIT: CacheStatus = "HIT"
MISS: CacheStatus = "MISS"
BYPASS: CacheStatus = "BYPASS"


def event_key(event_id: str) -> str:
    return f"{KEY_PREFIX}:event:{event_id}"


def query_embedding_key(model: str, content_sha256: str) -> str:
    return f"{KEY_PREFIX}:qemb:{model}:{content_sha256}"


def list_key(customer_id: str) -> str:
    return f"{KEY_PREFIX}:list:{customer_id}"


def chat_rate_key(customer_id: str, window_index: int) -> str:
    return f"{KEY_PREFIX}:chat:rate:{customer_id}:{window_index}"


class RequestCache:
    """The cache for one request. The first failure switches the rest of the request to no
    cache: reads miss, writes and deletes are skipped, it is logged once, and the status is
    BYPASS. A failure never reaches the caller."""

    def __init__(self, port: CachePort) -> None:
        self._port = port
        self.bypassed = False

    def get(self, key: str) -> str | None:
        if self.bypassed:
            return None
        try:
            return self._port.get(key)
        except CacheUnavailable:
            self._bypass()
            return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if self.bypassed:
            return
        try:
            self._port.set(key, value, ttl_seconds)
        except CacheUnavailable:
            self._bypass()

    def delete(self, key: str) -> None:
        if self.bypassed:
            return
        try:
            self._port.delete(key)
        except CacheUnavailable:
            self._bypass()

    def status(self, hit: bool = False) -> CacheStatus:
        if self.bypassed:
            return BYPASS
        return HIT if hit else MISS

    def _bypass(self) -> None:
        self.bypassed = True
        # Neither the key (it names a customer) nor the value is logged.
        logger.warning("cache unavailable: bypassed for the rest of the request")
