"""Konfiguracja aplikacji ze zmiennych środowiskowych i pliku .env."""

from functools import lru_cache

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr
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

    postgres_host: str = "localhost"
    # 5434, bo 5432 i 5433 bywają zajęte przez lokalne instalacje PostgreSQL
    postgres_port: int = 5434
    postgres_db: str = "spacerownik"
    postgres_user: str = "spacerownik"
    # SecretStr ukrywa hasło przy wypisywaniu ustawień (np. w logach)
    postgres_password: SecretStr = SecretStr("")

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
