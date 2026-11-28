"""Zapytania aplikacji do bazy (wyszukiwanie, działki, budynki, stan danych), niezależne od FastAPI.

Funkcje przyjmują połączenie psycopg i zwracają dataclassy, więc da się je testować bez serwera. Współrzędne
wejściowe i geometrie w wynikach są w WGS 84 (EPSG:4326, GeoJSON), a obliczenia (pola, odległości) w EPSG:2180.
"""

# Geometria z bazy jako GeoJSON w EPSG:4326 z dokładnością 7 miejsc (ok. 1 cm); psycopg zamienia json na dict
GEOJSON_4326 = "ST_AsGeoJSON(ST_Transform({}, 4326), 7)::json"
# Punkt WGS 84 z parametrów (lon, lat) w układzie bazy
POINT_2180 = "ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 2180)"


def geojson(column: str) -> str:
    """Wyrażenie SQL zamieniające kolumnę geometrii na GeoJSON w EPSG:4326."""
    return GEOJSON_4326.format(column)
