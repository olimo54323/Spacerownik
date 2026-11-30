"""Testy wiersza poleceń importu bez sieci i bez bazy (atrapa usługi WFS, podmienione połączenie i zapis)."""

import io
import zipfile
from contextlib import nullcontext
from pathlib import Path

import httpx2
import psycopg
import pytest

from spacerownik.db.heights import HeightSummary
from spacerownik.importers import cli
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.osm import RoadSummary
from spacerownik.importers.report import ImportReport

ROOT = Path(__file__).parents[1]
PLAN = Path(__file__).parent / "data" / "plan_ogolny.gml"

SOURCES = """
[[wfs]]
name = "test"
url = "https://example.com/wfs"
axis_order = "north_east"
page_size = 2

[[wfs.layers]]
name = "dzialki"
type_name = "ns:dzialki"
target = "dzialka"
sort_by = "ID_DZIALKI"

[[wfs.layers]]
name = "budynki"
type_name = "ns:budynki"
target = "budynek"
sort_by = "ID_BUDYNKU"
"""
EXCEPTION_REPORT = (
    b'<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">'
    b'<ows:Exception exceptionCode="InvalidParameterValue">'
    b"<ows:ExceptionText>Nieznany typ ns:dzialki</ows:ExceptionText>"
    b"</ows:Exception></ows:ExceptionReport>"
)


def _service(request: httpx2.Request) -> httpx2.Response:
    """Atrapa usługi: 5 obiektów warstwy z żądania, stronicowanych według STARTINDEX i COUNT."""
    type_name = request.url.params["TYPENAMES"].partition(":")[2]
    start, count = int(request.url.params["STARTINDEX"]), int(request.url.params["COUNT"])
    ids = [str(number) for number in range(1, 6)][start : start + count]
    members = "".join(f'<wfs:member><ns:{type_name} gml:id="o{id_}"/></wfs:member>' for id_ in ids)
    content = (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"'
        f' xmlns:ns="http://example.com/ns" numberMatched="5" numberReturned="{len(ids)}">{members}'
        "</wfs:FeatureCollection>"
    )
    return httpx2.Response(200, content=content.encode())


def _client_factory(handler=_service):
    return lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(handler))


def _no_database():
    pytest.fail("Komenda nie powinna łączyć się z bazą.")


def _fake_database():
    return nullcontext(object())


@pytest.fixture(autouse=True)
def heights(monkeypatch) -> list:
    """Przeliczenie wysokości budynków podmienione: komendy z atrapą połączenia nie dotykają bazy."""
    calls = []

    def fake_refresh(conn):
        calls.append(conn)
        return HeightSummary(lod1=2, domyslna=1, duration_s=0.0)

    monkeypatch.setattr(cli, "refresh_building_heights", fake_refresh)
    return calls


@pytest.fixture
def options(tmp_path) -> list[str]:
    """Opcje wspólne komend WFS: plik źródeł z atrapą usługi i katalog cache w katalogu tymczasowym."""
    sources = tmp_path / "sources.toml"
    sources.write_text(SOURCES, encoding="utf-8")
    return ["--sources", str(sources), "--cache-dir", str(tmp_path / "cache")]


def _download(options: list[str], *extra: str) -> int:
    return cli.main(["download", "test", *options, *extra], http_client_factory=_client_factory())


def _report(rejected: int = 0, warnings: int = 0) -> ImportReport:
    report = ImportReport(read=5, saved=5 - rejected)
    for number in range(rejected):
        report.reject("dzialki", f"d{number}", "Brak pola ID_DZIALKI.")
    for number in range(warnings):
        report.warn("dzialki", f"w{number}", "Geometria naprawiona: Self-intersection")
    return report


def test_sources_lists_configured_sources_and_layers(capsys):
    assert cli.main(["sources", "--sources", str(ROOT / "sources.toml")]) == 0

    out = capsys.readouterr().out
    assert "powiat-2464: Powiat 2464" in out
    assert "  dzialki -> dzialka (Działki)" in out
    assert "  punkty_adresowe -> adres_punkt (Punkty adresowe)" in out
    assert "plan: kolejność osi north_east" in out
    assert "citygml: kolejność osi east_north" in out


def test_missing_sources_file_is_reported_without_traceback(tmp_path, capsys):
    assert cli.main(["sources", "--sources", str(tmp_path / "brak.toml")]) == 1

    err = capsys.readouterr().err
    assert err.startswith("Błąd: Brak pliku źródeł")
    assert "Traceback" not in err


def test_unknown_source_and_layer_are_errors(options, capsys):
    assert cli.main(["download", "inne", *options], http_client_factory=_client_factory()) == 1
    assert "Brak źródła WFS inne; dostępne: test." in capsys.readouterr().err

    assert _download(options, "--layer", "drogi") == 1
    assert "nie ma warstwy drogi; dostępne: dzialki, budynki." in capsys.readouterr().err


def test_download_saves_selected_layer_to_cache_with_progress(options, tmp_path, capsys):
    assert _download(options, "--layer", "dzialki") == 0

    captured = capsys.readouterr()
    assert "test/dzialki: 5 obiektów, 3 stron w" in captured.out
    assert "test/dzialki: strony 3/3\n" in captured.err
    assert sorted(path.name for path in (tmp_path / "cache" / "test" / "dzialki").iterdir()) == [
        "manifest.json",
        "page_00000.gml",
        "page_00001.gml",
        "page_00002.gml",
    ]
    assert not (tmp_path / "cache" / "test" / "budynki").exists()


def test_service_exception_ends_download_with_message(options, capsys):
    factory = _client_factory(lambda request: httpx2.Response(200, content=EXCEPTION_REPORT))

    assert cli.main(["download", "test", *options], http_client_factory=factory) == 1

    assert "Błąd: Usługa zgłosiła błąd:" in capsys.readouterr().err


def test_load_checks_cache_of_all_layers_before_connecting(options, capsys):
    assert _download(options, "--layer", "dzialki") == 0

    # Działki są w cache, budynków brak: import nie zaczyna się wcale
    assert cli.main(["load", "test", *options], connect=_no_database) == 1

    assert "Brak warstwy test/budynki w cache; najpierw ją pobierz." in capsys.readouterr().err


def test_load_prints_report_of_each_layer(options, monkeypatch, capsys):
    assert _download(options) == 0
    loaded = []

    def fake_load(conn, cache, source, layer):
        loaded.append(layer.name)
        return _report(rejected=1)

    monkeypatch.setattr(cli, "load_wfs_layer", fake_load)
    capsys.readouterr()

    assert cli.main(["load", "test", *options], connect=_fake_database) == 0

    out = capsys.readouterr().out
    assert loaded == ["dzialki", "budynki"]
    assert "test/dzialki: odczytane 5, zapisane 4, odrzucone 1" in out
    assert "test/budynki: odczytane 5" in out
    assert "  odrzucony dzialki d0: Brak pola ID_DZIALKI." in out


def test_details_limits_listed_warnings(options, monkeypatch, capsys):
    assert _download(options, "--layer", "dzialki") == 0
    monkeypatch.setattr(cli, "load_wfs_layer", lambda *args: _report(warnings=3))
    capsys.readouterr()

    assert cli.main(["load", "test", *options, "--layer", "dzialki", "--details", "1"], connect=_fake_database) == 0

    out = capsys.readouterr().out
    assert out.count("  uwaga dzialki") == 1
    assert "  ... i 2 kolejnych (więcej: --details)" in out


def test_negative_details_is_an_argument_error(options):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["load", "test", *options, "--details", "-1"])

    assert exit_info.value.code == 2


def test_database_error_is_reported_with_message(options, capsys):
    assert _download(options, "--layer", "dzialki") == 0

    def unavailable():
        raise psycopg.OperationalError("connection failed")

    assert cli.main(["load", "test", *options, "--layer", "dzialki"], connect=unavailable) == 1

    assert "Błąd: connection failed" in capsys.readouterr().err


@pytest.mark.parametrize(("flag", "dane_badawcze"), [([], False), (["--dane-badawcze"], True)])
def test_plan_uses_axis_order_from_sources_and_research_flag(monkeypatch, capsys, flag, dane_badawcze):
    calls = []

    def fake_load_plan(conn, path, axis_order, research):
        calls.append((path, axis_order, research))
        return _report()

    monkeypatch.setattr(cli, "load_plan", fake_load_plan)

    arguments = ["plan", str(PLAN), "--sources", str(ROOT / "sources.toml"), *flag]
    assert cli.main(arguments, connect=_fake_database) == 0

    assert calls == [(PLAN, AxisOrder.NORTH_EAST, dane_badawcze)]
    assert "plan plan_ogolny.gml: odczytane 5" in capsys.readouterr().out


def test_plan_file_missing_is_an_error(tmp_path, capsys):
    arguments = ["plan", str(tmp_path / "brak.gml"), "--sources", str(ROOT / "sources.toml")]

    assert cli.main(arguments, connect=_no_database) == 1

    assert "Brak pliku planu:" in capsys.readouterr().err


def test_plan_requires_plan_section_in_sources(options, capsys):
    assert cli.main(["plan", str(PLAN), "--sources", options[1]], connect=_no_database) == 1

    assert "Brak sekcji [plan]" in capsys.readouterr().err


def test_command_is_required():
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])

    assert exit_info.value.code == 2


CITYGML = Path(__file__).parent / "data" / "citygml_lod1.gml"


def test_citygml_uses_axis_order_from_sources_and_prints_report(monkeypatch, capsys):
    calls = []

    def fake_load_citygml(conn, path, axis_order):
        calls.append((path, axis_order))
        return _report()

    monkeypatch.setattr(cli, "load_citygml", fake_load_citygml)

    assert cli.main(["citygml", str(CITYGML), "--sources", str(ROOT / "sources.toml")], connect=_fake_database) == 0

    assert calls == [(CITYGML, AxisOrder.EAST_NORTH)]
    assert "citygml citygml_lod1.gml (arkuszy: 1): odczytane 5" in capsys.readouterr().out


def test_citygml_path_without_sheets_is_an_error_before_connecting(tmp_path, capsys):
    arguments = ["citygml", str(tmp_path / "brak.zip"), "--sources", str(ROOT / "sources.toml")]

    assert cli.main(arguments, connect=_no_database) == 1

    assert "Brak pliku ani katalogu CityGML" in capsys.readouterr().err


def test_citygml_requires_citygml_section_in_sources(options, capsys):
    assert cli.main(["citygml", str(CITYGML), "--sources", options[1]], connect=_no_database) == 1

    assert "Brak sekcji [citygml]" in capsys.readouterr().err


def _package_service(request: httpx2.Request) -> httpx2.Response:
    """Atrapa opendata GUGiK: paczka ZIP z próbką LoD1 jako jedynym arkuszem."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.write(CITYGML, "2464/2464_M-34-39-a.gml")
    return httpx2.Response(200, content=buffer.getvalue())


def test_citygml_download_saves_package_from_sources_url(tmp_path, capsys):
    arguments = ["citygml-download", "--sources", str(ROOT / "sources.toml"), "--dir", str(tmp_path)]

    assert cli.main(arguments, http_client_factory=_client_factory(_package_service)) == 0
    assert cli.main(arguments, http_client_factory=_client_factory(_no_request)) == 0

    out = capsys.readouterr().out
    assert f"citygml: paczka pobrana: {tmp_path / '2464.zip'}" in out
    assert "arkuszy: 1" in out
    assert "citygml: paczka już pobrana (od nowa: --refresh)" in out


def _no_request(request: httpx2.Request) -> httpx2.Response:
    pytest.fail("Istniejąca paczka nie powinna być pobierana ponownie.")


def test_citygml_without_path_imports_downloaded_package(tmp_path, monkeypatch, capsys):
    package = tmp_path / "2464.zip"
    package.write_bytes(_package_service(None).content)
    calls = []

    def fake_load_citygml(conn, path, axis_order):
        calls.append(path)
        return _report()

    monkeypatch.setattr(cli, "load_citygml", fake_load_citygml)

    arguments = ["citygml", "--sources", str(ROOT / "sources.toml"), "--dir", str(tmp_path)]
    assert cli.main(arguments, connect=_fake_database) == 0

    assert calls == [package]
    assert "citygml 2464.zip (arkuszy: 1): odczytane 5" in capsys.readouterr().out


def test_citygml_without_path_and_without_download_is_an_error(tmp_path, capsys):
    arguments = ["citygml", "--sources", str(ROOT / "sources.toml"), "--dir", str(tmp_path)]

    assert cli.main(arguments, connect=_no_database) == 1

    assert "Brak pliku ani katalogu CityGML" in capsys.readouterr().err


HEIGHTS_LINE = "wysokości budynków: z LoD1 2, domyślne 1; czas 0.0 s"


def test_load_of_buildings_refreshes_heights_but_load_of_parcels_does_not(options, monkeypatch, heights, capsys):
    assert _download(options) == 0
    monkeypatch.setattr(cli, "load_wfs_layer", lambda *args: _report())

    assert cli.main(["load", "test", *options, "--layer", "dzialki"], connect=_fake_database) == 0
    assert heights == []
    assert cli.main(["load", "test", *options, "--layer", "budynki"], connect=_fake_database) == 0
    assert len(heights) == 1

    assert capsys.readouterr().out.count(HEIGHTS_LINE) == 1


def test_citygml_import_refreshes_heights(monkeypatch, heights, capsys):
    monkeypatch.setattr(cli, "load_citygml", lambda *args: _report())

    assert cli.main(["citygml", str(CITYGML), "--sources", str(ROOT / "sources.toml")], connect=_fake_database) == 0

    assert len(heights) == 1
    assert HEIGHTS_LINE in capsys.readouterr().out


def test_heights_command_refreshes_heights(heights, capsys):
    assert cli.main(["heights"], connect=_fake_database) == 0

    assert len(heights) == 1
    assert capsys.readouterr().out == HEIGHTS_LINE + "\n"


# --- drogi OSM ---

OSM_SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"


def _overpass(request: httpx2.Request) -> httpx2.Response:
    """Atrapa Overpass: próbka dróg jako odpowiedź na zapytanie POST."""
    assert request.method == "POST"
    return httpx2.Response(200, content=OSM_SAMPLE.read_bytes())


def test_sources_lists_osm_section(capsys):
    assert cli.main(["sources", "--sources", str(ROOT / "sources.toml")]) == 0

    assert "osm: relacja 2831099, plik drogi.json, https://overpass-api.de/api/interpreter" in capsys.readouterr().out


def test_osm_download_saves_file_once(tmp_path, capsys):
    arguments = ["osm-download", "--sources", str(ROOT / "sources.toml"), "--dir", str(tmp_path)]

    assert cli.main(arguments, http_client_factory=_client_factory(_overpass)) == 0
    assert cli.main(arguments, http_client_factory=_client_factory(_no_request)) == 0

    out = capsys.readouterr().out
    assert f"osm: plik pobrany: {tmp_path / 'drogi.json'}" in out
    assert "osm: plik już pobrany (od nowa: --refresh)" in out


def test_osm_imports_downloaded_file_or_given_path(tmp_path, monkeypatch, capsys):
    (tmp_path / "drogi.json").write_bytes(OSM_SAMPLE.read_bytes())
    calls = []

    def fake_load_osm_roads(conn, path, source):
        calls.append((path, source.area_relation))
        return _report(warnings=1), RoadSummary(wezly=10, krawedzie=10, zakazy=6)

    monkeypatch.setattr(cli, "load_osm_roads", fake_load_osm_roads)
    sources = ["--sources", str(ROOT / "sources.toml")]

    assert cli.main(["osm", *sources, "--dir", str(tmp_path)], connect=_fake_database) == 0
    assert cli.main(["osm", str(OSM_SAMPLE), *sources], connect=_fake_database) == 0

    assert calls == [(tmp_path / "drogi.json", 2831099), (OSM_SAMPLE, 2831099)]
    out = capsys.readouterr().out
    assert "osm drogi.json: odczytane 5" in out
    assert "osm osm_drogi.json: odczytane 5" in out
    assert "sieć drogowa: węzły 10, krawędzie 10, zakazy skrętu 6" in out


@pytest.mark.parametrize(
    ("content", "message"),
    [(None, "Brak pliku dróg OSM"), ("<html>Przerwa</html>", "nie jest odpowiedzią JSON Overpass")],
)
def test_osm_with_missing_or_invalid_file_is_an_error_before_connecting(tmp_path, capsys, content, message):
    if content is not None:
        (tmp_path / "drogi.json").write_text(content, encoding="utf-8")
    arguments = ["osm", "--sources", str(ROOT / "sources.toml"), "--dir", str(tmp_path)]

    assert cli.main(arguments, connect=_no_database) == 1

    assert message in capsys.readouterr().err


def test_osm_requires_osm_section_in_sources(options, capsys):
    assert cli.main(["osm", str(OSM_SAMPLE), "--sources", options[1]], connect=_no_database) == 1

    assert "Brak sekcji [osm]" in capsys.readouterr().err
