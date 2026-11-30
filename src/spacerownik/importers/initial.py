"""Inicjalne zasilenie pustej bazy z poziomu aplikacji: warstwy WFS (z cache albo pobrane), bryły LoD1 (z katalogu
albo pobrana paczka), wysokości budynków, drogi OSM (z pliku albo pobrane) i opcjonalnie plan ogólny.

Zasilenie działa wyłącznie na pustej bazie, więc nie nadpisze danych i nie wymaga uprawnień administratora.
Przebieg idzie w wątku w tle, a jego stan odczytuje endpoint. Dwa zasilenia naraz wyklucza stan przebiegu
(w jednym procesie) i blokada doradcza PostgreSQL (między procesami). Kroki to te same funkcje co w wierszu
poleceń: `download_layer` (tylko dla warstw bez kompletnego cache), `load_wfs_layer`, `download_package` (tylko bez
paczki i arkuszy w katalogu), `load_citygml`, `refresh_building_heights`, `download_roads` (tylko bez pliku dróg),
`load_osm_roads` i `load_plan`. Nieudane pobranie dróg (przeciążony serwer Overpass) nie przerywa zasilenia:
pozostałe dane trafiają do bazy, a komunikat stanu mówi, jak dograć drogi później.

Ten sam mechanizm (wątek, blokada, stan) importuje jeden zbiór z pliku wgranego w przeglądarce (`start_file`): plan
ogólny, bryły LoD1 albo drogi OSM, tylko gdy tego zbioru nie ma jeszcze w bazie.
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

from spacerownik.db.heights import refresh_building_heights
from spacerownik.importers.citygml import (
    DEFAULT_CITYGML_DIR,
    CityGmlError,
    download_package,
    package_path,
    sheet_names,
)
from spacerownik.importers.load import load_citygml, load_osm_roads, load_plan, load_wfs_layer
from spacerownik.importers.osm import DEFAULT_OSM_DIR, OsmError, download_roads, roads_path
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import (
    CityGmlSource,
    OsmSource,
    PlanSource,
    Sources,
    SourcesError,
    WfsLayer,
    WfsSource,
    load_sources,
)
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
# Nazwa kroku i wyniku przeliczenia wysokości budynków (spacerownik.budynek_wysokosc)
HEIGHTS_STEP = "wysokości budynków"
NOT_EMPTY_MESSAGE = "Baza ma już dane; zasilenie działa tylko na pustej bazie. Aktualizacja: spacerownik-import."
# Komunikat stanu po nieudanym pobraniu dróg OSM (zasilenie kończy się bez nich)
OSM_SKIPPED_MESSAGE = (
    "Drogi OSM pominięte – nie udało się ich pobrać ({error}). Później: spacerownik-import osm-download "
    "i spacerownik-import osm albo plik z Overpass Turbo w {path}."
)
# Rodzaj przebiegu w stanie: zasilenie pustej bazy albo import jednego zbioru z pliku (wartość FileDataset)
INITIAL_KIND = "initial"
# Katalog plików planu wgranych z przeglądarki (zakładka Dane)
DEFAULT_UPLOAD_DIR = Path("data/upload")
DEFAULT_UPLOAD_MAX_BYTES = 512 * 1024 * 1024


class FileDataset(StrEnum):
    """Zbiór, który można zaimportować z pliku wgranego w przeglądarce, gdy w bazie go jeszcze nie ma."""

    PLAN = "plan"
    CITYGML = "citygml"
    OSM = "osm"

    @property
    def title(self) -> str:
        return _DATASET_TITLES[self]

    @property
    def extensions(self) -> tuple[str, ...]:
        """Dozwolone rozszerzenia pliku (małymi literami)."""
        return _DATASET_EXTENSIONS[self]


_DATASET_TITLES = {FileDataset.PLAN: "plan ogólny", FileDataset.CITYGML: "bryły LoD1", FileDataset.OSM: "drogi OSM"}
_DATASET_EXTENSIONS = {
    FileDataset.PLAN: (".gml",),
    FileDataset.CITYGML: (".zip", ".gml"),
    FileDataset.OSM: (".json",),
}
# Tabela, której wiersze oznaczają zbiór już obecny w bazie
_DATASET_TABLES = {
    FileDataset.PLAN: ("public", "akt_planowania"),
    FileDataset.CITYGML: ("spacerownik", "budynek_lod1"),
    FileDataset.OSM: ("spacerownik", "droga_krawedz"),
}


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
    # "initial" (zasilenie pustej bazy) albo zbiór importowany z pliku (plan, citygml, osm); None przed przebiegiem
    kind: str | None = None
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

    def begin(self, kind: str = INITIAL_KIND) -> bool:
        """Rozpoczyna nowy przebieg; False, gdy poprzedni jeszcze trwa."""
        with self._lock:
            if self._snapshot.status is ImportStatus.RUNNING:
                return False
            self._snapshot = InitialImportSnapshot(
                status=ImportStatus.RUNNING, kind=kind, started_utc=datetime.now(UTC)
            )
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
    # Katalog paczki LoD1 (data/citygml/2464.zip) albo arkuszy .gml; używany, gdy sources.toml ma sekcję [citygml]
    citygml_dir: Path = DEFAULT_CITYGML_DIR
    # Katalog pliku dróg OSM (data/osm/drogi.json); używany, gdy sources.toml ma sekcję [osm]
    osm_dir: Path = DEFAULT_OSM_DIR
    # Katalog plików planu wgranych z przeglądarki i największy rozmiar wgrywanego pliku
    upload_dir: Path = DEFAULT_UPLOAD_DIR
    upload_max_bytes: int = DEFAULT_UPLOAD_MAX_BYTES


def dataset_is_empty(conn: psycopg.Connection, dataset: FileDataset) -> bool:
    """Czy zbioru nie ma jeszcze w bazie (jego tabela nie ma wierszy)."""
    query = sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(sql.Identifier(*_DATASET_TABLES[dataset]))
    return not conn.execute(query).fetchone()[0]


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
        # Uwagi przebiegu zakończonego mimo pominiętego kroku (komunikat stanu "done")
        self._notes: list[str] = []

    def start(self, *, wait_for_database_s: float = 0.0) -> bool:
        """Startuje zasilenie w tle; False, gdy poprzednie jeszcze trwa."""
        return self._start(INITIAL_KIND, lambda: self._import(wait_for_database_s))

    def start_file(self, dataset: FileDataset, path: Path) -> bool:
        """Startuje w tle import jednego zbioru z pliku (tylko do pustego zbioru); False, gdy trwa inny przebieg."""
        return self._start(dataset.value, lambda: self._import_file(dataset, path))

    def file_target(self, dataset: FileDataset, name: str) -> Path:
        """Gdzie zapisać wgrany plik zbioru: drogi pod nazwą z sources.toml (jak plik z osm-download), LoD1 w katalogu
        paczek, plan w katalogu wgranych plików. `name` to sama nazwa pliku, sprawdzona przez wywołującego."""
        match dataset:
            case FileDataset.OSM:
                source = self._sources_section(load_sources(self.config.sources_path), dataset)
                return roads_path(source, self.config.osm_dir)
            case FileDataset.CITYGML:
                return self.config.citygml_dir / name
        return self.config.upload_dir / name

    def join(self, timeout: float | None = None) -> None:
        """Czeka na koniec przebiegu (testy, zatrzymanie aplikacji)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def _start(self, kind: str, work: Callable[[], None]) -> bool:
        if not self.state.begin(kind):
            return False
        self._thread = threading.Thread(target=self._run, args=(work,), name="initial-import", daemon=True)
        self._thread.start()
        return True

    def _run(self, work: Callable[[], None]) -> None:
        self._notes = []
        try:
            work()
        except DatabaseNotEmptyError as error:
            logger.info("Zasilenie bazy pominięte: %s", error)
            self.state.finish(ImportStatus.SKIPPED, str(error))
        # Wątek w tle: każdy błąd musi trafić do stanu, inaczej endpoint pokazywałby przebieg bez końca
        except Exception as error:
            logger.exception("Zasilenie bazy nie powiodło się")
            self.state.finish(ImportStatus.FAILED, str(error))
        else:
            self.state.finish(ImportStatus.DONE, " ".join(self._notes) or None)

    def _import(self, wait_for_database_s: float) -> None:
        config = self.config
        # Konfiguracja i plik planu przed połączeniem: błąd wychodzi od razu, a nie po pobraniu warstw
        sources = load_sources(config.sources_path)
        if config.plan_file is not None:
            if sources.plan is None:
                raise SourcesError(f"Brak sekcji [plan] w pliku {config.sources_path}.")
            if not config.plan_file.is_file():
                raise SourcesError(f"Brak pliku planu: {config.plan_file}")
        citygml_path = self._citygml_path(sources.citygml) if sources.citygml is not None else None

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
                if citygml_path is not None:
                    self._import_citygml(conn, sources.citygml, citygml_path)
                # Także bez LoD1: każdy budynek dostaje wtedy wysokość domyślną (widok 3D ma co pokazać)
                self._refresh_heights(conn)
                if sources.osm is not None:
                    self._import_osm(conn, sources.osm)
                if config.plan_file is not None:
                    self.state.set_step(f"import planu {config.plan_file.name}")
                    report = load_plan(conn, config.plan_file, sources.plan.axis_order, config.plan_dane_badawcze)
                    self.state.add_result(StepResult.from_report(f"plan {config.plan_file.name}", report))
            finally:
                unlock(conn)

    def _import_file(self, dataset: FileDataset, path: Path) -> None:
        """Import jednego zbioru z wgranego pliku pod blokadą zasilenia; zbiór z danymi w bazie nie jest zmieniany."""
        sources = load_sources(self.config.sources_path)
        source = self._sources_section(sources, dataset)
        if not path.is_file():
            raise SourcesError(f"Brak pliku: {path}")
        with self._connect() as conn:
            if not try_lock(conn):
                raise DatabaseNotEmptyError("Import trwa w innym procesie aplikacji.")
            try:
                # Pod blokadą: między sprawdzeniem w endpoincie a startem ktoś mógł zaimportować zbiór
                if not dataset_is_empty(conn, dataset):
                    raise DatabaseNotEmptyError(
                        f"Zbiór {dataset.title} ma już dane w bazie; import z pliku działa tylko do pustego zbioru."
                    )
                self.state.set_step(f"import {dataset.title} {path.name}")
                match dataset:
                    case FileDataset.PLAN:
                        report = load_plan(conn, path, source.axis_order, self.config.plan_dane_badawcze)
                        self.state.add_result(StepResult.from_report(f"plan {path.name}", report))
                    case FileDataset.CITYGML:
                        report = load_citygml(conn, path, source.axis_order)
                        self.state.add_result(StepResult.from_report(f"citygml {path.name}", report))
                        # Nowe bryły: wysokości budynków EGiB liczone od nowa, jak po komendzie citygml
                        self._refresh_heights(conn)
                    case FileDataset.OSM:
                        report, _ = load_osm_roads(conn, path, source)
                        self.state.add_result(StepResult.from_report(f"osm {path.name}", report))
            finally:
                unlock(conn)

    def _sources_section(self, sources: Sources, dataset: FileDataset) -> PlanSource | CityGmlSource | OsmSource:
        """Sekcja pliku źródeł zbioru (kolejność osi, klasy dróg); jej brak to błąd konfiguracji."""
        section = {FileDataset.PLAN: sources.plan, FileDataset.CITYGML: sources.citygml, FileDataset.OSM: sources.osm}
        if section[dataset] is None:
            raise SourcesError(f"Brak sekcji [{dataset.value}] w pliku {self.config.sources_path}.")
        return section[dataset]

    def _refresh_heights(self, conn: psycopg.Connection) -> None:
        self.state.set_step(HEIGHTS_STEP)
        heights = refresh_building_heights(conn)
        saved = heights.lod1 + heights.domyslna
        self.state.add_result(StepResult(HEIGHTS_STEP, saved, saved, 0, 0, heights.duration_s))

    def _import_layer(self, conn: psycopg.Connection, cache: WfsCache, source: WfsSource, layer: WfsLayer) -> None:
        name = f"{source.name}/{layer.name}"
        if not cache.is_complete(source, layer):
            self.state.set_step(f"pobieranie {name}")
            asyncio.run(self._download(cache, source, layer))
        self.state.set_step(f"import {name}")
        self.state.add_result(StepResult.from_report(name, load_wfs_layer(conn, cache, source, layer)))

    def _citygml_path(self, source: CityGmlSource) -> Path:
        """Co importować z LoD1: pobrana paczka, arkusze .gml w katalogu albo paczka do pobrania (wtedy jej brak)."""
        directory = self.config.citygml_dir
        package = package_path(source, directory) if source.url is not None else None
        if package is not None and package.is_file():
            return package
        try:
            sheet_names(directory)
            return directory
        except CityGmlError:
            if package is None:
                raise SourcesError(
                    f"Brak arkuszy CityGML w {directory} i adresu url paczki w sekcji [citygml] pliku źródeł."
                ) from None
            return package

    def _import_citygml(self, conn: psycopg.Connection, source: CityGmlSource, path: Path) -> None:
        if not path.exists():
            self.state.set_step(f"pobieranie citygml {path.name}")
            asyncio.run(self._download_citygml(source))
        self.state.set_step(f"import citygml {path.name}")
        report = load_citygml(conn, path, source.axis_order)
        self.state.add_result(StepResult.from_report(f"citygml {path.name}", report))

    def _import_osm(self, conn: psycopg.Connection, source: OsmSource) -> None:
        path = roads_path(source, self.config.osm_dir)
        if not path.is_file():
            self.state.set_step(f"pobieranie osm {path.name}")
            try:
                asyncio.run(self._download_osm(source))
            # Przeciążony Overpass nie może zablokować zasilenia: po nim baza nie jest pusta i nie da się go powtórzyć
            except (OsmError, httpx2.HTTPStatusError, httpx2.TransportError, OSError) as error:
                logger.warning("Drogi OSM pominięte w zasileniu: %s", error)
                self._notes.append(OSM_SKIPPED_MESSAGE.format(error=error, path=path))
                return
        self.state.set_step(f"import osm {path.name}")
        report, _ = load_osm_roads(conn, path, source)
        self.state.add_result(StepResult.from_report(f"osm {path.name}", report))

    async def _download_osm(self, source: OsmSource) -> None:
        async with self._http_client_factory() as http:
            await download_roads(http, source, self.config.osm_dir)

    async def _download_citygml(self, source: CityGmlSource) -> None:
        # Bez postępu: stan zasilenia liczy strony WFS, a paczka to jeden plik (ok. 14 MB)
        async with self._http_client_factory() as http:
            await download_package(http, source, self.config.citygml_dir)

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
