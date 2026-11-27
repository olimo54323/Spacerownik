"""Testy wiersza poleceń importu bez sieci i bez bazy (atrapa usługi WFS, podmienione połączenie i zapis)."""

from contextlib import nullcontext
from pathlib import Path

import httpx2
import psycopg
import pytest

from spacerownik.importers import cli
from spacerownik.importers.crs import AxisOrder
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
