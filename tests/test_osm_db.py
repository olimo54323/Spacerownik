"""Testy importu próbki dróg OSM do prawdziwej bazy PostGIS; zmiany są wycofywane."""

from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.initial import FileDataset, dataset_is_empty
from spacerownik.importers.load import load_osm_roads
from spacerownik.importers.osm import OsmError, RoadSummary
from spacerownik.importers.sources import OsmSource
from spacerownik.queries.status import data_status

pytestmark = pytest.mark.db

SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"
SOURCE = OsmSource(
    url="https://overpass.example.com/api/interpreter",
    area_relation=2831099,
    highway=("motorway", "primary", "tertiary", "residential", "service", "living_street"),
)


@pytest.fixture
def connection(database):
    """Połączenie z otwartą transakcją wycofywaną po teście (import działa wtedy w punkcie zapisu)."""
    with psycopg.connect(get_settings().conninfo) as conn:
        conn.execute("SELECT 1")
        yield conn
        conn.rollback()


def test_roads_replace_network_with_spatial_indexes(connection):
    report, summary = load_osm_roads(connection, SAMPLE, SOURCE)

    assert summary == RoadSummary(wezly=10, krawedzie=10, zakazy=6)
    assert (report.saved, len(report.rejected), len(report.warnings)) == (10, 1, 3)
    indexes = {
        row[0]
        for row in connection.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = 'spacerownik' AND tablename LIKE 'droga_%'"
        )
    }
    assert {"ix_droga_wezel_geom", "ix_droga_krawedz_geom", "ix_droga_krawedz_wezel_od"} <= indexes


def test_repeated_import_gives_the_same_rows(connection):
    load_osm_roads(connection, SAMPLE, SOURCE)
    load_osm_roads(connection, SAMPLE, SOURCE)

    counts = connection.execute(
        "SELECT (SELECT count(*) FROM spacerownik.droga_wezel), (SELECT count(*) FROM spacerownik.droga_krawedz),"
        " (SELECT count(*) FROM spacerownik.droga_zakaz)"
    ).fetchone()
    assert counts == (10, 10, 6)


def test_edges_connect_nodes_and_keep_attributes(connection):
    load_osm_roads(connection, SAMPLE, SOURCE)

    edge = connection.execute(
        "SELECT k.klasa, k.nazwa, k.przod, k.tyl, k.predkosc_kmh, k.zrodlo_predkosci, k.przejazd, k.dlugosc_m,"
        " ST_Equals(ST_StartPoint(k.geom), wo.geom), ST_Equals(ST_EndPoint(k.geom), wd.geom)"
        " FROM spacerownik.droga_krawedz k"
        " JOIN spacerownik.droga_wezel wo ON wo.id_wezla = k.wezel_od"
        " JOIN spacerownik.droga_wezel wd ON wd.id_wezla = k.wezel_do"
        " WHERE k.id_drogi = 105"
    ).fetchone()
    private = connection.execute("SELECT przejazd FROM spacerownik.droga_krawedz WHERE id_drogi = 103").fetchone()

    assert edge[:7] == ("residential", "Ulica Pod Prąd", False, True, 50, "klasa", True)
    assert float(edge[7]) == pytest.approx(70.3, abs=0.5)  # 0,001° długości na szerokości 50,81°
    assert edge[8:] == (True, True)
    assert private == (False,)


def test_turn_restrictions_are_saved_with_via_node_or_ways(connection):
    load_osm_roads(connection, SAMPLE, SOURCE)

    rows = connection.execute(
        "SELECT id_relacji, rodzaj, droga_od, via_wezel, via_drogi, droga_do FROM spacerownik.droga_zakaz"
        " WHERE id_relacji IN (201, 203) ORDER BY id_relacji"
    ).fetchall()

    assert rows == [(201, "no_left_turn", 101, 2, None, 102), (203, "no_u_turn", 102, None, [105], 106)]


def test_data_status_and_dataset_check_see_road_network(connection):
    load_osm_roads(connection, SAMPLE, SOURCE)

    status = data_status(connection)

    assert (status.drogi_krawedzie, status.drogi_zakazy) == (10, 6)
    assert not dataset_is_empty(connection, FileDataset.OSM)


def test_invalid_file_fails_before_changing_network(connection, tmp_path):
    load_osm_roads(connection, SAMPLE, SOURCE)
    broken = tmp_path / "drogi.json"
    broken.write_text("<html>Przerwa</html>", encoding="utf-8")

    with pytest.raises(OsmError):
        load_osm_roads(connection, broken, SOURCE)

    assert connection.execute("SELECT count(*) FROM spacerownik.droga_krawedz").fetchone() == (10,)
