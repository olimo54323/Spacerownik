"""Testy interfejsu mapy: serwowanie plików statycznych i spójność odwołań frontendu z API, bez bazy."""

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from spacerownik.api import map as map_api
from spacerownik.api.app import app, mount_web

WEB = Path(__file__).parents[1] / "web"
VENDOR = WEB / "vendor" / "maplibre-gl"


@pytest.fixture
def web_app(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Test</title>", encoding="utf-8")
    (tmp_path / "app.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "lib.mjs").write_text("export {};", encoding="utf-8")
    test_app = FastAPI()

    @test_app.get("/api/ping")
    def ping():
        return {"ping": "pong"}

    assert mount_web(test_app, tmp_path)
    return TestClient(test_app)


def test_index_is_served_at_root(web_app):
    response = web_app.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Test</title>" in response.text


@pytest.mark.parametrize("path", ["/app.js", "/lib.mjs"])
def test_modules_are_served_as_javascript(web_app, path):
    # Przeglądarka odrzuca moduł ES z innym typem niż JavaScript
    response = web_app.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")


def test_api_routes_registered_before_mount_take_precedence(web_app):
    assert web_app.get("/api/ping").json() == {"ping": "pong"}
    assert web_app.get("/brak.js").status_code == 404


def test_missing_directory_is_not_mounted(tmp_path):
    test_app = FastAPI()

    assert not mount_web(test_app, tmp_path / "brak")
    assert TestClient(test_app).get("/").status_code == 404


def test_application_serves_interface_and_api():
    # Domyślny katalog web jest względny wobec katalogu roboczego, jak przy uruchomieniu z katalogu repozytorium
    if not Path("web").is_dir():
        pytest.skip("Testy uruchomione spoza katalogu repozytorium.")
    client = TestClient(app)

    assert 'src="app.js"' in client.get("/").text
    assert client.get("/openapi.json").json()["info"]["title"] == "Spacerownik API"


def test_interface_references_existing_files():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for href in re.findall(r'(?:href|src)="([^"]+)"', index):
        assert (WEB / href).is_file(), href
    [module] = re.findall(r'^import .* from "\./([^"]+)";$', script, flags=re.MULTILINE)
    assert (WEB / module).is_file()
    # MapLibre 6 ładuje worker z katalogu swojego modułu
    assert (VENDOR / "maplibre-gl-worker.mjs").is_file()
    assert (VENDOR / "LICENSE.txt").is_file()


def test_interface_uses_existing_api_endpoints():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    paths = set(TestClient(app).get("/openapi.json").json()["paths"])

    used = set(re.findall(r'"(/api/[a-z/]+)"', script))

    assert "/api/search" in used and "/api/parcel" in used
    for path in used:
        # Kafelki: w app.js jest tylko przedrostek, dalsza część ścieżki to szablon {layer}/{z}/{x}/{y}
        assert path in paths or any(p.startswith(f"{path}/") for p in paths), path


def test_building_panel_shows_height_fields_of_api_and_known_sources():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    fields = set(map_api.BuildingResponse.model_fields) & set(map_api.ParcelBuildingResponse.model_fields)

    for field in ("wysokosc_m", "zrodlo_wysokosci"):
        assert field in fields
        assert f"building.{field}" in script and f"b.{field}" in script
    # Źródła wysokości jak w ograniczeniu CHECK tabeli spacerownik.budynek_wysokosc
    assert re.search(r"lod1: \"", script) and re.search(r"domyslna: \"", script)
