"""Test łańcucha danych na syntetycznych próbkach w strukturze prawdziwych źródeł (tests/data).

Plik GML → czytnik obiektów → parser geometrii → przeliczenie do EPSG:2180 i naprawa → zapis do PostGIS.
Kolejność osi zadeklarowana dla źródeł jest taka, jak ustalono w rozpoznaniu źródeł (E0).
"""

from collections import Counter
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.geometry import GeometryStatus, map_geometry, map_record_point
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.sources import load_sources

DATA = Path(__file__).parent / "data"

# Deklaracje kolejności osi źródeł (sprawdzone na prawdziwych danych w E0)
EGIB_AXIS_ORDER = AxisOrder.NORTH_EAST
PLAN_AXIS_ORDER = AxisOrder.NORTH_EAST

# Zakres współrzędnych działek i budynków Częstochowy w EPSG:2180 (wschód, północ)
CZESTOCHOWA_BOUNDS = (500_000, 318_000, 516_500, 335_500)


def _in_czestochowa(geometry) -> bool:
    min_east, min_north, max_east, max_north = geometry.bounds
    return (
        CZESTOCHOWA_BOUNDS[0] < min_east <= max_east < CZESTOCHOWA_BOUNDS[2]
        and CZESTOCHOWA_BOUNDS[1] < min_north <= max_north < CZESTOCHOWA_BOUNDS[3]
    )


def _parcels():
    return list(read_features(DATA / "wfs_dzialki.gml"))


def _plan():
    return list(read_features(DATA / "plan_ogolny.gml"))


def test_egib_parcels_are_read_mapped_and_repaired():
    records = _parcels()
    mapped = [map_geometry(record.geometry("geom"), EGIB_AXIS_ORDER) for record in records]

    assert [record.value("ID_DZIALKI") for record in records] == [
        "246401_1.9999.1",
        "246401_1.9999.2/1",
        "246401_1.9999.3",
    ]
    assert [result.status for result in mapped] == [
        GeometryStatus.VALID,
        GeometryStatus.VALID,
        GeometryStatus.REPAIRED,  # działka 3 ma przecinającą się granicę
    ]
    assert all(_in_czestochowa(result.geometry) for result in mapped)
    assert mapped[0].geometry.area == pytest.approx(400.0)
    assert mapped[1].geometry.area == pytest.approx(800.0)  # 30 × 30 m minus otwór 10 × 10 m


def test_egib_buildings_are_read_and_mapped():
    records = list(read_features(DATA / "wfs_budynki.gml"))
    mapped = [map_geometry(record.geometry("geom"), EGIB_AXIS_ORDER) for record in records]

    assert [record.value("RODZAJ") for record in records] == ["m", "g", "i"]
    assert all(result.status is GeometryStatus.VALID for result in mapped)
    assert len(mapped[1].geometry.geoms) == 2  # MultiSurface z dwiema częściami
    assert all(_in_czestochowa(result.geometry) for result in mapped)


def test_plan_objects_are_read_with_zone_parameters():
    records = _plan()
    zones = [record for record in records if record.type_name == "StrefaPlanistyczna"]

    assert Counter(record.type_name for record in records) == {
        "AktPlanowaniaPrzestrzennego": 1,
        "DokumentFormalny": 1,
        "StrefaPlanistyczna": 2,
        "ObszarUzupelnieniaZabudowy": 1,
    }
    assert [zone.value("oznaczenie") for zone in zones] == ["1SU", "1SK"]
    assert zones[0].find("nazwa").href.endswith("/strefaUslugowa")
    assert zones[0].value("maksWysokoscZabudowy") == "24.0"
    assert zones[1].value("maksWysokoscZabudowy") is None


def test_plan_geometries_are_converted_from_epsg2177():
    records = _plan()
    zone = next(record for record in records if record.type_name == "StrefaPlanistyczna")
    act = next(record for record in records if record.type_name == "AktPlanowaniaPrzestrzennego")

    zone_geometry = map_geometry(zone.geometry("geometria"), PLAN_AXIS_ORDER).geometry
    act_geometry = map_geometry(act.geometry("zasiegPrzestrzenny"), PLAN_AXIS_ORDER).geometry

    assert _in_czestochowa(zone_geometry)
    # Kwadrat 100 × 100 m; różnica skali PL-2000 i PL-1992 zmienia pole o ułamki procenta
    assert zone_geometry.area == pytest.approx(10_000.0, rel=0.002)
    assert act_geometry.contains(zone_geometry)


def test_address_points_lie_in_czestochowa_and_inside_their_building():
    # Kolejność osi EMUiA brana z sources.toml: test sprawdza deklarację, z której korzysta import
    axis_order = load_sources(Path(__file__).parents[1] / "sources.toml").wfs_source("emuia-2464011").axis_order
    records = list(read_features(DATA / "wfs_punkty_adresowe.gml"))
    points = [map_record_point(record, "geom_spa", axis_order).geometry for record in records]
    building = map_geometry(next(read_features(DATA / "wfs_budynki.gml")).geometry("geom"), EGIB_AXIS_ORDER).geometry

    assert all(_in_czestochowa(point) for point in points)
    # Punkt 1 próbki leży w obrysie budynku 1 – adres i budynek z dwóch usług trafiają w to samo miejsce
    assert building.contains(points[0])


def test_citygml_buildings_lie_in_czestochowa_with_declared_axis_order():
    # Kolejność osi CityGML brana z sources.toml: plik GUGiK ma URN, a mimo to najpierw wschód
    axis_order = load_sources(Path(__file__).parents[1] / "sources.toml").citygml.axis_order
    records = list(read_features(DATA / "citygml_lod1.gml"))

    declared = [map_geometry(record.geometry("lod1Solid"), axis_order).geometry for record in records]
    swapped = map_geometry(records[0].geometry("lod1Solid"), AxisOrder.NORTH_EAST).geometry

    assert len(declared) == 4
    assert all(_in_czestochowa(geometry) for geometry in declared)
    assert not _in_czestochowa(swapped)


def test_swapped_axis_order_puts_parcels_outside_czestochowa():
    # Dowód decyzji z E0: z odwrotnie zadeklarowaną kolejnością osi geometria trafia poza miasto
    record = _parcels()[0]

    mapped = map_geometry(record.geometry("geom"), AxisOrder.EAST_NORTH)

    assert not _in_czestochowa(mapped.geometry)


@pytest.mark.db
def test_sample_geometries_round_trip_through_postgis(database):
    parcels = [
        (record.value("ID_DZIALKI"), map_geometry(record.geometry("geom"), EGIB_AXIS_ORDER).geometry)
        for record in _parcels()
    ]
    plan = _plan()
    act = next(record for record in plan if record.type_name == "AktPlanowaniaPrzestrzennego")
    zones = [record for record in plan if record.type_name == "StrefaPlanistyczna"]

    with psycopg.connect(get_settings().conninfo) as conn:
        for id_dzialki, geometry in parcels:
            conn.execute(
                "INSERT INTO dzialka (id_dzialki, geom) VALUES (%s, ST_GeomFromWKB(%s, 2180))",
                (id_dzialki, geometry.wkb),
            )
        act_oid = conn.execute(
            "INSERT INTO akt_planowania (przestrzen_nazw, lokalny_id, tytul, dane_badawcze, zasieg)"
            " VALUES (%s, %s, %s, true, ST_GeomFromWKB(%s, 2180)) RETURNING oid",
            (
                act.value("przestrzenNazw"),
                act.value("lokalnyId"),
                act.value("tytul"),
                map_geometry(act.geometry("zasiegPrzestrzenny"), PLAN_AXIS_ORDER).geometry.wkb,
            ),
        ).fetchone()[0]
        for zone in zones:
            conn.execute(
                "INSERT INTO strefa_planistyczna (akt_planowania_oid, oznaczenie, lokalny_id, symbol, nazwa, geom)"
                " VALUES (%s, %s, %s, %s, %s, ST_GeomFromWKB(%s, 2180))",
                (
                    act_oid,
                    zone.value("oznaczenie"),
                    zone.value("lokalnyId"),
                    zone.value("symbol"),
                    zone.find("nazwa").href.rsplit("/", 1)[-1],
                    map_geometry(zone.geometry("geometria"), PLAN_AXIS_ORDER).geometry.wkb,
                ),
            )

        parcel_rows = conn.execute(
            "SELECT id_dzialki, ST_IsValid(geom), ST_SRID(geom), ST_Area(geom) FROM dzialka"
            " WHERE id_dzialki = ANY(%s) ORDER BY id_dzialki",
            ([id_dzialki for id_dzialki, _ in parcels],),
        ).fetchall()
        # Pierwsze zapytanie przestrzenne na danych z próbek: strefy leżące w zasięgu aktu planowania
        zones_within_act = conn.execute(
            "SELECT count(*) FROM strefa_planistyczna s JOIN akt_planowania a ON a.oid = s.akt_planowania_oid"
            " WHERE a.oid = %s AND ST_Within(s.geom, a.zasieg)",
            (act_oid,),
        ).fetchone()[0]
        conn.rollback()

    expected_areas = {id_dzialki: geometry.area for id_dzialki, geometry in parcels}
    assert len(parcel_rows) == 3
    for id_dzialki, is_valid, srid, area in parcel_rows:
        assert is_valid
        assert srid == 2180
        assert area == pytest.approx(expected_areas[id_dzialki])
    assert zones_within_act == 2
