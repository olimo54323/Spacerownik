"""Import do bazy: warstwa WFS z cache, plik planu ogólnego, modele 3D budynków LoD1 albo drogi OSM, z raportem.

Warstwa WFS, modele LoD1 i sieć drogowa zastępują całe tabele docelowe; plan zastępuje tylko ten sam akt
planowania. Wiersze z mapperów płyną strumieniowo do COPY, więc w pamięci nie leży cała warstwa (drogi OSM są
budowane w pamięci, bo podział dróg na krawędzie wymaga wszystkich dróg naraz).
"""

import os
from time import perf_counter

import psycopg

from spacerownik.db.bulk import replace_plan, replace_road_network, replace_table
from spacerownik.db.tables import ADRES_PUNKT, BUDYNEK, BUDYNEK_LOD1, DZIALKA, MIEJSCOWOSC, TableSpec
from spacerownik.importers.citygml import map_buildings, read_citygml, sheet_names
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.layers import map_layer
from spacerownik.importers.osm import RoadSummary, build_road_network, read_overpass
from spacerownik.importers.plan import read_plan
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import OsmSource, WfsLayer, WfsSource, WfsTarget
from spacerownik.importers.wfs_cache import WfsCache

TABLES: dict[WfsTarget, TableSpec] = {
    WfsTarget.DZIALKA: DZIALKA,
    WfsTarget.BUDYNEK: BUDYNEK,
    WfsTarget.ADRES_PUNKT: ADRES_PUNKT,
    WfsTarget.MIEJSCOWOSC: MIEJSCOWOSC,
}


def load_wfs_layer(conn: psycopg.Connection, cache: WfsCache, source: WfsSource, layer: WfsLayer) -> ImportReport:
    """Zastępuje tabelę docelową warstwy obiektami z cache; niekompletny cache zgłasza `CacheIncompleteError`."""
    started = perf_counter()
    report = ImportReport()
    # Najpierw kontrola kompletności (read_features), dopiero potem manifest jest na pewno poprawny
    records = cache.read_features(source, layer)
    manifest = cache.read_manifest(source, layer)
    table = TABLES[layer.target]
    # Czas pobrania danych z usługi, a nie importu: ten sam cache zaimportowany ponownie daje te same wiersze
    constants = {"pobrano": manifest.created_utc} if "pobrano" in table.columns else None

    rows = map_layer(records, layer, source.axis_order, report)
    report.saved = replace_table(conn, table, rows, constants)
    report.duration_s = perf_counter() - started
    return report


def load_plan(
    conn: psycopg.Connection, path: str | os.PathLike, axis_order: AxisOrder, dane_badawcze: bool
) -> ImportReport:
    """Zapisuje akt planowania z pliku GML ze strefami i regulacjami; błąd pliku zgłasza `PlanError`."""
    started = perf_counter()
    report = ImportReport()
    plan = read_plan(read_features(path), axis_order, dane_badawcze, report)
    report.saved = replace_plan(conn, plan)
    report.duration_s = perf_counter() - started
    return report


def load_citygml(conn: psycopg.Connection, path: str | os.PathLike, axis_order: AxisOrder) -> ImportReport:
    """Zastępuje tabelę spacerownik.budynek_lod1 budynkami z pliku, katalogu arkuszy albo paczki ZIP CityGML.

    Zła ścieżka zgłasza `CityGmlError` przed zapisem.
    """
    started = perf_counter()
    report = ImportReport()
    # Generator czyta ścieżkę dopiero w COPY; sprawdzenie arkuszy teraz nie otwiera transakcji przy złej ścieżce
    sheet_names(path)
    rows = map_buildings(read_citygml(path), axis_order, report)
    report.saved = replace_table(conn, BUDYNEK_LOD1, rows)
    report.duration_s = perf_counter() - started
    return report


def load_osm_roads(
    conn: psycopg.Connection, path: str | os.PathLike, source: OsmSource
) -> tuple[ImportReport, RoadSummary]:
    """Zastępuje sieć drogową drogami z pliku Overpass; `report.saved` to liczba krawędzi.

    Błędny plik zgłasza `OsmError` przed połączeniem z bazą i przed zapisem.
    """
    started = perf_counter()
    report = ImportReport()
    network = build_road_network(read_overpass(path), source.highway, report)
    summary = replace_road_network(conn, network)
    report.saved = summary.krawedzie
    report.duration_s = perf_counter() - started
    return report, summary
