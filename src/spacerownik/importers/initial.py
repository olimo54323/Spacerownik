"""Inicjalne zasilenie pustej bazy z poziomu aplikacji: warstwy WFS (z cache albo pobrane) i opcjonalnie plan ogólny.

Zasilenie działa wyłącznie na pustej bazie, więc nie nadpisze danych i nie wymaga uprawnień administratora.
Przebieg idzie w wątku w tle, a jego stan odczytuje endpoint. Dwa zasilenia naraz wyklucza stan przebiegu
(w jednym procesie) i blokada doradcza PostgreSQL (między procesami). Kroki to te same funkcje co w wierszu
poleceń: `download_layer` (tylko dla warstw bez kompletnego cache), `load_wfs_layer` i `load_plan`.
"""

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import httpx2
import psycopg
from psycopg import sql

from spacerownik.importers.load import load_plan, load_wfs_layer
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import SourcesError, WfsLayer, WfsSource, load_sources
from spacerownik.importers.wfs import WfsClient, create_http_client
from spacerownik.importers.wfs_cache import WfsCache, download_layer

logger = logging.getLogger(__name__)

ConnectionFactory = Callable[[], AbstractContextManager[psycopg.Connection]]
HttpClientFactory = Callable[[], httpx2.AsyncClient]

# Tabele, których zawartość oznacza bazę już zasiloną (choćby częściowo)
DATA_TABLES = (
    ("public", "dzialka"),
    ("public", "budynek"),
    ("spacerownik", "adres_punkt"),
    ("public", "akt_planowania"),
)
# Klucz blokady doradczej zasilenia; dowolna stała, byle ta sama we wszystkich procesach aplikacji
ADVISORY_LOCK_KEY = 2464_0001
# Przy starcie aplikacji baza może jeszcze nie przyjmować połączeń
DATABASE_RETRY_S = 2.0
NOT_EMPTY_MESSAGE = "Baza ma już dane; zasilenie działa tylko na pustej bazie. Aktualizacja: spacerownik-import."


class ImportStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    DONE = "done"
    # Baza miała już dane (np. przy uruchomieniu przy starcie aplikacji); nic nie zmieniono
    SKIPPED = "skipped"
    FAILED = "failed"


class DatabaseNotEmptyError(RuntimeError):
    """Baza ma dane albo zasila ją inny proces; zasilenie nie zostało wykonane."""


@dataclass(frozen=True)
class StepResult:
    """Wynik importu jednej warstwy albo planu."""

    name: str
    read: int
    saved: int
    rejected: int
    warnings: int
    duration_s: float

    @classmethod
    def from_report(cls, name: str, report: ImportReport) -> StepResult:
        return cls(name, report.read, report.saved, len(report.rejected), len(report.warnings), report.duration_s)


@dataclass(frozen=True)
class InitialImportSnapshot:
    """Stan zasilenia w jednej chwili (kopia, bezpieczna do odczytu poza wątkiem importu)."""

    status: ImportStatus = ImportStatus.IDLE
    step: str | None = None
    pages_done: int | None = None
    pages_total: int | None = None
    results: tuple[StepResult, ...] = ()
    message: str | None = None
    started_utc: datetime | None = None
    finished_utc: datetime | None = None


class InitialImportState:
    """Stan zasilenia: zapisuje go wątek importu, a czyta endpoint, więc dostęp chroni blokada."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot = InitialImportSnapshot()

    def snapshot(self) -> InitialImportSnapshot:
        with self._lock:
            return self._snapshot

    def begin(self) -> bool:
        """Rozpoczyna nowy przebieg; False, gdy poprzedni jeszcze trwa."""
        with self._lock:
            if self._snapshot.status is ImportStatus.RUNNING:
                return False
            self._snapshot = InitialImportSnapshot(status=ImportStatus.RUNNING, started_utc=datetime.now(UTC))
            return True

    def set_step(self, step: str) -> None:
        self._update(step=step, pages_done=None, pages_total=None)

    def set_progress(self, done: int, total: int) -> None:
        self._update(pages_done=done, pages_total=total)

    def add_result(self, result: StepResult) -> None:
        with self._lock:
            self._snapshot = replace(self._snapshot, results=(*self._snapshot.results, result))

    def finish(self, status: ImportStatus, message: str | None = None) -> None:
        self._update(status=status, step=None, message=message, finished_utc=datetime.now(UTC))

    def _update(self, **changes) -> None:
        with self._lock:
            self._snapshot = replace(self._snapshot, **changes)


@dataclass(frozen=True)
class InitialImportConfig:
    sources_path: Path
    cache_dir: Path
    # Plik GML planu ogólnego; None – zasilenie tylko z usług WFS
    plan_file: Path | None = None
    plan_dane_badawcze: bool = True


def is_database_empty(conn: psycopg.Connection) -> bool:
    """Czy w żadnej z tabel danych nie ma wierszy."""
    exists = sql.SQL(" OR ").join(
        sql.SQL("EXISTS (SELECT 1 FROM {})").format(sql.Identifier(schema, name)) for schema, name in DATA_TABLES
    )
    return not conn.execute(sql.SQL("SELECT {}").format(exists)).fetchone()[0]


def try_lock(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT pg_try_advisory_lock(%s)", (ADVISORY_LOCK_KEY,)).fetchone()[0]


def unlock(conn: psycopg.Connection) -> None:
    conn.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))


class InitialImportRunner:
    """Uruchamia zasilenie w wątku w tle i udostępnia jego stan."""

    def __init__(
        self,
        config: InitialImportConfig,
        connect: ConnectionFactory,
        http_client_factory: HttpClientFactory = create_http_client,
    ) -> None:
        self.config = config
        self.state = InitialImportState()
        self._connect = connect
        self._http_client_factory = http_client_factory
        self._thread: threading.Thread | None = None

    def start(self, *, wait_for_database_s: float = 0.0) -> bool:
        """Startuje zasilenie w tle; False, gdy poprzednie jeszcze trwa."""
        if not self.state.begin():
            return False
        self._thread = threading.Thread(
            target=self._run, args=(wait_for_database_s,), name="initial-import", daemon=True
        )
        self._thread.start()
        return True

    def join(self, timeout: float | None = None) -> None:
        """Czeka na koniec przebiegu (testy, zatrzymanie aplikacji)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, wait_for_database_s: float) -> None:
        try:
            self._import(wait_for_database_s)
        except DatabaseNotEmptyError as error:
            logger.info("Zasilenie bazy pominięte: %s", error)
            self.state.finish(ImportStatus.SKIPPED, str(error))
        # Wątek w tle: każdy błąd musi trafić do stanu, inaczej endpoint pokazywałby przebieg bez końca
        except Exception as error:
            logger.exception("Zasilenie bazy nie powiodło się")
            self.state.finish(ImportStatus.FAILED, str(error))
        else:
            self.state.finish(ImportStatus.DONE)

    def _import(self, wait_for_database_s: float) -> None:
        config = self.config
        # Konfiguracja i plik planu przed połączeniem: błąd wychodzi od razu, a nie po pobraniu warstw
        sources = load_sources(config.sources_path)
        if config.plan_file is not None:
            if sources.plan is None:
                raise SourcesError(f"Brak sekcji [plan] w pliku {config.sources_path}.")
            if not config.plan_file.is_file():
                raise SourcesError(f"Brak pliku planu: {config.plan_file}")

        with self._connect_waiting(wait_for_database_s) as conn:
            if not try_lock(conn):
                raise DatabaseNotEmptyError("Zasilenie bazy trwa w innym procesie aplikacji.")
            try:
                # Ponownie pod blokadą: między sprawdzeniem w endpoincie a startem ktoś mógł zasilić bazę
                if not is_database_empty(conn):
                    raise DatabaseNotEmptyError(NOT_EMPTY_MESSAGE)
                cache = WfsCache(config.cache_dir)
                for source in sources.wfs:
                    for layer in source.layers:
                        self._import_layer(conn, cache, source, layer)
                if config.plan_file is not None:
                    self.state.set_step(f"import planu {config.plan_file.name}")
                    report = load_plan(conn, config.plan_file, sources.plan.axis_order, config.plan_dane_badawcze)
                    self.state.add_result(StepResult.from_report(f"plan {config.plan_file.name}", report))
            finally:
                unlock(conn)

    def _import_layer(self, conn: psycopg.Connection, cache: WfsCache, source: WfsSource, layer: WfsLayer) -> None:
        name = f"{source.name}/{layer.name}"
        if not cache.is_complete(source, layer):
            self.state.set_step(f"pobieranie {name}")
            asyncio.run(self._download(cache, source, layer))
        self.state.set_step(f"import {name}")
        self.state.add_result(StepResult.from_report(name, load_wfs_layer(conn, cache, source, layer)))

    async def _download(self, cache: WfsCache, source: WfsSource, layer: WfsLayer) -> None:
        async with self._http_client_factory() as http:
            await download_layer(WfsClient(http), cache, source, layer, progress=self.state.set_progress)

    def _connect_waiting(self, wait_s: float) -> AbstractContextManager[psycopg.Connection]:
        """Połączenie z bazą, ponawiane do `wait_s` sekund (przy starcie aplikacji baza może jeszcze wstawać)."""
        deadline = time.monotonic() + wait_s
        while True:
            try:
                return self._connect()
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(DATABASE_RETRY_S)
