"""Testy przebiegu inicjalnego zasilenia bazy bez bazy i sieci: kroki bazodanowe podmienione, usługa WFS atrapą."""

import functools
import io
import shutil
import threading
import zipfile
from contextlib import nullcontext
from pathlib import Path

import httpx2
import psycopg
import pytest

from spacerownik.db.heights import HeightSummary
from spacerownik.importers import initial
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.initial import (
    HEIGHTS_STEP,
    NOT_EMPTY_MESSAGE,
    FileDataset,
    ImportStatus,
    InitialImportConfig,
    InitialImportRunner,
    InitialImportState,
    StepResult,
)
from spacerownik.importers.osm import RoadSummary, download_roads
from spacerownik.importers.report import ImportReport

DATA = Path(__file__).parent / "data"
PLAN = DATA / "plan_ogolny.gml"
CITYGML_SHEET = DATA / "citygml_lod1.gml"
CITYGML_URL = "https://example.com/LOD1/2464.zip"
OSM_SAMPLE = DATA / "osm_drogi.json"
OVERPASS_URL = "https://example.com/api/interpreter"
OSM_SECTION = f'\n[osm]\nurl = "{OVERPASS_URL}"\narea_relation = 1\nhighway = ["primary", "residential"]\n'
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

[plan]
axis_order = "north_east"
"""


class FakeService:
    """Atrapa usługi WFS (5 obiektów warstwy z żądania) i serwera paczki LoD1 (ZIP z arkuszem próbki); liczy żądania."""

    def __init__(self, overpass_status: int = 200) -> None:
        self.requests = 0
        self.packages = 0
        self.overpass = 0
        # Kod odpowiedzi atrapy Overpass (np. 504 – przeciążony serwer)
        self.overpass_status = overpass_status

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == CITYGML_URL:
            self.packages += 1
            return httpx2.Response(200, content=_citygml_zip())
        if str(request.url) == OVERPASS_URL:
            self.overpass += 1
            content = OSM_SAMPLE.read_bytes() if self.overpass_status == 200 else b""
            return httpx2.Response(self.overpass_status, content=content)
        self.requests += 1
        type_name = request.url.params["TYPENAMES"].partition(":")[2]
        start, count = int(request.url.params["STARTINDEX"]), int(request.url.params["COUNT"])
        ids = [str(number) for number in range(1, 6)][start : start + count]
        members = "".join(f'<wfs:member><ns:{type_name} gml:id="o{id_}"/></wfs:member>' for id_ in ids)
        content = (
            '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0"'
            ' xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:ns="http://example.com/ns"'
            f' numberMatched="5" numberReturned="{len(ids)}">{members}</wfs:FeatureCollection>'
        )
        return httpx2.Response(200, content=content.encode())

    def factory(self):
        return lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(self))


def _citygml_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.write(CITYGML_SHEET, "2464_arkusz.gml")
    return buffer.getvalue()


class FakeDatabase:
    """Podmienione kroki bazodanowe: blokada, sprawdzenie pustej bazy, zapis warstw, brył LoD1, wysokości i planu."""

    def __init__(self, monkeypatch, *, empty: bool = True, locked: bool = True) -> None:
        self.loaded: list[str] = []
        self.plans: list[tuple] = []
        self.citygml: list[tuple] = []
        self.roads: list[Path] = []
        # Kolejność kroków zapisu w przebiegu
        self.steps: list[str] = []
        self.unlocked = 0
        monkeypatch.setattr(initial, "try_lock", lambda conn: locked)
        monkeypatch.setattr(initial, "unlock", self._unlock)
        monkeypatch.setattr(initial, "is_database_empty", lambda conn: empty)
        monkeypatch.setattr(initial, "load_wfs_layer", self.load_wfs_layer)
        monkeypatch.setattr(initial, "load_citygml", self.load_citygml)
        monkeypatch.setattr(initial, "refresh_building_heights", self.refresh_building_heights)
        monkeypatch.setattr(initial, "load_plan", self.load_plan)
        monkeypatch.setattr(initial, "load_osm_roads", self.load_osm_roads)

    def _unlock(self, conn) -> None:
        self.unlocked += 1

    def load_wfs_layer(self, conn, cache, source, layer) -> ImportReport:
        # Import czyta cache, więc musi być kompletny (pobrany wcześniej w tym przebiegu albo wcześniej)
        assert cache.is_complete(source, layer)
        self.loaded.append(layer.name)
        self.steps.append(layer.name)
        return ImportReport(read=5, saved=5)

    def load_citygml(self, conn, path, axis_order) -> ImportReport:
        # Import czyta paczkę albo katalog, więc muszą już być na dysku
        assert path.exists()
        self.citygml.append((path, axis_order))
        self.steps.append("citygml")
        return ImportReport(read=4, saved=4)

    def refresh_building_heights(self, conn) -> HeightSummary:
        self.steps.append("wysokosci")
        return HeightSummary(lod1=3, domyslna=2, duration_s=0.0)

    def load_plan(self, conn, path, axis_order, dane_badawcze) -> ImportReport:
        self.plans.append((path, axis_order, dane_badawcze))
        self.steps.append("plan")
        return ImportReport(read=5, saved=4)

    def load_osm_roads(self, conn, path, source) -> tuple[ImportReport, RoadSummary]:
        # Import czyta plik dróg, więc musi już być na dysku
        assert path.is_file()
        self.roads.append(path)
        self.steps.append("osm")
        return ImportReport(read=20, saved=10), RoadSummary(wezly=10, krawedzie=10, zakazy=6)


@pytest.fixture
def config(tmp_path) -> InitialImportConfig:
    sources = tmp_path / "sources.toml"
    sources.write_text(SOURCES, encoding="utf-8")
    return InitialImportConfig(sources_path=sources, cache_dir=tmp_path / "cache")


def _connect():
    return nullcontext(object())


def _no_network():
    pytest.fail("Warstwy z kompletnym cache nie powinny być pobierane.")


def _run(runner: InitialImportRunner):
    assert runner.start()
    runner.join(timeout=10)
    return runner.state.snapshot()


def test_missing_layers_are_downloaded_and_complete_cache_is_reused(config, monkeypatch):
    database = FakeDatabase(monkeypatch)
    service = FakeService()

    first = _run(InitialImportRunner(config, _connect, service.factory()))
    # Ten sam cache: drugi przebieg importuje bez sieci
    second = _run(InitialImportRunner(config, _connect, _no_network))

    assert first.status is ImportStatus.DONE
    assert service.requests == 2 * (1 + 3)  # na warstwę: liczba obiektów i 3 strony
    # Bez sekcji [citygml] nie ma kroku LoD1, ale wysokości (domyślne) są przeliczane zawsze
    assert [result.name for result in first.results] == ["test/dzialki", "test/budynki", HEIGHTS_STEP]
    assert first.results[0] == StepResult("test/dzialki", read=5, saved=5, rejected=0, warnings=0, duration_s=0.0)
    assert first.results[-1] == StepResult(HEIGHTS_STEP, read=5, saved=5, rejected=0, warnings=0, duration_s=0.0)
    assert database.citygml == []
    assert first.started_utc <= first.finished_utc
    assert first.step is None
    assert second.status is ImportStatus.DONE
    assert database.loaded == ["dzialki", "budynki", "dzialki", "budynki"]
    assert database.unlocked == 2


def test_plan_file_is_imported_after_layers(config, monkeypatch):
    database = FakeDatabase(monkeypatch)
    plan_config = InitialImportConfig(config.sources_path, config.cache_dir, plan_file=PLAN)

    snapshot = _run(InitialImportRunner(plan_config, _connect, FakeService().factory()))

    assert snapshot.status is ImportStatus.DONE
    assert database.plans == [(PLAN, AxisOrder.NORTH_EAST, True)]
    assert snapshot.results[-1].name == "plan plan_ogolny.gml"
    assert snapshot.results[-1].saved == 4


def _citygml_config(config: InitialImportConfig, tmp_path: Path, citygml: str) -> InitialImportConfig:
    """Konfiguracja z sekcją [citygml] w pliku źródeł i planem; katalog LoD1 w tmp_path."""
    sources = tmp_path / "sources_citygml.toml"
    sources.write_text(SOURCES + f"\n[citygml]\n{citygml}\n", encoding="utf-8")
    return InitialImportConfig(sources, config.cache_dir, plan_file=PLAN, citygml_dir=tmp_path / "citygml")


def test_missing_citygml_package_is_downloaded_and_imported_before_heights_and_plan(config, monkeypatch, tmp_path):
    database = FakeDatabase(monkeypatch)
    service = FakeService()
    citygml_config = _citygml_config(config, tmp_path, f'axis_order = "east_north"\nurl = "{CITYGML_URL}"')

    first = _run(InitialImportRunner(citygml_config, _connect, service.factory()))
    # Pobrana paczka i cache zostają: drugi przebieg bez sieci
    second = _run(InitialImportRunner(citygml_config, _connect, _no_network))

    package = tmp_path / "citygml" / "2464.zip"
    assert first.status is ImportStatus.DONE, first.message
    assert second.status is ImportStatus.DONE, second.message
    assert service.packages == 1
    assert package.is_file()
    assert database.citygml == [(package, AxisOrder.EAST_NORTH)] * 2
    assert database.steps[:5] == ["dzialki", "budynki", "citygml", "wysokosci", "plan"]
    assert [result.name for result in first.results] == [
        "test/dzialki",
        "test/budynki",
        "citygml 2464.zip",
        HEIGHTS_STEP,
        "plan plan_ogolny.gml",
    ]
    assert first.results[2].saved == 4


def test_citygml_sheets_in_directory_are_imported_without_download(config, monkeypatch, tmp_path):
    database = FakeDatabase(monkeypatch)
    (tmp_path / "citygml").mkdir()
    shutil.copyfile(CITYGML_SHEET, tmp_path / "citygml" / CITYGML_SHEET.name)
    # Adres paczki jest, ale arkusze w katalogu wystarczą: bez pobierania
    citygml_config = _citygml_config(config, tmp_path, f'axis_order = "east_north"\nurl = "{CITYGML_URL}"')
    service = FakeService()

    snapshot = _run(InitialImportRunner(citygml_config, _connect, service.factory()))

    assert snapshot.status is ImportStatus.DONE, snapshot.message
    assert service.packages == 0
    assert database.citygml == [(tmp_path / "citygml", AxisOrder.EAST_NORTH)]
    assert "citygml citygml" in [result.name for result in snapshot.results]


def test_citygml_without_sheets_and_url_fails_before_connecting(config, tmp_path):
    citygml_config = _citygml_config(config, tmp_path, 'axis_order = "east_north"')

    def connect():
        pytest.fail("Zasilenie nie powinno łączyć się z bazą.")

    snapshot = _run(InitialImportRunner(citygml_config, connect, _no_network))

    assert snapshot.status is ImportStatus.FAILED
    assert snapshot.message.startswith("Brak arkuszy CityGML w ")


def _osm_config(config: InitialImportConfig, tmp_path: Path) -> InitialImportConfig:
    """Konfiguracja z sekcją [osm] w pliku źródeł i planem; katalog dróg w tmp_path."""
    sources = tmp_path / "sources_osm.toml"
    sources.write_text(SOURCES + OSM_SECTION, encoding="utf-8")
    return InitialImportConfig(sources, config.cache_dir, plan_file=PLAN, osm_dir=tmp_path / "osm")


def test_missing_roads_are_downloaded_once_and_imported_after_heights_before_plan(config, monkeypatch, tmp_path):
    database = FakeDatabase(monkeypatch)
    service = FakeService()
    osm_config = _osm_config(config, tmp_path)

    first = _run(InitialImportRunner(osm_config, _connect, service.factory()))
    # Pobrany plik i cache zostają: drugi przebieg bez sieci
    second = _run(InitialImportRunner(osm_config, _connect, _no_network))

    roads = tmp_path / "osm" / "drogi.json"
    assert first.status is ImportStatus.DONE, first.message
    assert second.status is ImportStatus.DONE, second.message
    assert (first.message, service.overpass) == (None, 1)
    assert database.roads == [roads, roads]
    assert database.steps[:4] == ["dzialki", "budynki", "wysokosci", "osm"]
    assert database.steps[4] == "plan"
    assert [result.name for result in first.results][-2:] == ["osm drogi.json", "plan plan_ogolny.gml"]
    assert first.results[-2].saved == 10


def test_busy_overpass_does_not_stop_initial_import(config, monkeypatch, tmp_path):
    database = FakeDatabase(monkeypatch)
    # Bez przerw między próbami, żeby test był szybki
    monkeypatch.setattr(initial, "download_roads", functools.partial(download_roads, retry_delays=(0.0, 0.0)))
    service = FakeService(overpass_status=504)

    snapshot = _run(InitialImportRunner(_osm_config(config, tmp_path), _connect, service.factory()))

    assert snapshot.status is ImportStatus.DONE, snapshot.message
    assert service.overpass == 3
    assert database.roads == []
    # Plan po drogach i tak trafia do bazy, a komunikat mówi, jak dograć drogi
    assert database.plans
    assert "osm drogi.json" not in [result.name for result in snapshot.results]
    assert snapshot.message.startswith("Drogi OSM pominięte – nie udało się ich pobrać (")
    assert "spacerownik-import osm-download" in snapshot.message
    assert list((tmp_path / "osm").iterdir()) == []


# --- import jednego zbioru z pliku (zakładka Dane) ---


def _file_config(config: InitialImportConfig, tmp_path: Path, extra: str = "") -> InitialImportConfig:
    """Konfiguracja z sekcjami [citygml] i [osm] w pliku źródeł; katalogi zbiorów w tmp_path."""
    sources = tmp_path / "sources_file.toml"
    sources.write_text(SOURCES + '\n[citygml]\naxis_order = "east_north"\n' + extra, encoding="utf-8")
    return InitialImportConfig(
        sources,
        config.cache_dir,
        citygml_dir=tmp_path / "citygml",
        osm_dir=tmp_path / "osm",
        upload_dir=tmp_path / "upload",
    )


def _run_file(runner: InitialImportRunner, dataset: FileDataset, path: Path):
    assert runner.start_file(dataset, path)
    runner.join(timeout=10)
    return runner.state.snapshot()


@pytest.mark.parametrize(
    ("dataset", "path", "steps", "result"),
    [
        (FileDataset.PLAN, PLAN, ["plan"], "plan plan_ogolny.gml"),
        # Nowe bryły: wysokości budynków liczone od nowa
        (FileDataset.CITYGML, CITYGML_SHEET, ["citygml", "wysokosci"], "citygml citygml_lod1.gml"),
        (FileDataset.OSM, OSM_SAMPLE, ["osm"], "osm osm_drogi.json"),
    ],
)
def test_file_import_of_empty_dataset(config, monkeypatch, tmp_path, dataset, path, steps, result):
    database = FakeDatabase(monkeypatch)
    checked = []
    monkeypatch.setattr(initial, "dataset_is_empty", lambda conn, name: checked.append(name) or True)

    snapshot = _run_file(InitialImportRunner(_file_config(config, tmp_path, OSM_SECTION), _connect), dataset, path)

    assert snapshot.status is ImportStatus.DONE, snapshot.message
    assert snapshot.kind == dataset.value
    assert database.steps == steps
    assert snapshot.results[0].name == result
    # Tylko ten zbiór: bez warstw WFS i bez sprawdzania pustej bazy
    assert (database.loaded, checked, database.unlocked) == ([], [dataset], 1)


def test_file_import_into_dataset_with_data_is_skipped(config, monkeypatch, tmp_path):
    database = FakeDatabase(monkeypatch)
    monkeypatch.setattr(initial, "dataset_is_empty", lambda conn, name: False)

    snapshot = _run_file(InitialImportRunner(_file_config(config, tmp_path), _connect), FileDataset.PLAN, PLAN)

    assert snapshot.status is ImportStatus.SKIPPED
    assert snapshot.message == "Zbiór plan ogólny ma już dane w bazie; import z pliku działa tylko do pustego zbioru."
    assert (database.steps, database.unlocked) == ([], 1)


def test_file_import_requires_section_in_sources_and_existing_file(config, tmp_path):
    def connect():
        pytest.fail("Import nie powinien łączyć się z bazą.")

    file_config = _file_config(config, tmp_path)

    without_osm = _run_file(InitialImportRunner(file_config, connect), FileDataset.OSM, OSM_SAMPLE)
    missing = _run_file(InitialImportRunner(file_config, connect), FileDataset.PLAN, tmp_path / "brak.gml")

    assert without_osm.status is ImportStatus.FAILED
    assert without_osm.message.startswith("Brak sekcji [osm] w pliku ")
    assert (missing.status, missing.message) == (ImportStatus.FAILED, f"Brak pliku: {tmp_path / 'brak.gml'}")


def test_file_targets_of_datasets(config, tmp_path):
    runner = InitialImportRunner(_file_config(config, tmp_path, OSM_SECTION), _connect)

    # Drogi pod nazwą z sources.toml, jak plik z osm-download, niezależnie od nazwy wgranego pliku
    assert runner.file_target(FileDataset.OSM, "export.json") == tmp_path / "osm" / "drogi.json"
    assert runner.file_target(FileDataset.CITYGML, "2464.zip") == tmp_path / "citygml" / "2464.zip"
    assert runner.file_target(FileDataset.PLAN, "plan.gml") == tmp_path / "upload" / "plan.gml"


def test_file_import_is_refused_while_initial_import_runs(config):
    runner = InitialImportRunner(config, _connect)
    runner.state.begin()

    assert not runner.start_file(FileDataset.PLAN, PLAN)
    assert runner.state.snapshot().kind == "initial"


def test_database_with_data_is_skipped_without_changes(config, monkeypatch):
    database = FakeDatabase(monkeypatch, empty=False)

    snapshot = _run(InitialImportRunner(config, _connect, _no_network))

    assert snapshot.status is ImportStatus.SKIPPED
    assert snapshot.message == NOT_EMPTY_MESSAGE
    assert database.loaded == []
    assert database.unlocked == 1


def test_import_in_another_process_is_skipped(config, monkeypatch):
    database = FakeDatabase(monkeypatch, locked=False)

    snapshot = _run(InitialImportRunner(config, _connect, _no_network))

    assert snapshot.status is ImportStatus.SKIPPED
    assert "innym procesie" in snapshot.message
    assert database.unlocked == 0


def test_failure_is_reported_in_state_and_releases_lock(config, monkeypatch):
    database = FakeDatabase(monkeypatch)

    def broken_load(conn, cache, source, layer):
        raise RuntimeError("awaria zapisu")

    monkeypatch.setattr(initial, "load_wfs_layer", broken_load)

    snapshot = _run(InitialImportRunner(config, _connect, FakeService().factory()))

    assert snapshot.status is ImportStatus.FAILED
    assert snapshot.message == "awaria zapisu"
    assert snapshot.finished_utc is not None
    assert database.unlocked == 1


def test_missing_plan_file_fails_before_connecting(config, tmp_path):
    plan_config = InitialImportConfig(config.sources_path, config.cache_dir, plan_file=tmp_path / "brak.gml")

    def connect():
        pytest.fail("Zasilenie nie powinno łączyć się z bazą.")

    snapshot = _run(InitialImportRunner(plan_config, connect, _no_network))

    assert snapshot.status is ImportStatus.FAILED
    assert snapshot.message.startswith("Brak pliku planu:")


def test_second_start_is_refused_while_running(config, monkeypatch):
    database = FakeDatabase(monkeypatch)
    release = threading.Event()
    original_load = database.load_wfs_layer

    def slow_load(conn, cache, source, layer):
        release.wait(timeout=10)
        return original_load(conn, cache, source, layer)

    monkeypatch.setattr(initial, "load_wfs_layer", slow_load)
    runner = InitialImportRunner(config, _connect, FakeService().factory())

    assert runner.start()
    assert not runner.start()
    assert runner.state.snapshot().status is ImportStatus.RUNNING
    release.set()
    runner.join(timeout=10)

    assert runner.state.snapshot().status is ImportStatus.DONE


def test_connection_is_retried_while_database_starts(config, monkeypatch):
    FakeDatabase(monkeypatch)
    monkeypatch.setattr(initial, "DATABASE_RETRY_S", 0.0)
    attempts = []

    def connect():
        attempts.append(1)
        if len(attempts) < 3:
            raise psycopg.OperationalError("baza jeszcze startuje")
        return nullcontext(object())

    runner = InitialImportRunner(config, connect, FakeService().factory())
    assert runner.start(wait_for_database_s=5.0)
    runner.join(timeout=10)

    assert runner.state.snapshot().status is ImportStatus.DONE
    assert len(attempts) == 3


def test_unavailable_database_fails_after_waiting(config, monkeypatch):
    FakeDatabase(monkeypatch)

    def connect():
        raise psycopg.OperationalError("connection failed")

    snapshot = _run(InitialImportRunner(config, connect, _no_network))

    assert snapshot.status is ImportStatus.FAILED
    assert snapshot.message == "connection failed"


def test_new_step_resets_page_progress():
    state = InitialImportState()
    assert state.begin()
    state.set_step("pobieranie test/dzialki")
    state.set_progress(2, 3)

    state.set_step("import test/dzialki")

    snapshot = state.snapshot()
    assert (snapshot.step, snapshot.pages_done, snapshot.pages_total) == ("import test/dzialki", None, None)
