"""Test e2e importu: spacerownik-import w kontenerze aplikacji (Docker Compose) zapisuje próbki do bazy.

Cache z próbkami WFS, plik źródeł, plik planu i arkusz LoD1 leżą w data/e2e/, który compose montuje w kontenerze jako
/app/data/e2e. Import zastępuje zawartość tabel działek, budynków, adresów i brył, dlatego test działa tylko przy
SPACEROWNIK_E2E_IMPORT=1 (w CI); lokalnie skasowałby zaimportowane dane.
"""

import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.sources import load_sources
from spacerownik.importers.wfs_cache import WfsCache, WfsManifest

pytestmark = pytest.mark.e2e

if os.environ.get("SPACEROWNIK_E2E_IMPORT") != "1":
    pytest.skip(
        "Brak SPACEROWNIK_E2E_IMPORT=1 – test importu w kontenerze zastępuje dane w bazie",
        allow_module_level=True,
    )

ROOT = Path(__file__).parents[2]
SAMPLES = ROOT / "tests" / "data"
# Katalog na komputerze podmontowany w kontenerze; ścieżki w kontenerze są względne do WORKDIR /app
E2E_ROOT = ROOT / "data" / "e2e"
COMMAND_TIMEOUT_S = 120
PRZESTRZEN_NAZW = "PL.ZIPPZP.0000/246401-POG"

SOURCES = """
[[wfs]]
name = "e2e"
url = "https://example.com/wfs"
axis_order = "north_east"

[[wfs.layers]]
name = "dzialki"
type_name = "gmgml:dzialki"
target = "dzialka"
sort_by = "ID_DZIALKI"

[[wfs.layers]]
name = "budynki"
type_name = "gmgml:budynki"
target = "budynek"
sort_by = "ID_BUDYNKU"

[[wfs.layers]]
name = "punkty_adresowe"
type_name = "gmgml:punkty_adresowe"
target = "adres_punkt"
sort_by = "ID_IIP"

[[wfs.layers]]
name = "miejscowosci"
type_name = "gmgml:miejscowosci"
target = "miejscowosc"
sort_by = "ID_MIEJSCOWOSCI"

[plan]
axis_order = "north_east"
"""
# Próbka każdej warstwy jako jedyna strona w cache i liczba jej obiektów (numberMatched)
PAGES = {
    "dzialki": ("wfs_dzialki.gml", 3),
    "budynki": ("wfs_budynki.gml", 3),
    "punkty_adresowe": ("wfs_punkty_adresowe.gml", 4),
    "miejscowosci": ("wfs_miejscowosci.gml", 1),
}


@pytest.fixture(scope="module")
def workdir():
    """Katalog tego przebiegu w data/e2e: plik źródeł, cache próbek, plik planu i arkusz LoD1; usuwany po testach.

    Zwraca ścieżkę tego katalogu w kontenerze (względną do /app).
    """
    E2E_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=E2E_ROOT) as directory:
        local = Path(directory)
        # mkdtemp tworzy katalog tylko dla właściciela; w Linuksie kontener działa jako inny użytkownik
        local.chmod(0o755)
        (local / "sources.toml").write_text(SOURCES, encoding="utf-8")
        shutil.copyfile(SAMPLES / "plan_ogolny.gml", local / "plan_ogolny.gml")
        shutil.copyfile(SAMPLES / "citygml_lod1.gml", local / "citygml_lod1.gml")
        source = load_sources(local / "sources.toml").wfs_source("e2e")
        cache = WfsCache(local / "cache")
        for layer in source.layers:
            file_name, count = PAGES[layer.name]
            manifest = WfsManifest(
                source=source.name,
                layer=layer.name,
                type_name=layer.type_name,
                srs_name=source.srs_name,
                sort_by=layer.sort_by,
                number_matched=count,
                page_size=source.page_size,
                created_utc=datetime.now(UTC),
            )
            cache.write_manifest(source, layer, manifest)
            shutil.copyfile(SAMPLES / file_name, cache.page_path(source, layer, 0))
        yield f"data/e2e/{local.name}"


def _import(*args: str) -> subprocess.CompletedProcess[str]:
    """spacerownik-import w działającym kontenerze aplikacji."""
    return subprocess.run(
        ["docker", "compose", "exec", "-T", "app", "spacerownik-import", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=COMMAND_TIMEOUT_S,
    )


def _query(sql: str, params: tuple = ()) -> list[tuple]:
    with psycopg.connect(get_settings().conninfo) as conn:
        return conn.execute(sql, params).fetchall()


def test_image_contains_sources_configuration():
    result = _import("sources")

    assert result.returncode == 0, result.stderr
    assert "powiat-2464:" in result.stdout
    assert "emuia-2464011:" in result.stdout


def test_wfs_layers_are_loaded_from_mounted_cache(workdir):
    result = _import("load", "e2e", "--sources", f"{workdir}/sources.toml", "--cache-dir", f"{workdir}/cache")

    assert result.returncode == 0, result.stderr
    assert "e2e/dzialki: odczytane 3, zapisane 3" in result.stdout
    assert "e2e/budynki: odczytane 3, zapisane 3" in result.stdout
    assert "e2e/punkty_adresowe: odczytane 4, zapisane 2, odrzucone 1" in result.stdout
    assert "e2e/miejscowosci: odczytane 1, zapisane 1" in result.stdout
    assert _query("SELECT count(*) FROM dzialka") == [(3,)]
    # Wyszukanie budynku po adresie: punkt 1 próbki leży w budynku 1
    [(in_building,)] = _query(
        "SELECT count(*) FROM spacerownik.adres_punkt a JOIN budynek b ON ST_Contains(b.geom, a.geom)"
    )
    assert in_building >= 1


def test_plan_is_imported_as_research_data(workdir):
    result = _import("plan", f"{workdir}/plan_ogolny.gml", "--sources", f"{workdir}/sources.toml", "--dane-badawcze")

    assert result.returncode == 0, result.stderr
    assert "plan plan_ogolny.gml: odczytane 5, zapisane 4" in result.stdout
    rows = _query(
        "SELECT a.dane_badawcze, count(s.oid) FROM akt_planowania a"
        " LEFT JOIN strefa_planistyczna s ON s.akt_planowania_oid = a.oid"
        " WHERE a.przestrzen_nazw = %s AND a.lokalny_id = '1POG' GROUP BY a.dane_badawcze",
        (PRZESTRZEN_NAZW,),
    )
    assert rows == [(True, 2)]


def _heights() -> list[tuple]:
    return _query("SELECT zrodlo, count(*) FROM spacerownik.budynek_wysokosc GROUP BY zrodlo ORDER BY zrodlo")


def test_citygml_sheet_is_imported_and_heights_are_refreshed(workdir):
    # Bez --sources: sekcja [citygml] (kolejność osi) z pliku źródeł w obrazie
    result = _import("citygml", f"{workdir}/citygml_lod1.gml")
    heights = _import("heights")

    assert result.returncode == 0, result.stderr
    assert "citygml citygml_lod1.gml (arkuszy: 1)" in result.stdout
    assert "zapisane 4" in result.stdout
    # Budynki 1 i 2 próbki EGiB mają bryły, budynek 3 dostaje wysokość domyślną
    assert "wysokości budynków: z LoD1 2, domyślne 1" in result.stdout
    assert _query("SELECT count(*) FROM spacerownik.budynek_lod1") == [(4,)]
    assert _heights() == [("domyslna", 1), ("lod1", 2)]
    # Samo przeliczenie daje to samo
    assert heights.returncode == 0, heights.stderr
    assert "wysokości budynków: z LoD1 2, domyślne 1" in heights.stdout


def test_missing_citygml_path_is_reported_and_keeps_solids(workdir):
    result = _import("citygml", f"{workdir}/brak.gml")

    assert result.returncode == 1
    assert "Brak pliku ani katalogu CityGML" in result.stderr
    assert _query("SELECT count(*) FROM spacerownik.budynek_lod1") == [(4,)]


def test_missing_cache_is_reported_by_exit_code(workdir):
    result = _import("load", "e2e", "--sources", f"{workdir}/sources.toml", "--cache-dir", f"{workdir}/brak")

    assert result.returncode == 1
    assert "najpierw ją pobierz" in result.stderr
