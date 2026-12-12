"""Lexical similarity (design D4): tokenizer, sublinear TF-IDF and cosine. Pure, no I/O.

Tokens come from name, venue and description with accents folded and Spanish and English
stopwords removed, plus the special tokens `venue:<slug>` and `organizer:<owner_id>`.
Vectors are sparse `{term: weight}` dictionaries.
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

SparseVector = dict[str, float]

VENUE_PREFIX = "venue:"
ORGANIZER_PREFIX = "organizer:"

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_SPANISH_STOPWORDS = _words(
    """a al algo algun alguna algunas alguno algunos ante antes aqui asi aun aunque cada como con
    contra cual cuando de del desde donde dos el ella ellas ello ellos en entre era eran es esa
    esas ese eso esos esta estaba estan estar este esto estos fue fueron ha han hasta hay la las le
    les lo los mas me mi mis mucho muy nada ni no nos nuestra nuestro o os otra otras otro otros
    para pero poco por porque que quien se sea ser si sin sobre su sus tambien te tiene todo todos
    tu tus un una unas uno unos y ya yo"""
)
_ENGLISH_STOPWORDS = _words(
    """a about after all also an and any are as at be been but by can for from had has have he her
    his how i if in into is it its just me more my no not of on one or our out so some than that
    the their them then there these they this to up us was we were what when where which who will
    with you your"""
)
STOPWORDS = _SPANISH_STOPWORDS | _ENGLISH_STOPWORDS


def fold(text: str) -> str:
    """Lowercase the text and strip accents: `Teatro Colón` becomes `teatro colon`."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def tokenize(text: str) -> list[str]:
    """Folded words without stopwords or single characters, in order of appearance."""
    return [w for w in _WORD.findall(fold(text)) if len(w) > 1 and w not in STOPWORDS]


def venue_token(venue: str) -> str | None:
    """`venue:teatro-colon` for `Teatro Colón`, regardless of accents, case and punctuation.

    A venue with no letters or digits has no token, so `venue:` with an empty slug never exists.
    """
    slug = "-".join(_WORD.findall(fold(venue)))
    return VENUE_PREFIX + slug if slug else None


def organizer_token(owner_id: str) -> str:
    return ORGANIZER_PREFIX + owner_id


def event_tokens(name: str, venue: str, description: str, owner_id: str | None) -> list[str]:
    """Words of the three text fields plus the venue and organizer special tokens."""
    tokens = tokenize(name) + tokenize(venue) + tokenize(description)
    venue_slug = venue_token(venue)
    if venue_slug:
        tokens.append(venue_slug)
    if owner_id:
        tokens.append(organizer_token(owner_id))
    return tokens


@dataclass(frozen=True)
class TfidfModel:
    """Smoothed idf over a corpus: `idf(t) = ln((1 + N) / (1 + df(t))) + 1`."""

    idf: dict[str, float]
    documents: int

    @classmethod
    def fit(cls, corpus: Iterable[Sequence[str]]) -> "TfidfModel":
        frequencies: Counter[str] = Counter()
        documents = 0
        for tokens in corpus:
            documents += 1
            frequencies.update(set(tokens))
        idf = {t: math.log((1 + documents) / (1 + df)) + 1 for t, df in frequencies.items()}
        return cls(idf=idf, documents=documents)

    @property
    def unseen_idf(self) -> float:
        """The idf of a term that is in no document of the corpus (`df = 0`)."""
        return math.log(1 + self.documents) + 1

    def vectorize(self, tokens: Sequence[str]) -> SparseVector:
        """Sublinear tf (`1 + ln tf`) times idf."""
        return {
            term: (1 + math.log(count)) * self.idf.get(term, self.unseen_idf)
            for term, count in Counter(tokens).items()
        }


def norm(vector: SparseVector) -> float:
    return math.sqrt(sum(w * w for w in vector.values()))


def cosine(a: SparseVector, b: SparseVector) -> float:
    """Cosine of two sparse vectors; 0.0 when either is empty."""
    if not a or not b:
        return 0.0
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(w * large.get(term, 0.0) for term, w in small.items())
    denominator = norm(a) * norm(b)
    return dot / denominator if denominator else 0.0
