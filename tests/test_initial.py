"""Testy przebiegu inicjalnego zasilenia bazy bez bazy i sieci: kroki bazodanowe podmienione, usługa WFS atrapą."""

import threading
from contextlib import nullcontext
from pathlib import Path

import httpx2
import psycopg
import pytest

from spacerownik.importers import initial
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.initial import (
    NOT_EMPTY_MESSAGE,
    ImportStatus,
    InitialImportConfig,
    InitialImportRunner,
    InitialImportState,
    StepResult,
)
from spacerownik.importers.report import ImportReport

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

[plan]
axis_order = "north_east"
"""


class FakeService:
    """Atrapa usługi WFS: 5 obiektów warstwy z żądania; liczy żądania."""

    def __init__(self) -> None:
        self.requests = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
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


class FakeDatabase:
    """Podmienione kroki bazodanowe: blokada, sprawdzenie pustej bazy i zapis warstw oraz planu."""

    def __init__(self, monkeypatch, *, empty: bool = True, locked: bool = True) -> None:
        self.loaded: list[str] = []
        self.plans: list[tuple] = []
        self.unlocked = 0
        monkeypatch.setattr(initial, "try_lock", lambda conn: locked)
        monkeypatch.setattr(initial, "unlock", self._unlock)
        monkeypatch.setattr(initial, "is_database_empty", lambda conn: empty)
        monkeypatch.setattr(initial, "load_wfs_layer", self.load_wfs_layer)
        monkeypatch.setattr(initial, "load_plan", self.load_plan)

    def _unlock(self, conn) -> None:
        self.unlocked += 1

    def load_wfs_layer(self, conn, cache, source, layer) -> ImportReport:
        # Import czyta cache, więc musi być kompletny (pobrany wcześniej w tym przebiegu albo wcześniej)
        assert cache.is_complete(source, layer)
        self.loaded.append(layer.name)
        return ImportReport(read=5, saved=5)

    def load_plan(self, conn, path, axis_order, dane_badawcze) -> ImportReport:
        self.plans.append((path, axis_order, dane_badawcze))
        return ImportReport(read=5, saved=4)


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
    assert [result.name for result in first.results] == ["test/dzialki", "test/budynki"]
    assert first.results[0] == StepResult("test/dzialki", read=5, saved=5, rejected=0, warnings=0, duration_s=0.0)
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
