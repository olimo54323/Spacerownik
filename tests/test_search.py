"""Testy rozpoznania postaci zapytania wyszukiwania i wzorca LIKE, bez bazy."""

import pytest

from spacerownik.queries.search import QueryKind, SearchQuery, like_prefix, parse_parcel_query, parse_query


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("246401_1.0095.58/4", SearchQuery(QueryKind.PARCEL_ID, "246401_1.0095.58/4")),
        ("246401_1.0095.", SearchQuery(QueryKind.PARCEL_ID, "246401_1.0095.")),
        ("246401_1", SearchQuery(QueryKind.PARCEL_ID, "246401_1")),
        ("95 58/4", SearchQuery(QueryKind.PARCEL_NUMBER, "95 58/4", obreb="0095", number="58/4")),
        ("0095.58", SearchQuery(QueryKind.PARCEL_NUMBER, "0095.58", obreb="0095", number="58")),
        ("Testowa 53/55", SearchQuery(QueryKind.ADDRESS, "Testowa 53/55", number="53/55")),
        ("  aleja   NMP  12A ", SearchQuery(QueryKind.ADDRESS, "aleja NMP 12A", number="12A")),
        ("najswietszej maryi panny", SearchQuery(QueryKind.ADDRESS, "najswietszej maryi panny")),
    ],
)
def test_query_kind_is_recognized(q, expected):
    assert parse_query(q) == expected


@pytest.mark.parametrize("q", ["", " ", "a"])
def test_too_short_query_is_ignored(q):
    assert parse_query(q) is None


def test_like_prefix_quotes_wildcards():
    # Podkreślenie w identyfikatorze działki to w LIKE dowolny znak, więc musi być cytowane
    assert like_prefix("246401_1.0095.") == "246401\\_1.0095.%"
    assert like_prefix("50%\\") == "50\\%\\\\%"


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("58/4", SearchQuery(QueryKind.PARCEL_NUMBER, "58/4", number="58/4")),
        # Jeden znak wystarcza, gdy to numer działki
        ("5", SearchQuery(QueryKind.PARCEL_NUMBER, "5", number="5")),
        (" 95  58/4 ", SearchQuery(QueryKind.PARCEL_NUMBER, "95 58/4", obreb="0095", number="58/4")),
        ("246401_1.0095.", SearchQuery(QueryKind.PARCEL_ID, "246401_1.0095.")),
    ],
)
def test_parcel_tab_query_is_recognized(q, expected):
    assert parse_parcel_query(q) == expected


@pytest.mark.parametrize("q", ["", "Testowa 1", "działka"])
def test_parcel_tab_rejects_other_text(q):
    assert parse_parcel_query(q) is None
