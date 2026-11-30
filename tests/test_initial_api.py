"""Testy endpointów inicjalnego zasilenia bez bazy: pula połączeń i zasilenie są podmieniane na atrapy."""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from spacerownik.api.app import app, get_initial_import, get_pool
from spacerownik.importers.initial import NOT_EMPTY_MESSAGE, FileDataset, ImportStatus, InitialImportState, StepResult


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _FakeConnection:
    def __init__(self, has_data: bool) -> None:
        self._has_data = has_data

    def execute(self, query):
        # is_database_empty: SELECT EXISTS (...) OR EXISTS (...)
        return _FakeResult((self._has_data,))


class FakePool:
    def __init__(self, has_data: bool = False) -> None:
        self._has_data = has_data

    @contextmanager
    def connection(self, timeout=None):
        yield _FakeConnection(self._has_data)


class UnavailablePool:
    def connection(self, timeout=None):
        raise PoolTimeout("brak połączenia z bazą")


class FakeRunner:
    """Atrapa zasilenia: start tylko zmienia stan, bez wątku i importu; wgrane pliki trafiają do `upload_dir`."""

    def __init__(self, upload_dir: Path | None = None, max_bytes: int = 1024) -> None:
        self.state = InitialImportState()
        self.starts = 0
        self.files: list[tuple] = []
        self.upload_dir = upload_dir
        self.config = SimpleNamespace(upload_max_bytes=max_bytes)

    def start(self, *, wait_for_database_s: float = 0.0) -> bool:
        self.starts += 1
        return self.state.begin()

    def start_file(self, dataset: FileDataset, path: Path) -> bool:
        self.files.append((dataset, path, path.read_bytes()))
        return self.state.begin(dataset.value)

    def file_target(self, dataset: FileDataset, name: str) -> Path:
        return self.upload_dir / dataset.value / name


@pytest.fixture
def client():
    """Klient testowy z podmienionymi zależnościami; bez `with`, więc lifespan się nie uruchamia."""

    def make(pool, runner):
        app.dependency_overrides[get_pool] = lambda: pool
        app.dependency_overrides[get_initial_import] = lambda: runner
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def test_start_on_empty_database_returns_202_with_running_state(client):
    runner = FakeRunner()

    response = client(FakePool(), runner).post("/api/import/initial")

    assert response.status_code == 202
    assert response.json()["status"] == "running"
    assert response.json()["started_utc"] is not None
    assert runner.starts == 1


def test_start_on_database_with_data_is_refused(client):
    runner = FakeRunner()

    response = client(FakePool(has_data=True), runner).post("/api/import/initial")

    assert response.status_code == 409
    assert response.json() == {"detail": NOT_EMPTY_MESSAGE}
    assert runner.starts == 0


def test_start_while_running_is_refused(client):
    runner = FakeRunner()
    runner.state.begin()

    response = client(FakePool(), runner).post("/api/import/initial")

    assert response.status_code == 409
    assert response.json() == {"detail": "Zasilenie bazy już trwa."}


def test_start_without_database_returns_503(client):
    response = client(UnavailablePool(), FakeRunner()).post("/api/import/initial")

    assert response.status_code == 503


def test_status_before_any_run_is_idle(client):
    response = client(FakePool(), FakeRunner()).get("/api/import/status")

    assert response.status_code == 200
    assert response.json() == {
        "status": "idle",
        "kind": None,
        "step": None,
        "pages_done": None,
        "pages_total": None,
        "results": [],
        "message": None,
        "started_utc": None,
        "finished_utc": None,
    }


def test_status_after_run_lists_layer_results(client):
    runner = FakeRunner()
    runner.state.begin()
    runner.state.add_result(StepResult("powiat-2464/dzialki", 83647, 83647, 0, 0, 19.4))
    runner.state.finish(ImportStatus.DONE)

    body = client(FakePool(), runner).get("/api/import/status").json()

    assert body["status"] == "done"
    assert body["results"] == [
        {"name": "powiat-2464/dzialki", "read": 83647, "saved": 83647, "rejected": 0, "warnings": 0, "duration_s": 19.4}
    ]
    assert body["finished_utc"] is not None


def test_openapi_describes_import_endpoints(client):
    paths = client(FakePool(), FakeRunner()).get("/openapi.json").json()["paths"]

    assert "post" in paths["/api/import/initial"]
    assert "get" in paths["/api/import/status"]
    assert "put" in paths["/api/import/file/{zbior}"]


# --- import zbioru z pliku (zakładka Dane) ---

ROADS = b'{"elements": []}'


def _upload(client, runner, dataset: str, name: str, content: bytes, pool=None):
    api = client(pool or FakePool(), runner)
    return api.put(f"/api/import/file/{dataset}", params={"nazwa": name}, content=content)


def _saved_files(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.rglob("*") if path.is_file())


def test_file_is_saved_and_its_import_started(client, tmp_path):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, "osm", "drogi.json", ROADS)

    assert response.status_code == 202, response.json()
    assert (response.json()["status"], response.json()["kind"]) == ("running", "osm")
    assert runner.files == [(FileDataset.OSM, tmp_path / "osm" / "drogi.json", ROADS)]
    # Plik tymczasowy wysyłania nie zostaje
    assert _saved_files(tmp_path) == ["drogi.json"]


@pytest.mark.parametrize(
    ("dataset", "name"),
    [
        ("citygml", "2464.zip"),
        ("citygml", "2464_M-34-39-a.GML"),
        ("plan", "planOgolnyGminy (1).gml"),
    ],
)
def test_allowed_file_names_of_datasets(client, tmp_path, dataset, name):
    runner = FakeRunner(tmp_path)

    assert _upload(client, runner, dataset, name, b"dane").status_code == 202
    assert runner.files[0][1] == tmp_path / dataset / name


def test_unknown_dataset_is_404(client, tmp_path):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, "dzialki", "dzialki.gml", b"dane")

    assert response.status_code == 404
    assert runner.files == []


@pytest.mark.parametrize(
    ("dataset", "name"),
    [
        ("osm", "drogi.geojson"),  # rozszerzenie innego zbioru albo formatu
        ("citygml", "2464.exe"),
        ("plan", "../plan.gml"),  # ścieżka zamiast nazwy
        ("plan", "dane\\plan.gml"),
        ("plan", ".gml"),
    ],
)
def test_wrong_file_name_is_422_and_nothing_is_saved(client, tmp_path, dataset, name):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, dataset, name, b"dane")

    assert response.status_code == 422
    assert "dozwolone rozszerzenia" in response.json()["detail"]
    assert (runner.files, _saved_files(tmp_path)) == ([], [])


def test_file_larger_than_limit_is_413(client, tmp_path):
    runner = FakeRunner(tmp_path, max_bytes=10)

    response = _upload(client, runner, "osm", "drogi.json", b"x" * 11)

    assert response.status_code == 413
    assert (runner.files, _saved_files(tmp_path)) == ([], [])


def test_empty_file_is_422(client, tmp_path):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, "osm", "drogi.json", b"")

    assert response.status_code == 422
    assert response.json() == {"detail": "Pusty plik."}
    assert (runner.files, _saved_files(tmp_path)) == ([], [])


def test_dataset_already_in_database_is_refused(client, tmp_path):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, "osm", "drogi.json", ROADS, pool=FakePool(has_data=True))

    assert response.status_code == 409
    assert response.json() == {"detail": "Zbiór drogi OSM ma już dane w bazie."}
    assert (runner.files, _saved_files(tmp_path)) == ([], [])


def test_upload_while_import_runs_is_refused(client, tmp_path):
    runner = FakeRunner(tmp_path)
    runner.state.begin()

    response = _upload(client, runner, "plan", "plan.gml", b"dane")

    assert response.status_code == 409
    assert runner.files == []


def test_upload_without_database_returns_503(client, tmp_path):
    runner = FakeRunner(tmp_path)

    response = _upload(client, runner, "plan", "plan.gml", b"dane", pool=UnavailablePool())

    assert response.status_code == 503
    assert runner.files == []
