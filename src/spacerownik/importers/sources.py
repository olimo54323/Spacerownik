"""Konfiguracja źródeł danych importerów z pliku sources.toml (odpowiednik sources.json z GeoBench)."""

import tomllib
from enum import Enum
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from spacerownik.importers.crs import AxisOrder, parse_srs_name

# Plik szukany w katalogu roboczym, jak .env
DEFAULT_SOURCES_PATH = Path("sources.toml")

# Nazwy źródeł i warstw są katalogami cache, więc dopuszczamy tylko znaki bezpieczne w ścieżce
SafeName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class SourcesError(ValueError):
    """Brak pliku źródeł albo błędna konfiguracja; komunikat wskazuje plik i pole."""


class WfsTarget(Enum):
    """Tabela, do której trafiają obiekty warstwy WFS."""

    # WFS EGiB: tabele zgodne z GeoBench
    DZIALKA = "dzialka"
    BUDYNEK = "budynek"
    # WFS EMUiA: tabele własne w schemacie spacerownik
    ADRES_PUNKT = "adres_punkt"
    MIEJSCOWOSC = "miejscowosc"


class _Config(BaseModel):
    # extra="forbid": literówka w nazwie klucza jest błędem, a nie cicho pominiętym ustawieniem
    model_config = ConfigDict(extra="forbid", frozen=True)


class WfsLayer(_Config):
    """Warstwa (typ obiektu) usługi WFS."""

    name: SafeName
    title: str | None = None
    # Nazwa typu z prefiksem przestrzeni nazw, np. "gmgml:dzialki"
    type_name: str = Field(min_length=1)
    target: WfsTarget
    # Wymagane: bez stałej kolejności stronicowanie STARTINDEX może gubić lub powtarzać obiekty
    sort_by: str = Field(min_length=1)

    @property
    def local_type_name(self) -> str:
        """Nazwa elementu obiektu w odpowiedzi: `type_name` bez prefiksu ("gmgml:dzialki" → "dzialki")."""
        return self.type_name.rpartition(":")[2]


class WfsSource(_Config):
    """Usługa WFS z listą warstw."""

    name: SafeName
    title: str | None = None
    # Adres punktu GetFeature, bez parametrów żądania
    url: str = Field(pattern=r"^https?://")
    version: str = "2.0.0"
    # Układ żądany od serwera; geometria i tak jest przeliczana do EPSG:2180
    srs_name: str = "urn:ogc:def:crs:EPSG::2180"
    # Bez wartości domyślnej: kolejność osi każde źródło deklaruje jawnie
    axis_order: AxisOrder
    page_size: int = Field(default=1000, gt=0)
    # Liczba równoczesnych żądań, żeby nie przeciążać usługi
    max_parallel_requests: int = Field(default=2, ge=1)
    # Parametr NAMESPACES (WFS 2.0), gdy serwer wymaga deklaracji prefiksu z type_name
    namespaces: str | None = None
    # Dodatkowe parametry dopisywane do każdego żądania, np. "BBOX=..."
    extra_query: str | None = None
    layers: tuple[WfsLayer, ...] = Field(min_length=1)

    @field_validator("srs_name")
    @classmethod
    def _srs_name_is_known(cls, value: str) -> str:
        # Ten sam odczyt co przy imporcie: nierozpoznany zapis wychodzi już przy wczytaniu konfiguracji
        parse_srs_name(value)
        return value

    @model_validator(mode="after")
    def _layer_names_are_unique(self) -> Self:
        _require_unique([layer.name for layer in self.layers], f"warstwy źródła {self.name}")
        return self

    def layer(self, name: str) -> WfsLayer:
        """Warstwa o podanej nazwie."""
        for layer in self.layers:
            if layer.name == name:
                return layer
        available = ", ".join(layer.name for layer in self.layers)
        raise SourcesError(f"Źródło {self.name} nie ma warstwy {name}; dostępne: {available}.")


class PlanSource(_Config):
    """Plik planu ogólnego gminy (GML, APP 2.0); ścieżkę pliku podaje się przy imporcie."""

    axis_order: AxisOrder


class CityGmlSource(_Config):
    """Modele 3D budynków (LoD1 GUGiK): paczka ZIP do pobrania i kolejność osi plików CityGML."""

    axis_order: AxisOrder
    # Adres paczki ZIP powiatu; bez niego import przyjmuje tylko ścieżkę podaną wprost
    url: str | None = Field(default=None, pattern=r"^https?://\S+\.zip$")

    @property
    def file_name(self) -> str | None:
        """Nazwa pliku paczki z końca adresu (…/LOD1/2024/24/2464.zip → 2464.zip)."""
        return self.url.rpartition("/")[2] if self.url else None


class OsmSource(_Config):
    """Drogi OpenStreetMap z Overpass API: obszar (relacja granicy) i klasy dróg dostępnych dla samochodów."""

    # Adres interpretera Overpass (jeden serwer, jedno zapytanie o cały obszar)
    url: str = Field(pattern=r"^https?://")
    # Identyfikator relacji granicy administracyjnej w OSM (obszar Overpass to 3600000000 + ten numer)
    area_relation: int = Field(gt=0)
    # Klasy highway bez przyrostka _link (warianty _link są dodawane do zapytania)
    highway: tuple[SafeName, ...] = Field(min_length=1)
    # Plik pobranych danych w katalogu data/osm; ta sama nazwa dla eksportu z Overpass Turbo
    file_name: str = Field(default="drogi.json", pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.json$")
    # Limit czasu zapytania po stronie serwera ([timeout:N] w zapytaniu)
    timeout_s: int = Field(default=300, gt=0)


class Sources(_Config):
    """Wszystkie źródła z pliku konfiguracji."""

    wfs: tuple[WfsSource, ...] = ()
    plan: PlanSource | None = None
    citygml: CityGmlSource | None = None
    osm: OsmSource | None = None

    @model_validator(mode="after")
    def _source_names_are_unique(self) -> Self:
        _require_unique([source.name for source in self.wfs], "źródła WFS")
        return self

    def wfs_source(self, name: str) -> WfsSource:
        """Źródło WFS o podanej nazwie."""
        for source in self.wfs:
            if source.name == name:
                return source
        available = ", ".join(source.name for source in self.wfs) or "brak"
        raise SourcesError(f"Brak źródła WFS {name}; dostępne: {available}.")


def load_sources(path: Path | str = DEFAULT_SOURCES_PATH) -> Sources:
    """Wczytuje i sprawdza plik źródeł; każdy błąd zgłasza jako `SourcesError` ze wskazaniem pliku."""
    path = Path(path)
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError as error:
        raise SourcesError(f"Brak pliku źródeł: {path}") from error
    except tomllib.TOMLDecodeError as error:
        raise SourcesError(f"Plik {path} nie jest poprawnym plikiem TOML: {error}") from error
    try:
        return Sources.model_validate(data)
    except ValidationError as error:
        raise SourcesError(f"Błędna konfiguracja źródeł w {path}:\n{error}") from error


def _require_unique(names: list[str], what: str) -> None:
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"Powtórzone nazwy ({what}): {', '.join(duplicates)}")
