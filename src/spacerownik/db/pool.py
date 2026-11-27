"""Pula połączeń z bazą PostGIS."""

from psycopg_pool import ConnectionPool

from spacerownik.config import Settings


def create_pool(settings: Settings) -> ConnectionPool:
    """Tworzy i otwiera pulę połączeń.

    Pula trzyma kilka otwartych połączeń i wypożycza je na czas jednego zapytania, zamiast łączyć się
    z bazą przy każdym żądaniu. Otwieramy ją bez czekania na bazę (`wait=False`): aplikacja startuje
    także wtedy, gdy baza jeszcze nie działa, a połączenia są nawiązywane i ponawiane w tle.
    """
    pool = ConnectionPool(conninfo=settings.conninfo, min_size=1, max_size=5, open=False, name="spacerownik")
    pool.open(wait=False)
    return pool
