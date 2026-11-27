"""Odczyt pól obiektów źródłowych: wartości wymagane, liczby, daty, kody list kodowych i identyfikatory.

Liczby i daty są czytane niezależnie od ustawień regionalnych. Błędna wartość zgłasza `FeatureMappingError`,
dzięki czemu importer odrzuca jeden obiekt z powodem, zamiast przerywać import. Przeniesienie z mapperów GeoBench.
Funkcje przyjmujące kilka nazw pól biorą pierwszą obecną (aliasy, np. literówki w nazwach pól usług).
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from spacerownik.importers.gml_features import FeatureRecord


class FeatureMappingError(ValueError):
    """Obiekt nie daje się zamienić na wiersz tabeli: brak pola wymaganego albo błędna wartość."""


def required(record: FeatureRecord, name: str) -> str:
    """Tekst pola, które musi być wypełnione."""
    value = record.value(name)
    if value is None:
        raise FeatureMappingError(f"Brak pola {name}.")
    return value


def text(record: FeatureRecord, *names: str) -> str | None:
    """Tekst pierwszego obecnego pola; None, gdy żadnego nie ma."""
    return _first(record, names)[0]


def decimal_value(record: FeatureRecord, *names: str) -> Decimal | None:
    """Liczba dziesiętna z kropką jako separatorem (bez zaokrągleń, jak typ numeric w bazie)."""
    value, name = _first(record, names)
    if value is None:
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise FeatureMappingError(f"Pole {name} nie jest liczbą: {value}.") from None
    if not number.is_finite():
        raise FeatureMappingError(f"Pole {name} nie jest liczbą: {value}.")
    return number


def integer_value(record: FeatureRecord, *names: str) -> int | None:
    """Liczba całkowita; część usług podaje ją z częścią ułamkową zero (np. liczba kondygnacji 2.0)."""
    number = decimal_value(record, *names)
    if number is None:
        return None
    if number != number.to_integral_value():
        raise FeatureMappingError(f"Pole {_first(record, names)[1]} nie jest liczbą całkowitą: {number}.")
    return int(number)


def date_value(record: FeatureRecord, name: str) -> date | None:
    """Data w zapisie RRRR-MM-DD."""
    value = record.value(name)
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise FeatureMappingError(f"Pole {name} nie jest datą: {value}.") from None


def local_datetime(record: FeatureRecord, name: str) -> datetime | None:
    """Data i czas bez strefy (kolumna timestamp without time zone).

    Gdy wartość ma strefę, zostaje jej zegar bez przeliczania – tak jak w GeoBench, żeby obie bazy miały to samo.
    Sama data daje północ.
    """
    value = record.value(name)
    if value is None:
        return None
    return _parse_datetime(value, name).replace(tzinfo=None)


def utc_datetime(record: FeatureRecord, name: str) -> datetime | None:
    """Data i czas w UTC (kolumna timestamp with time zone); wartość bez strefy traktujemy jako UTC."""
    value = record.value(name)
    if value is None:
        return None
    result = _parse_datetime(value, name)
    if result.tzinfo is None:
        return result.replace(tzinfo=UTC)
    return result.astimezone(UTC)


def code(record: FeatureRecord, name: str) -> str | None:
    """Kod z listy kodowej: końcówka odnośnika xlink:href po ostatnim "/" lub "#".

    Np. …/RodzajStrefyPlanistycznejKod/strefaCmentarzy → strefaCmentarzy.
    """
    prop = record.find(name)
    href = (prop.href or "").strip().rstrip("/") if prop is not None else ""
    if not href:
        return None
    result = href[max(href.rfind("/"), href.rfind("#")) + 1 :]
    return result or None


def uuid_value(record: FeatureRecord, name: str) -> uuid.UUID:
    """Wymagany identyfikator UUID (np. ID_IIP punktu adresowego); wielkość liter nie ma znaczenia."""
    value = required(record, name)
    try:
        return uuid.UUID(value)
    except ValueError:
        raise FeatureMappingError(f"Pole {name} nie jest identyfikatorem UUID: {value}.") from None


def _first(record: FeatureRecord, names: tuple[str, ...]) -> tuple[str | None, str]:
    """Wartość pierwszego obecnego pola i jego nazwa; przy braku wszystkich – None i pierwsza nazwa."""
    for name in names:
        value = record.value(name)
        if value is not None:
            return value, name
    return None, names[0]


def _parse_datetime(value: str, name: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise FeatureMappingError(f"Pole {name} nie jest datą i czasem: {value}.") from None
