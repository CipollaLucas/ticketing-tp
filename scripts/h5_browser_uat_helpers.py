"""Pure helpers of the H5 browser UAT: a log of the browser's API requests (no Playwright import)."""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

RECOMMENDATIONS_PATH = "/api/v1/me/recommendations"
PREFERENCES_PATH = "/api/v1/me/preferences"
CHAT_PATH = "/api/v1/me/chat"


@dataclass(frozen=True)
class LoggedRequest:
    method: str
    path: str
    query: str
    headers: dict


@dataclass
class RequestLog:
    """What the page sent to /api/v1, recorded from `page.on("request")`."""

    entries: list = field(default_factory=list)

    def record(self, method: str, url: str, headers: dict | None = None) -> None:
        parts = urlsplit(url)
        if not parts.path.startswith("/api/v1/"):
            return
        lowered = {name.lower(): value for name, value in (headers or {}).items()}
        self.entries.append(LoggedRequest(method.upper(), parts.path, parts.query, lowered))

    def matching(self, path: str, method: str | None = None) -> list:
        return [
            entry for entry in self.entries
            if entry.path == path and (method is None or entry.method == method.upper())
        ]

    def count(self, path: str, method: str | None = None) -> int:
        return len(self.matching(path, method))

    def clear(self) -> None:
        self.entries.clear()


def sent_conditional(entry: LoggedRequest) -> bool:
    """True when the browser asked the server to revalidate (If-None-Match)."""
    return bool(entry.headers.get("if-none-match"))


def outline_clipped(card: dict, container: dict, outline_extent: float) -> dict:
    """How many pixels of a focus outline fall outside a clipping container, per side.

    `card` and `container` are rectangles with left/top/right/bottom; `outline_extent` is the
    outline width plus its offset. A positive value means that side of the ring is cut off.
    """
    return {
        "left": max(0.0, container["left"] - (card["left"] - outline_extent)),
        "top": max(0.0, container["top"] - (card["top"] - outline_extent)),
        "right": max(0.0, (card["right"] + outline_extent) - container["right"]),
        "bottom": max(0.0, (card["bottom"] + outline_extent) - container["bottom"]),
    }


def loopback_base(value: str) -> str:
    """The origin of a loopback Vite server, or ValueError: http, host exactly 127.0.0.1, explicit port.

    Parsed, not prefix-matched: `http://127.0.0.1:5173@evil.com` has the host evil.com.
    """
    parts = urlsplit(value)
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError(f"not a loopback origin: {value!r}") from error
    clean = (
        parts.scheme == "http" and parts.hostname == "127.0.0.1" and port
        and parts.username is None and parts.password is None
        and parts.path in ("", "/") and not parts.query and not parts.fragment
        and "@" not in value and "\\" not in value
    )
    if not clean:
        raise ValueError(f"not a loopback origin: {value!r}")
    return f"http://127.0.0.1:{port}"
