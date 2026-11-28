"""Wyszukiwanie adresów i działek z jednego pola tekstowego.

Postać zapytania rozpoznaje `parse_query`: identyfikator działki (albo jego początek), obręb z numerem działki
albo adres. Adres jest dopasowywany trigramami (pg_trgm) do tekstu "ulica numer" małymi literami i bez polskich
znaków, więc "najswietszej maryi panny 1" znajdzie "Aleja Najświętszej Maryi Panny 1". Wynik adresu ma budynek
(w obrysie albo najbliższy) i działkę, żeby mapa mogła od razu otworzyć panel.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

from spacerownik.queries.buildings import BUILDING_FOR_POINT

DEFAULT_LIMIT = 10
MAX_LIMIT = 50
# Krótsze zapytanie dopasowałoby przypadkowe adresy
MIN_QUERY_LENGTH = 2

# Tekst adresu jak w indeksie ix_adres_punkt_adres_trgm (sql/schema.sql); inne wyrażenie pominęłoby indeks
ADDRESS_TEXT = "spacerownik.f_unaccent(lower(coalesce(a.nazwa_ulicy, '') || ' ' || a.numer_porzadkowy))"

# Identyfikator działki: TERYT jednostki (6 cyfr), podkreślenie, typ jednostki, a dalej obręb i numer
_PARCEL_ID = re.compile(r"^\d{6}_\d(\.\S*)?$")
# Obręb i numer działki rozdzielone spacją albo kropką: "95 58/4", "0095.58/4" (ukośnik należy do numeru)
_PARCEL_NUMBER = re.compile(r"^(\d{1,4})[ .](\d+[a-zA-Z]?(?:/\d+[a-zA-Z]?)?)$")
# Numer porządkowy na końcu adresu: "1", "12A", "53/55"
_HOUSE_NUMBER = re.compile(r"^\d+[a-zA-Z]?(?:/\d+[a-zA-Z]?)?$")


class QueryKind(StrEnum):
    PARCEL_ID = "parcel_id"
    PARCEL_NUMBER = "parcel_number"
    ADDRESS = "address"


@dataclass(frozen=True)
class SearchQuery:
    kind: QueryKind
    text: str
    # PARCEL_NUMBER: obręb (4 cyfry z zerami wiodącymi) i numer działki; ADDRESS: numer porządkowy, jeśli podany
    obreb: str | None = None
    number: str | None = None


@dataclass(frozen=True)
class SearchResult:
    # "adres" albo "dzialka"
    kind: str
    label: str
    # Identyfikator obiektu: id_iip punktu adresowego albo id_dzialki
    id: str
    lon: float
    lat: float
    id_dzialki: str | None = None
    id_budynku: str | None = None


def parse_query(q: str) -> SearchQuery | None:
    """Rozpoznaje postać zapytania; None dla zapytania pustego lub za krótkiego."""
    text = " ".join(q.split())
    if len(text) < MIN_QUERY_LENGTH:
        return None
    if _PARCEL_ID.match(text):
        return SearchQuery(QueryKind.PARCEL_ID, text)
    if match := _PARCEL_NUMBER.match(text):
        return SearchQuery(QueryKind.PARCEL_NUMBER, text, obreb=match[1].zfill(4), number=match[2])
    last = text.rsplit(" ", 1)[-1]
    return SearchQuery(QueryKind.ADDRESS, text, number=last if _HOUSE_NUMBER.match(last) else None)


def like_prefix(text: str) -> str:
    """Wzorzec LIKE "zaczyna się od": znaki %, _ i \\ są cytowane (identyfikator działki zawiera podkreślenie)."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def search(conn: psycopg.Connection, q: str, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Do `limit` dopasowań (najwyżej `MAX_LIMIT`); pusta lista, gdy zapytanie jest za krótkie."""
    query = parse_query(q)
    if query is None:
        return []
    limit = max(1, min(limit, MAX_LIMIT))
    match query.kind:
        case QueryKind.PARCEL_ID:
            return _parcels(conn, "d.id_dzialki LIKE %(pattern)s", {"pattern": like_prefix(query.text)}, limit)
        case QueryKind.PARCEL_NUMBER:
            # Obręb i numer na końcu identyfikatora: "<jednostka>.<obręb>.<numer>"
            pattern = "%" + like_prefix(f".{query.obreb}.{query.number}")[:-1]
            return _parcels(conn, "d.id_dzialki LIKE %(pattern)s", {"pattern": pattern}, limit)
        case QueryKind.ADDRESS:
            return _addresses(conn, query, limit)


def _parcels(conn: psycopg.Connection, condition: str, params: dict, limit: int) -> list[SearchResult]:
    sql = f"""
        SELECT 'dzialka' AS kind,
               concat_ws(', ', 'Działka ' || d.numer_dzialki, 'obręb ' || coalesce(d.nazwa_obrebu, d.numer_obrebu))
                   || ' (' || d.id_dzialki || ')' AS label,
               d.id_dzialki AS id, ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, d.id_dzialki AS id_dzialki
        FROM public.dzialka d
        CROSS JOIN LATERAL (SELECT ST_Transform(ST_PointOnSurface(d.geom), 4326) AS geom) AS p
        WHERE {condition} AND d.geom IS NOT NULL
        ORDER BY d.id_dzialki
        LIMIT %(limit)s
    """
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, {**params, "limit": limit}).fetchall()


def _addresses(conn: psycopg.Connection, query: SearchQuery, limit: int) -> list[SearchResult]:
    # %% to operator podobieństwa pg_trgm (%) zapisany obok parametrów psycopg
    sql = f"""
        WITH q AS (SELECT spacerownik.f_unaccent(lower(%(text)s::text)) AS t)
        SELECT 'adres' AS kind,
               concat_ws(', ', concat_ws(' ', a.nazwa_ulicy, a.numer_porzadkowy), m.nazwa_miejscowosci) AS label,
               a.id_iip::text AS id, ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat,
               parcel.id_dzialki, building.id_budynku
        FROM spacerownik.adres_punkt a
        CROSS JOIN q
        LEFT JOIN spacerownik.miejscowosc m USING (id_miejscowosci)
        CROSS JOIN LATERAL (SELECT ST_Transform(a.geom, 4326) AS geom) AS p
        LEFT JOIN LATERAL (
            SELECT d.id_dzialki FROM public.dzialka d WHERE ST_Intersects(d.geom, a.geom) ORDER BY d.id_dzialki LIMIT 1
        ) AS parcel ON true
        LEFT JOIN LATERAL ({BUILDING_FOR_POINT.format(point="a.geom")}) AS building ON true
        WHERE {ADDRESS_TEXT} %% q.t
        ORDER BY lower(a.numer_porzadkowy) = lower(%(number)s::text) DESC NULLS LAST,
                 similarity({ADDRESS_TEXT}, q.t) DESC,
                 a.nazwa_ulicy, a.numer_porzadkowy
        LIMIT %(limit)s
    """
    params = {"text": query.text, "number": query.number, "limit": limit}
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, params).fetchall()
