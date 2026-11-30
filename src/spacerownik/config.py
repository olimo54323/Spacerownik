"""Konfiguracja aplikacji ze zmiennych środowiskowych i pliku .env."""

from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Ustawienia Spacerownika.

    Wartości pochodzą ze zmiennych środowiskowych, a gdy ich brak – z pliku `.env` w katalogu roboczym
    (tego samego, który czyta Docker Compose). Zmienne środowiskowe mają pierwszeństwo, więc w kontenerze
    można nadpisać np. host bazy. Nazwy pól odpowiadają zmiennym bez względu na wielkość liter
    (`postgres_port` ← `POSTGRES_PORT`).
    """

    # extra="ignore": .env może zawierać klucze innych narzędzi, których tu nie opisujemy
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 127.0.0.1, a nie localhost: docker-compose.yml publikuje port bazy tylko na IPv4, a Windows rozwiązuje localhost
    # najpierw do ::1 i na odrzuconym połączeniu traci ok. 2 s (dłużej niż czeka /api/health)
    postgres_host: str = "127.0.0.1"
    # 5434, bo 5432 i 5433 bywają zajęte przez lokalne instalacje PostgreSQL
    postgres_port: int = 5434
    postgres_db: str = "spacerownik"
    postgres_user: str = "spacerownik"
    # SecretStr ukrywa hasło przy wypisywaniu ustawień (np. w logach)
    postgres_password: SecretStr = SecretStr("")

    # Inicjalne zasilenie pustej bazy (spacerownik.importers.initial); zmienne z prefiksem SPACEROWNIK_
    # Zasilenie przy starcie aplikacji; bez tego tylko na żądanie (POST /api/import/initial)
    initial_import: bool = Field(default=False, validation_alias="SPACEROWNIK_INITIAL_IMPORT")
    # Plik GML planu ogólnego importowany przy zasileniu; brak – tylko warstwy WFS
    plan_file: Path | None = Field(default=None, validation_alias="SPACEROWNIK_PLAN_FILE")
    # Plan Częstochowy jest nieobowiązujący, więc domyślnie zapisywany jako dane badawcze
    plan_dane_badawcze: bool = Field(default=True, validation_alias="SPACEROWNIK_PLAN_DANE_BADAWCZE")
    sources_path: Path = Field(default=Path("sources.toml"), validation_alias="SPACEROWNIK_SOURCES")
    cache_dir: Path = Field(default=Path("data/cache"), validation_alias="SPACEROWNIK_CACHE_DIR")
    # Katalog paczki LoD1 (pobieranej przy zasileniu, gdy jej brak) albo arkuszy CityGML .gml
    citygml_dir: Path = Field(default=Path("data/citygml"), validation_alias="SPACEROWNIK_CITYGML_DIR")
    # Katalog pliku dróg OSM (pobieranego przy zasileniu, gdy go brak, albo zapisanego z Overpass Turbo)
    osm_dir: Path = Field(default=Path("data/osm"), validation_alias="SPACEROWNIK_OSM_DIR")
    # Pliki planu wgrane w przeglądarce (zakładka Dane) i największy rozmiar wgrywanego pliku w MB
    upload_dir: Path = Field(default=Path("data/upload"), validation_alias="SPACEROWNIK_UPLOAD_DIR")
    upload_max_mb: int = Field(default=512, gt=0, validation_alias="SPACEROWNIK_UPLOAD_MAX_MB")
    # Interfejs mapy (index.html, app.js, MapLibre w vendor/) serwowany pod "/"; brak katalogu – samo API
    web_dir: Path = Field(default=Path("web"), validation_alias="SPACEROWNIK_WEB_DIR")

    @field_validator("plan_file", mode="before")
    @classmethod
    def _empty_plan_file_is_none(cls, value):
        # Docker Compose przekazuje nieustawioną zmienną jako pusty tekst, a Path("") to bieżący katalog
        return None if value == "" else value

    @property
    def conninfo(self) -> str:
        """Parametry połączenia w formacie libpq (`host=... port=... dbname=...`)."""
        # make_conninfo poprawnie cytuje wartości ze spacjami i znakami specjalnymi
        return make_conninfo(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
        )


@lru_cache
def get_settings() -> Settings:
    """Ustawienia wczytane raz na cały proces."""
    return Settings()
