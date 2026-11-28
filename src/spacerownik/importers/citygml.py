"""Zamiana budynków CityGML LoD1 (modele 3D budynków GUGiK) na wiersze z obrysem i wysokością.

Budynki LoD1 to obiekty BDOT10k bez identyfikatora EGiB: z budynkami tabeli budynek łączy je dopiero dopasowanie
przestrzenne obrysów. Obrys to rzut bryły `lod1Solid` (podstawa i dach płaski), wysokość to `measuredHeight`
(mediana ALS minus najniższy punkt przyziemia), a gdy jej brak – różnica wysokości Z bryły. Współrzędne Z są
bezwzględne (m n.p.m.), więc poza tą różnicą nie są używane. Atrybuty BDOT10k są atrybutami generycznymi
(gen:stringAttribute). Opis źródła: notatka E0_rozpoznanie_zrodel.md w katalogu dokumentów roboczych projektu.

Paczka GUGiK powiatu (np. 2464.zip) to arkusze 1:10 000 w osobnych plikach; import czyta plik, katalog arkuszy
albo samą paczkę ZIP. Paczkę pobiera `download_package` z adresu z sources.toml (opendata GUGiK).
"""

import os
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx2
from shapely import MultiPolygon

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError, decimal_value, integer_value, local_datetime, text
from spacerownik.importers.geometry import map_record_geometry
from spacerownik.importers.gml_features import FeatureRecord, read_features
from spacerownik.importers.report import ImportReport, MappedFeature
from spacerownik.importers.sources import CityGmlSource
from spacerownik.importers.wfs import RETRY_DELAYS_S, with_retry

# Typ obiektu (bldg:Building) i właściwość z bryłą LoD1
BUILDING_TYPE_NAME = "Building"
GEOMETRY_PROPERTY = "lod1Solid"

# Katalog pobranych paczek (podmontowany w kontenerze jak cała data/, poza gitem)
DEFAULT_CITYGML_DIR = Path("data/citygml")


@dataclass
class BudynekLod1:
    """Budynek z modelu 3D LoD1: obrys w EPSG:2180, wysokość i atrybuty BDOT10k (nazwy pól jak kolumny)."""

    # gml:id obiektu, np. ID-2464-30F9FB22-…
    id_lod1: str
    # Identyfikator budynku BDOT10k (GUID)
    building_id: str | None
    przestrzen_nazw: str | None
    wersja_id: datetime | None
    # Źródło wysokości dachu, np. ALS_II
    zrodlo_dach: str | None
    # Rok danych źródłowych (aktZrodla)
    rok: int | None
    # Wysokość budynku nad terenem (m)
    wysokosc_m: Decimal
    geom: MultiPolygon | None


def map_budynek_lod1(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[BudynekLod1]:
    """Budynek LoD1; bez gml:id albo bez wysokości obiekt jest odrzucany, bo nie da się go wskazać ani wyciągnąć."""
    if not record.gml_id:
        raise FeatureMappingError("Brak identyfikatora gml:id budynku.")
    geometry = map_record_geometry(record, GEOMETRY_PROPERTY, axis_order)
    budynek = BudynekLod1(
        id_lod1=record.gml_id,
        building_id=text(record, "buildingId"),
        przestrzen_nazw=text(record, "przestNazw"),
        wersja_id=local_datetime(record, "wersjaId"),
        zrodlo_dach=text(record, "zrodloDach"),
        rok=integer_value(record, "aktZrodla"),
        wysokosc_m=_height(record),
        geom=geometry.geometry,
    )
    return MappedFeature(budynek, geometry.status, geometry.reason, geometry.arc_count)


def _height(record: FeatureRecord) -> Decimal:
    """`measuredHeight`, a bez niego różnica Z bryły (do centymetra); wysokość musi być dodatnia."""
    height = decimal_value(record, "measuredHeight")
    if height is None:
        solid = record.geometry(GEOMETRY_PROPERTY)
        if solid is None or solid.z_min is None or solid.z_max is None:
            raise FeatureMappingError("Brak wysokości budynku (measuredHeight ani współrzędnych Z bryły).")
        height = round(Decimal(str(solid.z_max)) - Decimal(str(solid.z_min)), 2)
    if height <= 0:
        raise FeatureMappingError(f"Wysokość budynku nie jest dodatnia: {height}.")
    return height


class CityGmlError(ValueError):
    """Ścieżka importu nie wskazuje plików CityGML (brak ścieżki, pusty katalog, uszkodzona paczka ZIP)."""


def sheet_names(path: str | os.PathLike) -> list[str]:
    """Nazwy arkuszy GML do importu w kolejności nazw: plik `.gml`, pliki `*.gml` katalogu albo paczki `.zip`.

    Sprawdzane przed połączeniem z bazą, więc zła ścieżka nie zaczyna importu.
    """
    path = Path(path)
    if path.is_dir():
        names = sorted(child.name for child in path.iterdir() if child.is_file() and _is_gml(child.name))
    elif path.is_file() and path.suffix.lower() == ".zip":
        names = sorted(name for name in _zip_members(path) if _is_gml(name))
    elif path.is_file():
        names = [path.name] if _is_gml(path.name) else []
    else:
        raise CityGmlError(f"Brak pliku ani katalogu CityGML: {path}")
    if not names:
        raise CityGmlError(f"Brak plików .gml w {path}")
    return names


def read_citygml(path: str | os.PathLike) -> Iterator[FeatureRecord]:
    """Obiekty wszystkich arkuszy po kolei (generator); paczka ZIP jest czytana strumieniowo, bez rozpakowania."""
    path = Path(path)
    names = sheet_names(path)
    if path.is_dir():
        for name in names:
            yield from read_features(path / name)
    elif path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in names:
                with archive.open(name) as file:
                    yield from read_features(file)
    else:
        yield from read_features(path)


def map_buildings(
    records: Iterable[FeatureRecord], axis_order: AxisOrder, report: ImportReport
) -> Iterator[BudynekLod1]:
    """Wiersze budynków LoD1 po kolei (generator), jak `layers.map_layer`: inne typy pomijane, błędne odrzucane
    z powodem, a powtórzony gml:id (budynek na styku arkuszy) pomijany – wygrywa pierwszy."""
    seen: set[str] = set()
    for record in records:
        report.read += 1
        if record.type_name != BUILDING_TYPE_NAME:
            report.skip(record.type_name)
            continue
        try:
            mapped = map_budynek_lod1(record, axis_order)
        except FeatureMappingError as error:
            report.reject(record.type_name, record.gml_id, str(error))
            continue
        key = mapped.entity.id_lod1
        if key in seen:
            report.duplicates += 1
            continue
        seen.add(key)
        report.accept(BUILDING_TYPE_NAME, key, mapped)
        yield mapped.entity


def _is_gml(name: str) -> bool:
    return not name.endswith("/") and name.lower().endswith(".gml")


def _zip_members(path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()
    except zipfile.BadZipFile as error:
        raise CityGmlError(f"Uszkodzona paczka ZIP {path}: {error}") from error


# --- pobieranie paczki z opendata GUGiK ---

# Postęp pobierania: bajty pobrane i wszystkie (None, gdy serwer nie podaje Content-Length)
DownloadProgress = Callable[[int, int | None], None]


def package_path(source: CityGmlSource, directory: str | os.PathLike = DEFAULT_CITYGML_DIR) -> Path:
    """Ścieżka paczki z adresu źródła w katalogu pobranych paczek (data/citygml/2464.zip)."""
    if source.file_name is None:
        raise CityGmlError("Brak adresu url paczki w sekcji [citygml] pliku źródeł.")
    return Path(directory) / source.file_name


async def download_package(
    http: httpx2.AsyncClient,
    source: CityGmlSource,
    directory: str | os.PathLike = DEFAULT_CITYGML_DIR,
    *,
    refresh: bool = False,
    progress: DownloadProgress | None = None,
    retry_delays: Sequence[float] = RETRY_DELAYS_S,
) -> tuple[Path, bool]:
    """Pobiera paczkę ZIP źródła do katalogu; zwraca ścieżkę i to, czy plik został pobrany.

    Istniejąca paczka zostaje (chyba że `refresh`). Plik trafia na dysk przez plik tymczasowy i przed podmianą jest
    sprawdzany: odpowiedź, która nie jest paczką ZIP z arkuszami .gml (np. strona błędu), zgłasza `CityGmlError`
    i nie nadpisuje poprzedniej paczki. Błędy sieci i serwera (5xx) są ponawiane jak przy WFS.
    """
    path = package_path(source, directory)
    if path.is_file() and not refresh:
        return path, False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")

    async def attempt() -> None:
        try:
            async with http.stream("GET", source.url) as response:
                response.raise_for_status()
                length = response.headers.get("Content-Length", "")
                total = int(length) if length.isdigit() else None
                done = 0
                with temp.open("wb") as file:
                    async for chunk in response.aiter_bytes():
                        file.write(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress(done, total)
            if not any(_is_gml(name) for name in _zip_members(temp)):
                raise CityGmlError(f"Pobrana paczka nie zawiera arkuszy .gml ({source.url}).")
            temp.replace(path)
        finally:
            # Po udanej podmianie pliku tymczasowego już nie ma; po błędzie usuwamy niepełny plik
            temp.unlink(missing_ok=True)

    await with_retry(attempt, retry_delays)
    return path, True
