"""Testy odczytu układu z srsName i przeliczenia do EPSG:2180."""

import pytest

from spacerownik.importers.crs import AxisOrder, parse_srs_name, to_epsg2180


@pytest.mark.parametrize(
    ("srs_name", "expected"),
    [
        ("urn:ogc:def:crs:EPSG::2180", 2180),  # WFS EGiB
        ("urn:ogc:def:crs:EPSG:6.9:2180", 2180),  # URN z wersją rejestru
        ("http://www.opengis.net/def/crs/EPSG/0/2177", 2177),  # plan ogólny
        ("https://www.opengis.net/def/crs/EPSG/0/4326", 4326),
        ("EPSG:2180", 2180),
        ("http://www.opengis.net/gml/srs/epsg.xml#2180", 2180),
        ("urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651", 2180),  # CityGML LoD1: PL-1992 + PL-EVRF2007-NH
        ("urn:ogc:def:crs,crs:EPSG::2180,crs:PL-KRON86-NH", 2180),  # CityGML LoD2: PL-1992 + Kronsztadt 86
    ],
)
def test_parse_srs_name_reads_epsg_code(srs_name, expected):
    assert parse_srs_name(srs_name) == expected


def test_parse_srs_name_rejects_unknown_form():
    with pytest.raises(ValueError, match="CRS84"):
        parse_srs_name("urn:ogc:def:crs:OGC:1.3:CRS84")


def test_epsg2180_east_north_is_unchanged():
    assert to_epsg2180(505590.22, 327906.34, 2180, AxisOrder.EAST_NORTH) == (505590.22, 327906.34)


def test_epsg2180_north_east_swaps_axes():
    # Kolejność jak w odpowiedzi WFS EGiB: najpierw północ
    assert to_epsg2180(327906.34, 505590.22, 2180, AxisOrder.NORTH_EAST) == (505590.22, 327906.34)


def test_point_on_central_meridian_has_false_easting():
    # Południk 19° to południk osiowy PL-1992, a jego współrzędna wschodnia z definicji wynosi 500 000 m
    east, _ = to_epsg2180(19.0, 52.0, 4326, AxisOrder.EAST_NORTH)

    assert east == pytest.approx(500_000.0, abs=0.001)


def test_plan_point_in_epsg2177_lands_in_czestochowa():
    # Pierwszy punkt geometrii z pliku planu ogólnego (EPSG:2177, kolejność północ, wschód)
    east, north = to_epsg2180(5636280.39, 6579472.64, 2177, AxisOrder.NORTH_EAST)

    # Zakres współrzędnych działek i budynków Częstochowy z WFS EGiB (rozpoznanie E0)
    assert 500_000 < east < 516_500
    assert 318_000 < north < 335_500
