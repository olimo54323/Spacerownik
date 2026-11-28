"""Testy wysokości budynków EGiB z brył LoD1 na prawdziwej bazie PostGIS; zmiany są wycofywane.

Próbki: budynki EGiB z tests/data/wfs_budynki.gml (rodzaje m, g, i) i bryły z tests/data/citygml_lod1.gml:
bryła A ma obrys budynku …1_BUD, bryła B zachodzi na pierwszą część …2_BUD (24 m² z 72 m² budynku i 36 m² bryły),
a …3_BUD nie ma bryły.
"""

from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.db.bulk import replace_table
from spacerownik.db.heights import DEFAULT_HEIGHT_M, refresh_building_heights
from spacerownik.db.tables import BUDYNEK
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.layers import map_layer
from spacerownik.importers.load import load_citygml
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import WfsLayer, WfsTarget

pytestmark = pytest.mark.db

DATA = Path(__file__).parent / "data"
BUDYNKI = WfsLayer(name="budynki", type_name="gmgml:budynki", target=WfsTarget.BUDYNEK, sort_by="ID_BUDYNKU")


@pytest.fixture
def connection(database):
    """Połączenie z otwartą transakcją wycofywaną po teście (import i przeliczenie działają w punktach zapisu)."""
    with psycopg.connect(get_settings().conninfo) as conn:
        conn.execute("SELECT 1")
        yield conn
        conn.rollback()


@pytest.fixture
def buildings(connection):
    """Tabela budynek zastąpiona budynkami EGiB z próbki."""
    rows = map_layer(read_features(DATA / "wfs_budynki.gml"), BUDYNKI, AxisOrder.NORTH_EAST, ImportReport())
    replace_table(connection, BUDYNEK, rows)


def _heights(conn: psycopg.Connection) -> dict[str, tuple]:
    rows = conn.execute(
        "SELECT id_budynku, wysokosc_m, zrodlo, id_lod1, pokrycie FROM spacerownik.budynek_wysokosc"
    ).fetchall()
    return {row[0]: row[1:] for row in rows}


def test_buildings_get_height_of_best_matching_solid_or_median_of_matched(connection, buildings):
    load_citygml(connection, DATA / "citygml_lod1.gml", AxisOrder.EAST_NORTH)

    summary = refresh_building_heights(connection)

    heights = _heights(connection)
    assert (summary.lod1, summary.domyslna) == (2, 1)
    assert heights["246401_1.9999.1_BUD"] == (
        Decimal("6.50"),
        "lod1",
        "ID-2464-0000000A-0000-0000-0000-00000000000A",
        Decimal("1.0000"),
    )
    # Część wspólna to tylko 1/3 budynku, ale 2/3 bryły: bryła daje wysokość
    assert heights["246401_1.9999.2_BUD"] == (
        Decimal("3.20"),
        "lod1",
        "ID-2464-0000000B-0000-0000-0000-00000000000B",
        Decimal("0.3333"),
    )
    # Rodzaju "i" nie ma wśród dopasowanych: mediana wszystkich dopasowanych (6,5 i 3,2 m)
    assert heights["246401_1.9999.3_BUD"] == (Decimal("4.85"), "domyslna", None, None)


def test_default_height_is_median_of_matched_buildings_of_the_same_kind(connection, buildings):
    load_citygml(connection, DATA / "citygml_lod1.gml", AxisOrder.EAST_NORTH)
    # Budynek 3 tego samego rodzaju co budynek 1 (m): bierze jego wysokość, a nie medianę wszystkich
    connection.execute("UPDATE public.budynek SET rodzaj = 'm' WHERE id_budynku = '246401_1.9999.3_BUD'")

    refresh_building_heights(connection)

    assert _heights(connection)["246401_1.9999.3_BUD"][:2] == (Decimal("6.50"), "domyslna")


def test_without_lod1_every_building_gets_constant_default_height(connection, buildings):
    connection.execute("TRUNCATE TABLE spacerownik.budynek_lod1")

    summary = refresh_building_heights(connection)

    heights = _heights(connection)
    assert (summary.lod1, summary.domyslna) == (0, 3)
    assert {row[:2] for row in heights.values()} == {(Decimal("3.00"), "domyslna")}
    assert DEFAULT_HEIGHT_M == 3.0


def test_small_overlap_of_building_and_solid_is_not_a_match(connection, buildings):
    load_citygml(connection, DATA / "citygml_lod1.gml", AxisOrder.EAST_NORTH)
    # Bryła B przesunięta tak, że zachodzi na budynek …2_BUD tylko pasem 1 m (6 m²): poniżej połowy obu pól
    connection.execute(
        "UPDATE spacerownik.budynek_lod1 SET geom = ST_Translate(geom, 3, 0) WHERE id_lod1 LIKE '%-00000000000B'"
    )

    refresh_building_heights(connection)

    assert _heights(connection)["246401_1.9999.2_BUD"][1] == "domyslna"


def test_repeated_refresh_gives_the_same_heights(connection, buildings):
    load_citygml(connection, DATA / "citygml_lod1.gml", AxisOrder.EAST_NORTH)
    refresh_building_heights(connection)
    first = _heights(connection)

    refresh_building_heights(connection)

    assert _heights(connection) == first
