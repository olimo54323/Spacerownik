"""Test e2e inicjalnego zasilenia: POST /api/import/initial w aplikacji z Docker Compose zasila pustą bazę próbkami.

Próbki leżą w cache pod nazwami prawdziwych źródeł z sources.toml (manifesty zbudowane z tej konfiguracji), więc
zasilenie przechodzi bez sieci. Aplikacja musi czytać cache, plan, arkusz LoD1 i drogi OSM z katalogu tego testu:
SPACEROWNIK_CACHE_DIR=data/e2e/initial/cache, SPACEROWNIK_PLAN_FILE=data/e2e/initial/plan_ogolny.gml,
SPACEROWNIK_CITYGML_DIR=data/e2e/initial/citygml i SPACEROWNIK_OSM_DIR=data/e2e/initial/osm w .env (próbki zamiast
pobierania paczki GUGiK i zapytania do Overpass).
Wymaga pustej bazy, dlatego działa tylko przy SPACEROWNIK_E2E_INITIAL=1 (w CI, przed testem importu).
"""

import json
import os
import shutil
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.sources import load_sources
from spacerownik.importers.wfs_cache import WfsCache, WfsManifest

pytestmark = pytest.mark.e2e

BASE_URL = os.environ.get("SPACEROWNIK_E2E_URL", "").rstrip("/")
if os.environ.get("SPACEROWNIK_E2E_INITIAL") != "1" or not BASE_URL:
    pytest.skip(
        "Brak SPACEROWNIK_E2E_INITIAL=1 i SPACEROWNIK_E2E_URL – test zasilenia wymaga pustej bazy w Docker Compose",
        allow_module_level=True,
    )

ROOT = Path(__file__).parents[2]
SAMPLES = ROOT / "tests" / "data"
# Katalog podmontowany w kontenerze jako /app/data/e2e/initial (ścieżki z .env są względne do /app)
INITIAL_DIR = ROOT / "data" / "e2e" / "initial"
STARTUP_TIMEOUT_S = 30.0
IMPORT_TIMEOUT_S = 60.0
# Próbka każdej warstwy prawdziwego źródła jako jedyna strona w cache i liczba jej obiektów (numberMatched)
PAGES = {
    ("powiat-2464", "dzialki"): ("wfs_dzialki.gml", 3),
    ("powiat-2464", "budynki"): ("wfs_budynki.gml", 3),
    ("emuia-2464011", "punkty_adresowe"): ("wfs_punkty_adresowe.gml", 4),
    ("emuia-2464011", "miejscowosci"): ("wfs_miejscowosci.gml", 1),
}


def _request(method: str, path: str) -> tuple[int, dict]:
    request = urllib.request.Request(BASE_URL + path, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _wait_for_app() -> None:
    """Aplikacja po `docker compose up` może jeszcze startować; czekamy na odpowiedź /api/health."""
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        try:
            if _request("GET", "/api/health")[0] == 200:
                return
        except OSError:
            pass  # serwer jeszcze nie przyjmuje połączeń
        if time.monotonic() > deadline:
            pytest.fail(f"Aplikacja nie odpowiada pod {BASE_URL} po {STARTUP_TIMEOUT_S:.0f} s.")
        time.sleep(1)


@pytest.fixture(scope="module")
def prepared_cache() -> None:
    """Cache próbek dla wszystkich warstw z sources.toml, plik planu, arkusz LoD1 i drogi OSM w katalogu zasilenia."""
    _wait_for_app()
    sources = load_sources(ROOT / "sources.toml")
    cache = WfsCache(INITIAL_DIR / "cache")
    for source in sources.wfs:
        for layer in source.layers:
            file_name, count = PAGES[(source.name, layer.name)]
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
    shutil.copyfile(SAMPLES / "plan_ogolny.gml", INITIAL_DIR / "plan_ogolny.gml")
    # Arkusz w katalogu LoD1: zasilenie importuje katalog i nie pobiera paczki z adresu w sources.toml
    (INITIAL_DIR / "citygml").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SAMPLES / "citygml_lod1.gml", INITIAL_DIR / "citygml" / "citygml_lod1.gml")
    # Plik dróg pod nazwą z sources.toml: zasilenie importuje go i nie pyta serwera Overpass
    (INITIAL_DIR / "osm").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SAMPLES / "osm_drogi.json", INITIAL_DIR / "osm" / sources.osm.file_name)


def _wait_for_end() -> dict:
    deadline = time.monotonic() + IMPORT_TIMEOUT_S
    while True:
        _, body = _request("GET", "/api/import/status")
        if body["status"] != "running" or time.monotonic() > deadline:
            return body
        time.sleep(1)


def test_initial_import_fills_empty_database_from_cache(prepared_cache):
    _, before = _request("GET", "/api/import/status")
    assert before["status"] == "idle", before

    status, started = _request("POST", "/api/import/initial")

    assert status == 202, started
    assert started["status"] == "running"
    body = _wait_for_end()
    assert body["status"] == "done", body
    saved = {result["name"]: result["saved"] for result in body["results"]}
    assert saved == {
        "powiat-2464/dzialki": 3,
        "powiat-2464/budynki": 3,
        "emuia-2464011/punkty_adresowe": 2,
        "emuia-2464011/miejscowosci": 1,
        "citygml citygml": 4,
        # Każdy budynek EGiB dostaje wysokość: z bryły LoD1 albo domyślną
        "wysokości budynków": 3,
        # Krawędzie sieci drogowej z próbki OSM
        "osm drogi.json": 10,
        "plan plan_ogolny.gml": 4,
    }


def test_second_start_is_refused_and_data_is_in_database(prepared_cache):
    status, body = _request("POST", "/api/import/initial")

    assert status == 409, body
    with psycopg.connect(get_settings().conninfo) as conn:
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM dzialka), (SELECT count(*) FROM budynek),"
            " (SELECT count(*) FROM spacerownik.adres_punkt), (SELECT count(*) FROM strefa_planistyczna)"
        ).fetchone()
        heights = conn.execute(
            "SELECT zrodlo, count(*) FROM spacerownik.budynek_wysokosc GROUP BY zrodlo ORDER BY zrodlo"
        ).fetchall()
        roads = conn.execute(
            "SELECT (SELECT count(*) FROM spacerownik.droga_wezel), (SELECT count(*) FROM spacerownik.droga_krawedz),"
            " (SELECT count(*) FROM spacerownik.droga_zakaz)"
        ).fetchone()
    assert counts == (3, 3, 2, 2)
    assert heights == [("domyslna", 1), ("lod1", 2)]
    assert roads == (10, 10, 6)
