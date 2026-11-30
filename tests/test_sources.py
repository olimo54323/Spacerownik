"""Testy konfiguracji źródeł danych (sources.toml)."""

from pathlib import Path

import pytest

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.sources import SourcesError, WfsTarget, load_sources

REPOSITORY_SOURCES = Path(__file__).parents[1] / "sources.toml"

# Najmniejsze poprawne źródło; testy dopisują lub podmieniają w nim pojedyncze ustawienia
MINIMAL_SOURCE = """
[[wfs]]
name = "test"
url = "https://example.com/wfs"
axis_order = "north_east"

[[wfs.layers]]
name = "dzialki"
type_name = "ns:dzialki"
target = "dzialka"
sort_by = "ID_DZIALKI"
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "sources.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _with_source_setting(setting: str) -> str:
    """MINIMAL_SOURCE z dodatkowym ustawieniem źródła (przed tabelą warstw, więc w sekcji [[wfs]])."""
    return MINIMAL_SOURCE.replace("[[wfs.layers]]", f"{setting}\n\n[[wfs.layers]]", 1)


def test_repository_sources_describe_czestochowa():
    sources = load_sources(REPOSITORY_SOURCES)

    source = sources.wfs_source("powiat-2464")
    assert source.axis_order is AxisOrder.NORTH_EAST
    assert source.page_size == 5000
    assert source.max_parallel_requests == 2
    assert [(layer.name, layer.target, layer.sort_by) for layer in source.layers] == [
        ("dzialki", WfsTarget.DZIALKA, "ID_DZIALKI"),
        ("budynki", WfsTarget.BUDYNEK, "ID_BUDYNKU"),
    ]
    assert sources.plan is not None
    assert sources.plan.axis_order is AxisOrder.NORTH_EAST


def test_repository_sources_describe_czestochowa_addresses():
    source = load_sources(REPOSITORY_SOURCES).wfs_source("emuia-2464011")

    assert source.axis_order is AxisOrder.NORTH_EAST
    assert source.srs_name == "urn:ogc:def:crs:EPSG::2180"
    assert [(layer.name, layer.target, layer.sort_by) for layer in source.layers] == [
        ("punkty_adresowe", WfsTarget.ADRES_PUNKT, "ID_IIP"),
        ("miejscowosci", WfsTarget.MIEJSCOWOSC, "ID_MIEJSCOWOSCI"),
    ]
    assert source.layer("punkty_adresowe").local_type_name == "punkty_adresowe"


def test_minimal_source_gets_defaults(tmp_path):
    source = load_sources(_write(tmp_path, MINIMAL_SOURCE)).wfs_source("test")

    assert source.version == "2.0.0"
    assert source.srs_name == "urn:ogc:def:crs:EPSG::2180"
    assert source.page_size == 1000
    assert source.max_parallel_requests == 2
    assert source.namespaces is None


def test_layer_local_type_name_drops_prefix(tmp_path):
    layer = load_sources(_write(tmp_path, MINIMAL_SOURCE)).wfs_source("test").layer("dzialki")

    assert layer.local_type_name == "dzialki"


def test_plan_section_is_optional(tmp_path):
    assert load_sources(_write(tmp_path, MINIMAL_SOURCE)).plan is None


def test_repository_sources_describe_citygml_with_east_north_axes():
    sources = load_sources(REPOSITORY_SOURCES)

    assert sources.citygml is not None
    assert sources.citygml.axis_order is AxisOrder.EAST_NORTH
    assert sources.citygml.url == "https://opendata.geoportal.gov.pl/InneDane/Budynki3D/LOD1/2024/24/2464.zip"
    assert sources.citygml.file_name == "2464.zip"


@pytest.mark.parametrize("url", ["ftp://example.com/2464.zip", "https://example.com/2464.gml", "2464.zip"])
def test_citygml_url_must_be_http_address_of_zip_package(tmp_path, url):
    text = MINIMAL_SOURCE + f'\n[citygml]\naxis_order = "east_north"\nurl = "{url}"\n'

    with pytest.raises(SourcesError, match="url"):
        load_sources(_write(tmp_path, text))


def test_citygml_url_is_optional(tmp_path):
    text = MINIMAL_SOURCE + '\n[citygml]\naxis_order = "east_north"\n'

    citygml = load_sources(_write(tmp_path, text)).citygml

    assert (citygml.url, citygml.file_name) == (None, None)


def test_citygml_section_is_optional_and_requires_axis_order(tmp_path):
    assert load_sources(_write(tmp_path, MINIMAL_SOURCE)).citygml is None
    with pytest.raises(SourcesError, match="axis_order"):
        load_sources(_write(tmp_path, MINIMAL_SOURCE + "\n[citygml]\n"))


def test_repository_sources_describe_osm_roads_of_czestochowa_municipality():
    osm = load_sources(REPOSITORY_SOURCES).osm

    assert osm is not None
    # Jeden serwer Overpass i gmina miejska (admin_level=7), nie powiat
    assert osm.url == "https://overpass-api.de/api/interpreter"
    assert osm.area_relation == 2831099
    assert osm.highway == (
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "unclassified",
        "residential",
        "service",
        "living_street",
    )
    assert (osm.file_name, osm.timeout_s) == ("drogi.json", 300)


OSM_SECTION = '\n[osm]\nurl = "https://example.com/api/interpreter"\narea_relation = 1\nhighway = ["primary"]\n'


def test_osm_section_is_optional_and_gets_defaults(tmp_path):
    assert load_sources(_write(tmp_path, MINIMAL_SOURCE)).osm is None

    osm = load_sources(_write(tmp_path, MINIMAL_SOURCE + OSM_SECTION)).osm

    assert (osm.file_name, osm.timeout_s) == ("drogi.json", 300)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("area_relation = 1", "area_relation = 0"), "area_relation"),
        (('highway = ["primary"]', "highway = []"), "highway"),
        # Nazwa klasy trafia do wyrażenia regularnego zapytania: tylko bezpieczne znaki
        (('highway = ["primary"]', 'highway = ["primary)|(.*"]'), "highway"),
        (('url = "https://example.com/api/interpreter"', 'url = "overpass"'), "url"),
        (("highway", 'file_name = "../drogi.json"\nhighway'), "file_name"),
        (("highway", 'file_name = "drogi.xml"\nhighway'), "file_name"),
    ],
)
def test_invalid_osm_setting_is_reported_with_field_name(tmp_path, change, message):
    text = MINIMAL_SOURCE + OSM_SECTION.replace(*change)

    with pytest.raises(SourcesError, match=message):
        load_sources(_write(tmp_path, text))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # Kolejność osi musi być zadeklarowana
        (('axis_order = "north_east"\n', ""), "axis_order"),
        (('axis_order = "north_east"', 'axis_order = "northeast"'), "axis_order"),
        # Literówka w kluczu nie jest cicho pomijana
        (('url = "https', 'pagesize = 10\nurl = "https'), "pagesize"),
        (('url = "https://example.com/wfs"', 'url = "ftp://example.com/wfs"'), "url"),
        (('sort_by = "ID_DZIALKI"\n', ""), "sort_by"),
        (('target = "dzialka"', 'target = "strefa"'), "target"),
        # Nazwy są katalogami cache: bez ukośników i wyjścia poza katalog
        (('name = "dzialki"', 'name = "../dzialki"'), "name"),
    ],
)
def test_invalid_setting_is_reported_with_field_name(tmp_path, change, message):
    old, new = change
    path = _write(tmp_path, MINIMAL_SOURCE.replace(old, new, 1))

    with pytest.raises(SourcesError, match=message):
        load_sources(path)


def test_page_size_must_be_positive(tmp_path):
    path = _write(tmp_path, _with_source_setting("page_size = 0"))

    with pytest.raises(SourcesError, match="page_size"):
        load_sources(path)


def test_unknown_srs_name_is_rejected_on_load(tmp_path):
    path = _write(tmp_path, _with_source_setting('srs_name = "urn:ogc:def:crs:OGC:1.3:CRS84"'))

    with pytest.raises(SourcesError, match="Nierozpoznany zapis"):
        load_sources(path)


def test_duplicate_layer_names_are_rejected(tmp_path):
    layer = MINIMAL_SOURCE[MINIMAL_SOURCE.index("[[wfs.layers]]") :]
    path = _write(tmp_path, MINIMAL_SOURCE + layer)

    with pytest.raises(SourcesError, match="Powtórzone nazwy.*dzialki"):
        load_sources(path)


def test_duplicate_source_names_are_rejected(tmp_path):
    path = _write(tmp_path, MINIMAL_SOURCE + MINIMAL_SOURCE)

    with pytest.raises(SourcesError, match="Powtórzone nazwy.*test"):
        load_sources(path)


def test_unknown_source_and_layer_list_available_names(tmp_path):
    sources = load_sources(_write(tmp_path, MINIMAL_SOURCE))

    with pytest.raises(SourcesError, match="dostępne: test"):
        sources.wfs_source("inne")
    with pytest.raises(SourcesError, match="dostępne: dzialki"):
        sources.wfs_source("test").layer("budynki")


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(SourcesError, match="Brak pliku źródeł"):
        load_sources(tmp_path / "brak.toml")


def test_invalid_toml_is_reported(tmp_path):
    with pytest.raises(SourcesError, match="nie jest poprawnym plikiem TOML"):
        load_sources(_write(tmp_path, "[[wfs]\nname = "))
