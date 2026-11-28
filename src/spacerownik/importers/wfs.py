"""Klient WFS 2.0: żądania GetFeature ze stronicowaniem STARTINDEX + COUNT, zapis stron na dysk, ponawianie.

Strona trafia na dysk przez plik tymczasowy i jest sprawdzana przed podmianą, więc przerwane pobieranie
nie zostawia uszkodzonego pliku. Błędy sieci i serwera (5xx) są ponawiane z rosnącym opóźnieniem.
Przeniesienie `WfsClient` z GeoBench.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx2
from lxml import etree

from spacerownik.importers.sources import WfsLayer, WfsSource

# Opóźnienia kolejnych ponowień w sekundach; po wyczerpaniu błąd trafia do wywołującego
RETRY_DELAYS_S = (2.0, 5.0, 15.0)
# Duże strony (tysiące obiektów) usługa potrafi generować kilka minut
HTTP_TIMEOUT_S = 300.0
# Kody HTTP poza 5xx, przy których ponowienie ma sens
_RETRY_STATUS_CODES = frozenset({408, 429})
# Odpowiedź usługi to dane z zewnątrz: bez rozwijania encji i bez sieci
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True)


class WfsError(Exception):
    """Błąd zgłoszony przez usługę (ows:ExceptionReport) albo niespójna odpowiedź; ponawianie nie pomoże."""


def create_http_client() -> httpx2.AsyncClient:
    """Klient HTTP z czasem oczekiwania dopasowanym do dużych stron."""
    return httpx2.AsyncClient(timeout=HTTP_TIMEOUT_S, follow_redirects=True)


def build_get_feature_url(source: WfsSource, layer: WfsLayer, start_index: int, count: int) -> str:
    """Adres żądania GetFeature dla jednej strony warstwy."""
    params = [
        ("SERVICE", "WFS"),
        ("VERSION", source.version),
        ("REQUEST", "GetFeature"),
        ("TYPENAMES", layer.type_name),
        ("SRSNAME", source.srs_name),
        ("COUNT", str(count)),
        ("STARTINDEX", str(start_index)),
    ]
    if source.namespaces:
        params.append(("NAMESPACES", source.namespaces))
    # Stała kolejność obiektów: bez niej kolejne strony mogą gubić lub powtarzać obiekty
    params.append(("SORTBY", layer.sort_by))
    # quote zamiast domyślnego quote_plus: spacja jako %20, jak w GeoBench (Uri.EscapeDataString)
    query = urlencode(params, quote_via=quote)
    if source.extra_query:
        query += "&" + source.extra_query.strip("&?")
    separator = "&" if "?" in source.url else "?"
    return source.url + separator + query


def validate_page(path: str | os.PathLike) -> int:
    """Sprawdza, że plik jest kompletnym FeatureCollection, i zwraca numberReturned.

    Odczyt do końca wykrywa ucięty dokument (`etree.XMLSyntaxError`, ponawiany przez klienta).
    """
    root = None
    events = etree.iterparse(os.fspath(path), events=("start", "end"), resolve_entities=False, no_network=True)
    for event, element in events:
        if root is None:
            root = element
            if _local_name(root) not in ("FeatureCollection", "ExceptionReport"):
                raise WfsError(f"Nieoczekiwana odpowiedź usługi: element {root.tag}.")
        elif event == "end" and element is not root and _local_name(root) == "FeatureCollection":
            # Treść obiektów nie jest tu potrzebna; czyszczenie ogranicza pamięć przy dużych stronach.
            # Korzenia nie czyścimy, bo clear() usunęłoby też atrybut numberReturned
            element.clear()
    _raise_for_exception_report(root)
    return _count_attribute(root, "numberReturned")


class WfsClient:
    """Żądania GetFeature z ponawianiem; `retry_delays` można skrócić w testach."""

    def __init__(self, http: httpx2.AsyncClient, retry_delays: Sequence[float] = RETRY_DELAYS_S) -> None:
        self._http = http
        self._retry_delays = tuple(retry_delays)

    async def number_matched(self, source: WfsSource, layer: WfsLayer) -> int:
        """Liczba obiektów warstwy (numberMatched) z odpowiedzi na żądanie jednego obiektu."""
        url = build_get_feature_url(source, layer, 0, 1)

        async def attempt() -> int:
            response = await self._http.get(url)
            response.raise_for_status()
            root = etree.fromstring(response.content, _PARSER)
            _raise_for_exception_report(root)
            if _local_name(root) != "FeatureCollection":
                raise WfsError(f"Nieoczekiwana odpowiedź usługi: element {root.tag}.")
            return _count_attribute(root, "numberMatched", hint="; stronicowanie wymaga tej liczby")

        return await self._with_retry(attempt)

    async def download_page(self, url: str, path: Path, expected_count: int) -> int:
        """Pobiera stronę do pliku i zwraca liczbę obiektów.

        Mniej obiektów niż `expected_count` oznacza, że serwer obciął stronę, i jest błędem,
        bo import zgubiłby obiekty.
        """

        async def attempt() -> int:
            temp = path.with_name(path.name + ".tmp")
            try:
                async with self._http.stream("GET", url) as response:
                    response.raise_for_status()
                    with temp.open("wb") as file:
                        async for chunk in response.aiter_bytes():
                            file.write(chunk)
                returned = validate_page(temp)
                if returned < expected_count:
                    raise WfsError(
                        f"Serwer zwrócił {returned} obiektów zamiast {expected_count} ({url}). "
                        "Zmniejsz page_size w sources.toml."
                    )
                temp.replace(path)
                return returned
            finally:
                # Po udanej podmianie pliku tymczasowego już nie ma; po błędzie usuwamy niepełny plik
                temp.unlink(missing_ok=True)

        return await self._with_retry(attempt)

    async def _with_retry[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        return await with_retry(operation, self._retry_delays)


async def with_retry[T](operation: Callable[[], Awaitable[T]], delays: Sequence[float] = RETRY_DELAYS_S) -> T:
    """Wykonuje `operation`, ponawiając ją po błędach przejściowych (sieć, 5xx, ucięta odpowiedź) z opóźnieniami
    `delays`; błąd trwały albo błąd ostatniej próby trafia do wywołującego. Wspólne dla WFS i pobierania paczek."""
    for delay in (*delays, None):
        try:
            return await operation()
        except Exception as error:
            if delay is None or not _is_transient(error):
                raise
        await asyncio.sleep(delay)
    raise AssertionError("nieosiągalne: ostatnia próba zwraca wynik albo zgłasza błąd")


def _is_transient(error: Exception) -> bool:
    """Błąd, który może minąć przy kolejnej próbie: sieć, przekroczony czas, przeciążony serwer, ucięta odpowiedź."""
    match error:
        case httpx2.HTTPStatusError():
            status = error.response.status_code
            return status >= 500 or status in _RETRY_STATUS_CODES
        # TransportError obejmuje też przekroczenie czasu (TimeoutException)
        case httpx2.TransportError() | etree.XMLSyntaxError() | OSError():
            return True
    return False


def _local_name(element) -> str:
    return etree.QName(element).localname


def _raise_for_exception_report(root) -> None:
    if _local_name(root) == "ExceptionReport":
        message = " ".join(" ".join(root.itertext()).split())
        raise WfsError(f"Usługa zgłosiła błąd: {message}")


def _count_attribute(root, name: str, hint: str = "") -> int:
    value = root.get(name)
    # WFS 2.0 dopuszcza numberMatched="unknown"
    if value is None or not value.isdigit():
        raise WfsError(f"Usługa nie podaje liczby obiektów ({name} = {value or 'brak'}){hint}.")
    return int(value)
