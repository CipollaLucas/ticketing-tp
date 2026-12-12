"""Lexical similarity (design D4): tokenizer, sublinear TF-IDF and cosine. Pure, no I/O."""

import math

from recommendations_service.domain.lexical import (
    TfidfModel,
    cosine,
    event_tokens,
    tokenize,
    venue_token,
)


def test_accents_and_case_are_folded():
    assert tokenize("Teatro Colón") == tokenize("teatro colon") == ["teatro", "colon"]


def test_spanish_and_english_stopwords_are_ignored():
    assert tokenize("El concierto de jazz en la ciudad") == ["concierto", "jazz", "ciudad"]
    assert tokenize("The jazz night at the club and a bar") == ["jazz", "night", "club", "bar"]


def test_punctuation_splits_tokens_and_digits_are_kept():
    assert tokenize("Rock-in-Río, 2026!") == ["rock", "rio", "2026"]


def test_empty_text_has_no_tokens():
    assert tokenize("") == []
    assert tokenize("   de la   the ") == []


def test_event_tokens_add_venue_and_organizer_tokens():
    tokens = event_tokens("Jazz", "Teatro Colón", "Noche de jazz", "owner-1")
    assert "venue:teatro-colon" in tokens
    assert "organizer:owner-1" in tokens
    assert tokens.count("jazz") == 2
    assert venue_token("teatro colon") == venue_token("Teatro Colón") == "venue:teatro-colon"


def test_event_tokens_without_venue_or_owner_add_no_special_token():
    tokens = event_tokens("Jazz", "", "", None)
    assert tokens == ["jazz"]


def _model() -> TfidfModel:
    return TfidfModel.fit(
        [
            ["jazz", "night", "venue:colon"],
            ["football", "match", "venue:stadium"],
            ["jazz", "blues", "festival", "venue:park"],
        ]
    )


def test_idf_is_smoothed_and_rare_terms_weigh_more():
    model = _model()
    # smoothed idf = ln((1 + N) / (1 + df)) + 1
    assert math.isclose(model.idf["jazz"], math.log(4 / 3) + 1)
    assert math.isclose(model.idf["football"], math.log(4 / 2) + 1)
    assert model.idf["football"] > model.idf["jazz"]


def test_unknown_term_gets_the_idf_of_an_unseen_term():
    model = _model()
    assert math.isclose(model.unseen_idf, math.log(4 / 1) + 1)
    assert "zzz" in model.vectorize(["zzz"])


def test_tf_is_sublinear():
    model = _model()
    once = model.vectorize(["jazz"])["jazz"]
    thrice = model.vectorize(["jazz", "jazz", "jazz"])["jazz"]
    assert math.isclose(thrice / once, 1 + math.log(3))


def test_cosine_of_identical_vectors_is_one_and_disjoint_is_zero():
    model = _model()
    a = model.vectorize(["jazz", "night"])
    assert math.isclose(cosine(a, a), 1.0)
    assert cosine(a, model.vectorize(["football"])) == 0.0
    assert cosine({}, a) == 0.0
    assert cosine(a, {}) == 0.0


def test_same_venue_event_ranks_above_an_equal_event_elsewhere():
    purchase = event_tokens("Gran noche", "Teatro Colón", "Música en vivo", "o1")
    same_venue = event_tokens("Otra noche", "teatro colon", "Música en vivo", "o2")
    elsewhere = event_tokens("Otra noche", "Estadio Norte", "Música en vivo", "o2")
    model = TfidfModel.fit([purchase, same_venue, elsewhere])
    profile = model.vectorize(purchase)
    assert cosine(profile, model.vectorize(same_venue)) > cosine(
        profile, model.vectorize(elsewhere)
    )


def test_same_organizer_event_ranks_above_an_equal_event_of_another_organizer():
    purchase = event_tokens("Gran noche", "Sala A", "Música en vivo", "o1")
    same_org = event_tokens("Otra noche", "Sala B", "Música en vivo", "o1")
    other_org = event_tokens("Otra noche", "Sala B", "Música en vivo", "o2")
    model = TfidfModel.fit([purchase, same_org, other_org])
    profile = model.vectorize(purchase)
    assert cosine(profile, model.vectorize(same_org)) > cosine(profile, model.vectorize(other_org))


def test_a_venue_with_no_letters_or_digits_has_no_token():
    for venue in ("", "   ", "!!!", "---"):
        assert venue_token(venue) is None
        assert not [t for t in event_tokens("Jazz", venue, "", None) if t.startswith("venue:")]
