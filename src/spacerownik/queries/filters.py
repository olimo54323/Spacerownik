"""Wyszukiwanie szczegółowe: adresy, działki, budynki oraz strefy i regulacje planu po polach formularza.

Każde wypełnione pole zawęża wynik (warunki łączy AND); filtr bez żadnego pola daje pustą listę, żeby formularz
nie wypisywał całej bazy. Wyniki mają postać `SearchResult` jak w szybkim wyszukiwaniu, więc interfejs otwiera
dla nich te same panele. Teksty (ulica, numer porządkowy, oznaczenie) są porównywane bez względu na wielkość liter,
a nazwa ulicy także bez polskich znaków.
"""

from dataclasses import asdict, dataclass
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

from spacerownik.queries.buildings import ADDRESS_OF_BUILDING, BUILDING_FOR_POINT
from spacerownik.queries.search import MAX_LIMIT, SearchResult, like_prefix

# Formularz zwykle zwraca więcej trafień niż szybkie wyszukiwanie (np. wszystkie strefy SU)
DEFAULT_LIMIT = MAX_LIMIT


@dataclass(frozen=True)
class AddressFilter:
    # Identyfikator miejscowości (TERYT SIMC) z listy miejscowości
    miejscowosc: str | None = None
    # Nazwa ulicy albo jej fragment
    ulica: str | None = None
    # Numer porządkowy albo jego początek ("12" znajdzie 12, 12A, 12/14)
    numer: str | None = None


@dataclass(frozen=True)
class ParcelFilter:
    # Początek identyfikatora działki
    id: str | None = None
    # Jednostka ewidencyjna (TERYT z typem, np. 246401_1)
    jednostka: str | None = None
    # Numer obrębu (np. 0095)
    obreb: str | None = None
    # Numer działki; sam numer bez ułamka znajdzie też działki podzielone ("58" → 58, 58/1, 58/4)
    numer: str | None = None


@dataclass(frozen=True)
class BuildingFilter:
    id: str | None = None
    jednostka: str | None = None
    obreb: str | None = None
    # Numer budynku w obrębie z identyfikatora <jednostka>.<obręb>.<numer>[_BUD]
    numer: str | None = None
    # Adres budynku: punkt adresowy w obrysie albo najbliższy (jak w szybkim wyszukiwaniu)
    ulica: str | None = None
    numer_adresu: str | None = None
    # Kod rodzaju KŚT (budynek.rodzaj), np. "m"
    rodzaj: str | None = None


class PlanObject(StrEnum):
    STREFA = "strefa"
    REGULACJA = "regulacja"


@dataclass(frozen=True)
class PlanFilter:
    obiekt: PlanObject = PlanObject.STREFA
    # Początek oznaczenia (np. "1S" znajdzie 1SU, 1SK, 1SW)
    oznaczenie: str | None = None
    # Strefy: symbol (SU, SW…), kody profili z ontologii KPT i zakresy parametrów zabudowy (od–do, włącznie)
    symbol: str | None = None
    profil_podstawowy: str | None = None
    profil_dodatkowy: str | None = None
    wysokosc_od: float | None = None
    wysokosc_do: float | None = None
    intensywnosc_od: float | None = None
    intensywnosc_do: float | None = None
    zabudowa_od: float | None = None
    zabudowa_do: float | None = None
    pbc_od: float | None = None
    pbc_do: float | None = None
    # Regulacje: rodzaj (np. ObszarUzupelnieniaZabudowy)
    rodzaj: str | None = None


# Zakresy parametrów strefy: pola filtra (od, do) i kolumna tabeli strefa_planistyczna
_ZONE_RANGES = (
    ("wysokosc", "s.maks_wysokosc_zabudowy"),
    ("intensywnosc", "s.maks_nadziemna_intensywnosc_zabudowy"),
    ("zabudowa", "s.maks_udzial_powierzchni_zabudowy"),
    ("pbc", "s.min_udzial_powierzchni_biologicznie_czynnej"),
)

# Numer porządkowy jako liczba do sortowania (2 przed 10); numer bez cyfr na początku trafia na koniec
_HOUSE_NUMBER_ORDER = "NULLIF(substring({column} from '^[0-9]+'), '')::int NULLS LAST, {column}"


def _filled(value: str | None) -> str | None:
    """Tekst pola bez zbędnych spacji; puste pole formularza to brak warunku."""
    if value is None:
        return None
    text = " ".join(value.split())
    return text or None


def _street_condition(params: dict, ulica: str, alias: str = "a") -> str:
    params["ulica"] = "%" + like_prefix(ulica.lower())
    return f"spacerownik.f_unaccent(lower(coalesce({alias}.nazwa_ulicy, ''))) LIKE spacerownik.f_unaccent(%(ulica)s)"


def _fetch(conn: psycopg.Connection, sql: str, params: dict) -> list[SearchResult]:
    with conn.cursor(row_factory=class_row(SearchResult)) as cursor:
        return cursor.execute(sql, params).fetchall()


def addresses(conn: psycopg.Connection, where: AddressFilter, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Punkty adresowe spełniające wszystkie wypełnione pola, z budynkiem i działką."""
    conditions: list[str] = []
    params: dict = {"limit": _clamp(limit)}
    if miejscowosc := _filled(where.miejscowosc):
        conditions.append("a.id_miejscowosci = %(miejscowosc)s")
        params["miejscowosc"] = miejscowosc
    if ulica := _filled(where.ulica):
        conditions.append(_street_condition(params, ulica))
    if numer := _filled(where.numer):
        conditions.append("lower(a.numer_porzadkowy) LIKE %(numer)s")
        params["numer"] = like_prefix(numer.lower())
    if not conditions:
        return []
    sql = f"""
        SELECT 'adres' AS kind,
               concat_ws(', ', concat_ws(' ', a.nazwa_ulicy, a.numer_porzadkowy), m.nazwa_miejscowosci) AS label,
               a.id_iip::text AS id, ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat,
               parcel.id_dzialki, building.id_budynku
        FROM spacerownik.adres_punkt a
        LEFT JOIN spacerownik.miejscowosc m USING (id_miejscowosci)
        CROSS JOIN LATERAL (SELECT ST_Transform(a.geom, 4326) AS geom) AS p
        LEFT JOIN LATERAL (
            SELECT d.id_dzialki FROM public.dzialka d WHERE ST_Intersects(d.geom, a.geom) ORDER BY d.id_dzialki LIMIT 1
        ) AS parcel ON true
        LEFT JOIN LATERAL ({BUILDING_FOR_POINT.format(point="a.geom")}) AS building ON true
        WHERE {" AND ".join(conditions)}
        ORDER BY a.nazwa_ulicy, {_HOUSE_NUMBER_ORDER.format(column="a.numer_porzadkowy")}
        LIMIT %(limit)s
    """
    return _fetch(conn, sql, params)


def parcels(conn: psycopg.Connection, where: ParcelFilter, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Działki spełniające wszystkie wypełnione pola."""
    conditions: list[str] = []
    params: dict = {"limit": _clamp(limit)}
    if id_prefix := _filled(where.id):
        conditions.append("d.id_dzialki LIKE %(id)s")
        params["id"] = like_prefix(id_prefix)
    if jednostka := _filled(where.jednostka):
        conditions.append("d.numer_jednostki = %(jednostka)s")
        params["jednostka"] = jednostka
    if obreb := _filled(where.obreb):
        conditions.append("d.numer_obrebu = %(obreb)s")
        params["obreb"] = obreb
    if numer := _filled(where.numer):
        # Numer z ułamkiem dokładnie, bez ułamka – także działki podzielone (58/1, 58/4)
        conditions.append("(d.numer_dzialki = %(numer)s OR d.numer_dzialki LIKE %(numer_split)s)")
        params["numer"] = numer
        params["numer_split"] = like_prefix(f"{numer}/")
    if not conditions:
        return []
    sql = f"""
        SELECT 'dzialka' AS kind,
               concat_ws(', ', 'Działka ' || d.numer_dzialki, 'obręb ' || coalesce(d.nazwa_obrebu, d.numer_obrebu))
                   || ' (' || d.id_dzialki || ')' AS label,
               d.id_dzialki AS id, ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, d.id_dzialki AS id_dzialki
        FROM public.dzialka d
        CROSS JOIN LATERAL (SELECT ST_Transform(ST_PointOnSurface(d.geom), 4326) AS geom) AS p
        WHERE {" AND ".join(conditions)} AND d.geom IS NOT NULL
        ORDER BY d.numer_jednostki, d.numer_obrebu, {_HOUSE_NUMBER_ORDER.format(column="d.numer_dzialki")}
        LIMIT %(limit)s
    """
    return _fetch(conn, sql, params)


def buildings(conn: psycopg.Connection, where: BuildingFilter, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Budynki spełniające wszystkie wypełnione pola; jednostka, obręb i numer pochodzą z identyfikatora."""
    conditions: list[str] = []
    params: dict = {"limit": _clamp(limit)}
    if id_prefix := _filled(where.id):
        conditions.append("b.id_budynku LIKE %(id)s")
        params["id"] = like_prefix(id_prefix)
    if jednostka := _filled(where.jednostka):
        conditions.append("split_part(b.id_budynku, '.', 1) = %(jednostka)s")
        params["jednostka"] = jednostka
    if obreb := _filled(where.obreb):
        conditions.append("split_part(b.id_budynku, '.', 2) = %(obreb)s")
        params["obreb"] = obreb
    if numer := _filled(where.numer):
        conditions.append("split_part(split_part(b.id_budynku, '.', 3), '_', 1) = %(numer)s")
        params["numer"] = numer
    if rodzaj := _filled(where.rodzaj):
        conditions.append("b.rodzaj = %(rodzaj)s")
        params["rodzaj"] = rodzaj
    address: list[str] = []
    if ulica := _filled(where.ulica):
        address.append(_street_condition(params, ulica))
    if numer_adresu := _filled(where.numer_adresu):
        address.append("lower(a.numer_porzadkowy) LIKE %(numer_adresu)s")
        params["numer_adresu"] = like_prefix(numer_adresu.lower())
    if address:
        conditions.append(f"""b.id_budynku IN (
            SELECT building.id_budynku
            FROM spacerownik.adres_punkt a
            CROSS JOIN LATERAL ({BUILDING_FOR_POINT.format(point="a.geom")}) AS building
            WHERE {" AND ".join(address)}
        )""")
    if not conditions:
        return []
    sql = f"""
        SELECT 'budynek' AS kind,
               'Budynek ' || b.id_budynku || coalesce(': ' || addresses.adresy, '') AS label,
               b.id_budynku AS id, ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat,
               parcel.id_dzialki, b.id_budynku AS id_budynku
        FROM public.budynek b
        CROSS JOIN LATERAL (SELECT ST_PointOnSurface(b.geom) AS geom) AS inside
        CROSS JOIN LATERAL (SELECT ST_Transform(inside.geom, 4326) AS geom) AS p
        LEFT JOIN LATERAL (
            SELECT d.id_dzialki FROM public.dzialka d
            WHERE ST_Intersects(d.geom, inside.geom) ORDER BY d.id_dzialki LIMIT 1
        ) AS parcel ON true
        CROSS JOIN LATERAL (
            SELECT string_agg(concat_ws(' ', a.nazwa_ulicy, a.numer_porzadkowy), ', '
                              ORDER BY a.nazwa_ulicy, a.numer_porzadkowy) AS adresy
            FROM spacerownik.adres_punkt a
            WHERE {ADDRESS_OF_BUILDING}
        ) AS addresses
        WHERE {" AND ".join(conditions)} AND b.geom IS NOT NULL
        ORDER BY b.id_budynku
        LIMIT %(limit)s
    """
    return _fetch(conn, sql, params)


def plan_objects(conn: psycopg.Connection, where: PlanFilter, limit: int = DEFAULT_LIMIT) -> list[SearchResult]:
    """Strefy (symbol, profile, zakresy parametrów) albo regulacje (rodzaj) spełniające wypełnione pola."""
    params: dict = {"limit": _clamp(limit)}
    conditions: list[str] = []
    alias = "s" if where.obiekt is PlanObject.STREFA else "r"
    if oznaczenie := _filled(where.oznaczenie):
        conditions.append(f"lower({alias}.oznaczenie) LIKE %(oznaczenie)s")
        params["oznaczenie"] = like_prefix(oznaczenie.lower())
    if where.obiekt is PlanObject.REGULACJA:
        if rodzaj := _filled(where.rodzaj):
            conditions.append("r.rodzaj = %(rodzaj)s")
            params["rodzaj"] = rodzaj
        table, label = "public.regulacja r", "'Regulacja ' || r.oznaczenie"
    else:
        conditions.extend(_zone_conditions(where, params))
        table, label = "public.strefa_planistyczna s", "'Strefa ' || s.oznaczenie"
    if not conditions:
        return []
    sql = f"""
        SELECT %(kind)s::text AS kind, {label} AS label, {alias}.lokalny_id AS id,
               ST_X(p.geom) AS lon, ST_Y(p.geom) AS lat, {alias}.symbol
        FROM {table}
        CROSS JOIN LATERAL (SELECT ST_Transform(ST_PointOnSurface({alias}.geom), 4326) AS geom) AS p
        WHERE {" AND ".join(conditions)} AND {alias}.geom IS NOT NULL
        ORDER BY length({alias}.oznaczenie), {alias}.oznaczenie
        LIMIT %(limit)s
    """
    return _fetch(conn, sql, {**params, "kind": where.obiekt.value})


def _zone_conditions(where: PlanFilter, params: dict) -> list[str]:
    conditions: list[str] = []
    if symbol := _filled(where.symbol):
        conditions.append("s.symbol = %(symbol)s")
        params["symbol"] = symbol
    for rodzaj, value in (("podstawowy", where.profil_podstawowy), ("dodatkowy", where.profil_dodatkowy)):
        if kod := _filled(value):
            conditions.append(f"""EXISTS (
                SELECT 1 FROM spacerownik.strefa_profil pr
                WHERE pr.akt_planowania_oid = s.akt_planowania_oid AND pr.strefa_lokalny_id = s.lokalny_id
                  AND pr.rodzaj = '{rodzaj}' AND pr.kod = %(profil_{rodzaj})s
            )""")
            params[f"profil_{rodzaj}"] = kod
    values = asdict(where)
    for name, column in _ZONE_RANGES:
        # Strefa bez wartości parametru nie spełnia zakresu
        if (low := values[f"{name}_od"]) is not None:
            conditions.append(f"{column} >= %({name}_od)s")
            params[f"{name}_od"] = low
        if (high := values[f"{name}_do"]) is not None:
            conditions.append(f"{column} <= %({name}_do)s")
            params[f"{name}_do"] = high
    return conditions


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))
