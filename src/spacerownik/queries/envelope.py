"""Bryła dopuszczalnej zabudowy działki: każda część działki w strefie planu ogólnego z limitem wysokości strefy.

Plan ogólny nie określa kształtu zabudowy, tylko jej górną wysokość i udziały, więc bryła to cała część działki
wyciągnięta do `maks_wysokosc_zabudowy`, a dopuszczalne pola (zabudowy, kondygnacji, minimalne biologicznie czynne)
są podawane jako liczby z parametrów strefy i pola części. Plan Częstochowy jest nieobowiązujący (dane badawcze).
"""

from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row

from spacerownik.queries import geojson
from spacerownik.queries.parcels import MIN_PART_AREA_M2


@dataclass(frozen=True)
class EnvelopePart:
    """Część działki w strefie z limitem wysokości i dopuszczalnymi polami; None, gdy strefa nie określa parametru."""

    oznaczenie: str
    symbol: str
    lokalny_id: str | None
    dane_badawcze: bool
    pole_m2: float
    wysokosc_m: float | None
    # Udział powierzchni zabudowy × pole części
    maks_pole_zabudowy_m2: float | None
    # Nadziemna intensywność zabudowy × pole części (suma pól kondygnacji nadziemnych)
    maks_powierzchnia_kondygnacji_m2: float | None
    # Minimalny udział powierzchni biologicznie czynnej × pole części
    min_pole_biologicznie_czynne_m2: float | None
    # Część działki w strefie (MultiPolygon, GeoJSON w WGS 84)
    geometry: dict | None


# ST_CollectionExtract: przecięcie na styku granic potrafi dać kolekcję z liniami, a bryła wymaga samych powierzchni
_ENVELOPE = f"""
    WITH czesci AS (
        SELECT s.oznaczenie, s.symbol, s.lokalny_id, a.dane_badawcze,
               s.maks_wysokosc_zabudowy, s.maks_udzial_powierzchni_zabudowy,
               s.maks_nadziemna_intensywnosc_zabudowy, s.min_udzial_powierzchni_biologicznie_czynnej,
               ST_Multi(ST_CollectionExtract(ST_Intersection(s.geom, d.geom), 3)) AS geom
        FROM public.dzialka d
        JOIN public.strefa_planistyczna s ON ST_Intersects(s.geom, d.geom)
        JOIN public.akt_planowania a ON a.oid = s.akt_planowania_oid
        WHERE d.id_dzialki = %(id)s
    )
    SELECT c.oznaczenie, c.symbol, c.lokalny_id, c.dane_badawcze, ST_Area(c.geom) AS pole_m2,
           c.maks_wysokosc_zabudowy::float8 AS wysokosc_m,
           c.maks_udzial_powierzchni_zabudowy::float8 / 100 * ST_Area(c.geom) AS maks_pole_zabudowy_m2,
           c.maks_nadziemna_intensywnosc_zabudowy::float8 * ST_Area(c.geom) AS maks_powierzchnia_kondygnacji_m2,
           c.min_udzial_powierzchni_biologicznie_czynnej::float8 / 100 * ST_Area(c.geom)
               AS min_pole_biologicznie_czynne_m2,
           {geojson("c.geom")} AS geometry
    FROM czesci c
    WHERE ST_Area(c.geom) >= %(min_area)s
    ORDER BY pole_m2 DESC, c.oznaczenie
"""


def parcel_envelope(conn: psycopg.Connection, id_dzialki: str) -> list[EnvelopePart] | None:
    """Części działki w strefach planu z limitem wysokości i dopuszczalnymi polami; None dla nieznanej działki."""
    if conn.execute("SELECT 1 FROM public.dzialka WHERE id_dzialki = %s", (id_dzialki,)).fetchone() is None:
        return None
    with conn.cursor(row_factory=class_row(EnvelopePart)) as cursor:
        return cursor.execute(_ENVELOPE, {"id": id_dzialki, "min_area": MIN_PART_AREA_M2}).fetchall()
