"""Układy współrzędnych źródeł danych i przeliczenie do układu bazy (EPSG:2180, kolejność wschód, północ)."""

import re
from enum import Enum
from functools import lru_cache

from pyproj import Transformer

# Układ bazy: PL-1992
TARGET_EPSG = 2180

# Kod EPSG na końcu zapisu: "…EPSG::2180", "…EPSG:6.9:2180", "EPSG:2180", "…/EPSG/0/2177", "…epsg.xml#2180"
_EPSG_CODE = re.compile(r"(?:EPSG:(?:[\d.]*:)?|EPSG/[\d.]+/|epsg\.xml#)(\d+)$", re.IGNORECASE)

# Początek zapisu układu złożonego, np. "urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" (poziomy + wysokościowy)
_COMPOUND_PREFIX = "urn:ogc:def:crs,"


class AxisOrder(Enum):
    """Kolejność współrzędnych w pliku źródłowym.

    Nie wynika wiarygodnie z formy srsName: WFS EGiB (URN) i plan ogólny (http) podają (północ, wschód),
    a CityGML GUGiK, mimo URN, (wschód, północ). Dlatego każde źródło deklaruje ją jawnie,
    a deklaracja jest sprawdzana testem na próbce danych.
    """

    EAST_NORTH = "east_north"
    NORTH_EAST = "north_east"


def parse_srs_name(srs_name: str) -> int:
    """Kod EPSG z atrybutu srsName; dla układu złożonego – kod części poziomej (pierwszej)."""
    value = srs_name.strip()
    if value.lower().startswith(_COMPOUND_PREFIX):
        # "urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" → "crs:EPSG::2180"
        value = value.split(",")[1]
    match = _EPSG_CODE.search(value)
    if match is None:
        raise ValueError(f"Nierozpoznany zapis układu współrzędnych: {srs_name}")
    return int(match.group(1))


@lru_cache
def _transformer(source_epsg: int) -> Transformer:
    """Obiekt przeliczenia do EPSG:2180; tworzenie jest kosztowne, więc zapamiętujemy go dla każdego układu."""
    # always_xy=True: wejście i wyjście zawsze (wschód, północ) lub (długość, szerokość),
    # niezależnie od kolejności osi w definicji EPSG – zamianę osi robimy sami, według AxisOrder
    return Transformer.from_crs(source_epsg, TARGET_EPSG, always_xy=True)


def to_epsg2180(first, second, source_epsg: int, axis_order: AxisOrder):
    """Przelicza współrzędne źródła do EPSG:2180 i zwraca je jako (wschód, północ).

    `first` i `second` to pierwsza i druga wartość każdej pary w kolejności z pliku: liczby albo sekwencje liczb
    (wtedy wynik też jest sekwencją). `axis_order` mówi, która z nich jest wschodem.
    """
    if axis_order is AxisOrder.NORTH_EAST:
        east, north = second, first
    else:
        east, north = first, second
    if source_epsg == TARGET_EPSG:
        return east, north
    return _transformer(source_epsg).transform(east, north)
