"""Kafelki wektorowe (Mapbox Vector Tile) warstw mapy generowane przez PostGIS na żądanie.

Kafelek z/x/y to kwadrat siatki Web Mercator (EPSG:3857): na poziomie z świat ma 2^z × 2^z kafelków.
`ST_TileEnvelope` daje jego granice, `ST_AsMVTGeom` przycina geometrie (z buforem, żeby obrysy na styku kafelków
się nie urywały) i przelicza je na siatkę 4096 × 4096, a `ST_AsMVT` koduje wynik z atrybutami. Obiekty są
wybierane po kopercie kafelka przeliczonej do EPSG:2180, więc zapytanie korzysta z indeksów GiST.
"""

import math
from dataclasses import dataclass
from enum import StrEnum

import psycopg

from spacerownik.queries.compliance import PRECISION

# Rozdzielczość kafelka i bufor (w jednostkach siatki) – wartości domyślne MVT
EXTENT = 4096
BUFFER = 64
MAX_ZOOM = 22


class TileLayer(StrEnum):
    DZIALKI = "dzialki"
    BUDYNKI = "budynki"
    STREFY = "strefy"
    REGULACJE = "regulacje"


@dataclass(frozen=True)
class LayerSpec:
    # Tabela z aliasem t i kolumną geometrii t.geom
    table: str
    # Atrybuty obiektów w kafelku: wyrażenia SQL z aliasami (nazwami atrybutów)
    attributes: str
    # Poniżej tego poziomu kafelek jest pusty: drobne obiekty byłyby nieczytelne, a kafelki ciężkie
    min_zoom: int
    # Dodatkowe złączenie (np. z aktem planowania po flagę dane_badawcze)
    join: str = ""


LAYERS = {
    TileLayer.DZIALKI: LayerSpec("public.dzialka", "t.id_dzialki, t.numer_dzialki", min_zoom=14),
    # Wysokość i jej źródło (lod1, domyslna) do brył 3D; budynek bez przeliczonej wysokości ma je puste.
    # Przekroczenie wysokości: wysokość budynku wobec limitu strefy planu w punkcie wewnętrznym budynku,
    # zaokrąglone jak w ocenie zgodności; puste bez strefy, bez limitu albo bez wysokości budynku
    TileLayer.BUDYNKI: LayerSpec(
        "public.budynek",
        "t.id_budynku, t.rodzaj, t.kondygnacje_nadziemne,"
        " w.wysokosc_m::float8 AS wysokosc, w.zrodlo AS zrodlo_wysokosci,"
        " s.maks_wysokosc_zabudowy::float8 AS maks_wysokosc_strefy,"
        f" round(w.wysokosc_m, {PRECISION}) > round(s.maks_wysokosc_zabudowy, {PRECISION}) AS przekroczona_wysokosc",
        min_zoom=14,
        # Punkt na granicy dwóch stref: strefa z niższym limitem (ostrzejsza ocena)
        join="LEFT JOIN spacerownik.budynek_wysokosc w ON w.id_budynku = t.id_budynku"
        " LEFT JOIN LATERAL ("
        " SELECT z.maks_wysokosc_zabudowy FROM public.strefa_planistyczna z"
        " WHERE ST_Intersects(z.geom, ST_PointOnSurface(t.geom))"
        " ORDER BY z.maks_wysokosc_zabudowy NULLS LAST, z.oznaczenie LIMIT 1"
        ") s ON true",
    ),
    TileLayer.STREFY: LayerSpec(
        "public.strefa_planistyczna",
        "t.oznaczenie, t.symbol, t.nazwa, t.maks_wysokosc_zabudowy::float8 AS maks_wysokosc_zabudowy, a.dane_badawcze",
        min_zoom=10,
        join="JOIN public.akt_planowania a ON a.oid = t.akt_planowania_oid",
    ),
    TileLayer.REGULACJE: LayerSpec(
        "public.regulacja",
        "t.rodzaj, t.oznaczenie, a.dane_badawcze",
        min_zoom=12,
        join="JOIN public.akt_planowania a ON a.oid = t.akt_planowania_oid",
    ),
}


def tile_count(z: int) -> int:
    """Liczba kafelków w wierszu (i kolumnie) siatki na poziomie z."""
    return 2**z


def tile_for(lon: float, lat: float, z: int) -> tuple[int, int]:
    """Kolumna x i wiersz y kafelka zawierającego punkt WGS 84 (schemat XYZ, y rośnie na południe)."""
    n = tile_count(z)
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tile(conn: psycopg.Connection, layer: TileLayer, z: int, x: int, y: int) -> bytes:
    """Kafelek MVT warstwy; pusty (b"") poniżej poziomu minimalnego warstwy albo bez obiektów w kafelku."""
    spec = LAYERS[layer]
    if z < spec.min_zoom:
        return b""
    query = f"""
        WITH envelope AS (SELECT ST_TileEnvelope(%(z)s, %(x)s, %(y)s) AS geom),
        features AS (
            SELECT {spec.attributes},
                   ST_AsMVTGeom(ST_Transform(t.geom, 3857), envelope.geom, {EXTENT}, {BUFFER}, true) AS geom
            FROM {spec.table} t
            {spec.join}
            CROSS JOIN envelope
            WHERE t.geom && ST_Transform(envelope.geom, 2180)
        )
        SELECT ST_AsMVT(features, %(layer)s::text, {EXTENT}, 'geom') FROM features WHERE geom IS NOT NULL
    """
    row = conn.execute(query, {"z": z, "x": x, "y": y, "layer": layer.value}).fetchone()
    return bytes(row[0]) if row and row[0] else b""
