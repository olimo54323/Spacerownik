"""Wyszukiwanie adresów, działek, budynków oraz stref i regulacji planu ogólnego.

`search` przyjmuje zapytanie z jednego pola i rozpoznaje jego postać (`parse_query`): identyfikator działki (albo
jego początek), obręb z numerem działki albo adres. `search_kind` szuka obiektów jednego rodzaju (zakładki
wyszukiwarki interfejsu). Adres jest dopasowywany trigramami (pg_trgm) do tekstu "ulica numer" małymi literami
i bez polskich znaków, więc "najswietszej maryi panny 1" znajdzie "Aleja Najświętszej Maryi Panny 1". Wynik adresu
ma budynek (w obrysie albo najbliższy) i działkę, żeby mapa mogła od razu otworzyć panel.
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
# Numer porządkowy na końcu adresu: "1", "12A", "53/55"; ta sama postać ma numer działki bez obrębu ("58/4")
_HOUSE_NUMBER = re.compile(r"^\d+[a-zA-Z]?(?:/\d+[a-zA-Z]?)?$")


class QueryKind(StrEnum):
    PARCEL_ID = "parcel_id"
    PARCEL_NUMBER = "parcel_number"
    ADDRESS = "address"


class SearchKind(StrEnum):
    """Rodzaj szukanych obiektów (zakładka wyszukiwarki)."""

    ADRES = "adres"
    DZIALKA = "dzialka"
    BUDYNEK = "budynek"
    # Strefy i regulacje planu ogólnego gminy
    POG = "pog"


@dataclass(frozen=True)
class SearchQuery:
    kind: QueryKind
    text: str
    # PARCEL_NUMBER: obręb (4 cyfry z zerami wiodącymi; None – dowolny) i numer działki;
    # ADDRESS: numer porządkowy, jeśli podany
    obreb: str | None = None
    number: str | None = None


@dataclass(frozen=True)
class SearchResult:
    # "adres", "dzialka", "budynek", "strefa" albo "regulacja"
    kind: str
    label: str
    # Identyfikator obiektu: id_iip punktu adresowego, id_dzialki, id_budynku albo lokalny_id strefy lub regulacji
    id: str
    lon: float
    lat: float
    id_dzialki: str | None = None
    id_budynku: str | None = None
    # Symbol strefy lub regulacji planu (np. SU, OUZ)
    symbol: str | None = None


def parse_query(q: str) -> SearchQuery | None:
    """Rozpoznaje postać zapytania; None dla zapytania pustego lub za krótkiego."""
    text = " ".join(q.split())
    if len(text) < MIN_QUERY_LENGTH:
        return None
    if _PARCEL_ID.match(text):
        return SearchQuery(QueryKind.PARCEL_ID, text)
    if match := _PARCEL_NUMBER.match(text):
        return SearchQuery(QueryKind.PARCEL_NUMBER, text, obreb=match[1].zfill(4), number=match[2])
    return _address_query(text)


def parse_parcel_query(q: str) -> SearchQuery | None:
    """Zapytanie zakładki działek: identyfikator (albo początek), obręb z numerem albo sam numer we wszystkich
    obrębach; None, gdy tekst nie jest żadną z tych postaci. Sam numer może mieć jeden znak ("5")."""
    text = " ".join(q.split())
    if _HOUSE_NUMBER.match(text):
        return SearchQuery(QueryKind.PARCEL_NUMBER, text, number=text)
    query = parse_query(text)
    return query if query and query.kind is not QueryKind.ADDRESS else None


def _address_query(text: str) -> SearchQuery:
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
    limit = _clamp(limit)
    if query.kind is QueryKind.ADDRESS:
        return _addresses(conn, query, limit)
    return _parcel_search(conn, query, limit)


def search_kind(conn: psycopg.Connection, kind: SearchKind, q: str, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Do `limit` obiektów jednego rodzaju; pusta lista dla zapytania za krótkiego albo w złej postaci.

    - adres: zawsze dopasowanie adresu,
    - dzialka: jak `parse_parcel_query`,
    - budynek: identyfikator EGiB (albo jego początek) albo adres – budynek z punktem adresowym w obrysie
      lub najbliższy, każdy budynek raz z listą pasujących adresów,
    - pog: oznaczenie strefy lub regulacji (także początek), symbol albo fragment nazwy, bez polskich znaków.
    """
    text = " ".join(q.split())
    limit = _clamp(limit)
    if kind is SearchKind.DZIALKA:
        query = parse_parcel_query(text)
        return _parcel_search(conn, query, limit) if query else []
    if len(text) < MIN_QUERY_LENGTH:
        return []
    match kind:
        case SearchKind.ADRES:
            return _addresses(conn, _address_query(text), limit)
        case SearchKind.BUDYNEK:
            if _PARCEL_ID.match(text):
                return _buildings_by_id(conn, text, limit)
            return _buildings_by_address(conn, _address_query(text), limit)
        case SearchKind.POG:
            return _plan_objects(conn, text, limit)


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


def _parcel_search(conn: psycopg.Connection, query: SearchQuery, limit: int) -> list[SearchResult]:
    if query.kind is QueryKind.PARCEL_ID:
        return _parcels(conn, "d.id_dzialki LIKE %(pattern)s", {"pattern": like_prefix(query.text)}, limit)
    # Obręb i numer na końcu identyfikatora: "<jednostka>.<obręb>.<numer>"; bez obrębu – sam numer po kropce
    suffix = f".{query.obreb}.{query.number}" if query.obreb else f".{query.number}"
    pattern = "%" + like_prefix(suffix)[:-1]
    return _parcels(conn, "d.id_dzialki LIKE %(pattern)s", {"pattern": pattern}, limit)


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


# Punkt wewnątrz budynku `b` (do przybliżenia mapy) i działka, na której leży
_BUILDING_POINT_AND_PARCEL = """
    CROSS JOIN LATERAL (SELECT ST_PointOnSurface(b.geom) AS geom) AS inside
    CROSS JOIN LATERAL (SELECT ST_Transform(inside.geom, 4326) AS geom) AS p
    LEFT JOIN LATERAL (
        SELECT d.id_dzialki FROM public.dzialka d WHERE ST_Intersects(d.geom, inside.geom) ORDER BY d.id_dzialki LIMIT 1
    ) AS parcel ON true
"""


def _buildings_by_id(conn: psycopg.Connection, text: str, limit: int) -> list[SearchResult]:
    sql = f"""
        SELECT 'budynek' AS kind, 'Budynek ' || b.id_budynku AS label, b.id_budynku AS id,
               ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, parcel.id_dzialki, b.id_budynku AS id_budynku
        FROM public.budynek b
        {_BUILDING_POINT_AND_PARCEL}
        WHERE b.id_budynku LIKE %(pattern)s AND b.geom IS NOT NULL
        ORDER BY b.id_budynku
        LIMIT %(limit)s
    """
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, {"pattern": like_prefix(text), "limit": limit}).fetchall()


def _buildings_by_address(conn: psycopg.Connection, query: SearchQuery, limit: int) -> list[SearchResult]:
    # Najlepsze adresy (z zapasem, bo kilka adresów może wskazywać ten sam budynek) zgrupowane po budynku
    sql = f"""
        WITH q AS (SELECT spacerownik.f_unaccent(lower(%(text)s::text)) AS t),
        matches AS (
            SELECT building.id_budynku, concat_ws(' ', a.nazwa_ulicy, a.numer_porzadkowy) AS adres,
                   lower(a.numer_porzadkowy) = lower(%(number)s::text) AS exact,
                   similarity({ADDRESS_TEXT}, q.t) AS score
            FROM spacerownik.adres_punkt a
            CROSS JOIN q
            CROSS JOIN LATERAL ({BUILDING_FOR_POINT.format(point="a.geom")}) AS building
            WHERE {ADDRESS_TEXT} %% q.t
            ORDER BY exact DESC NULLS LAST, score DESC
            LIMIT %(candidates)s
        ),
        found AS (
            SELECT id_budynku, string_agg(DISTINCT adres, ', ' ORDER BY adres) AS adresy,
                   bool_or(exact) AS exact, max(score) AS score
            FROM matches
            GROUP BY id_budynku
        )
        SELECT 'budynek' AS kind, 'Budynek: ' || f.adresy AS label, b.id_budynku AS id,
               ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, parcel.id_dzialki, b.id_budynku AS id_budynku
        FROM found f
        JOIN public.budynek b ON b.id_budynku = f.id_budynku
        {_BUILDING_POINT_AND_PARCEL}
        ORDER BY f.exact DESC NULLS LAST, f.score DESC, b.id_budynku
        LIMIT %(limit)s
    """
    params = {"text": query.text, "number": query.number, "candidates": limit * 5, "limit": limit}
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, params).fetchall()


def _plan_objects(conn: psycopg.Connection, text: str, limit: int) -> list[SearchResult]:
    # Nazwy z list kodowych są pisane bez spacji (StrefaUslugowa), więc fragment nazwy porównujemy bez spacji;
    # tabel planu jest kilka tysięcy wierszy, więc przeszukanie bez indeksu jest szybkie
    sql = """
        WITH q AS (SELECT lower(%(text)s::text) AS t),
        objects AS (
            SELECT 'strefa' AS kind, 'Strefa ' AS label_prefix, s.oznaczenie, s.lokalny_id, s.symbol, s.geom,
                   spacerownik.f_unaccent(lower(s.nazwa)) AS name_text
            FROM public.strefa_planistyczna s
            UNION ALL
            SELECT 'regulacja', 'Regulacja ', r.oznaczenie, r.lokalny_id, r.symbol, r.geom,
                   spacerownik.f_unaccent(lower(r.rodzaj || ' ' || coalesce(r.nazwa, '')))
            FROM public.regulacja r
        )
        SELECT o.kind, o.label_prefix || o.oznaczenie AS label, o.lokalny_id AS id,
               ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, o.symbol
        FROM objects o
        CROSS JOIN q
        CROSS JOIN LATERAL (SELECT ST_Transform(ST_PointOnSurface(o.geom), 4326) AS geom) AS p
        WHERE o.geom IS NOT NULL
          AND (lower(o.oznaczenie) LIKE %(prefix)s
               OR lower(o.symbol) = q.t
               OR replace(o.name_text, ' ', '') LIKE '%%' || spacerownik.f_unaccent(%(fragment)s::text))
        ORDER BY lower(o.oznaczenie) = q.t DESC, lower(o.oznaczenie) LIKE %(prefix)s DESC,
                 length(o.oznaczenie), o.oznaczenie, o.kind
        LIMIT %(limit)s
    """
    lowered = text.lower()
    params = {
        "text": text,
        "prefix": like_prefix(lowered),
        "fragment": like_prefix(lowered.replace(" ", "")),
        "limit": limit,
    }
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, params).fetchall()
