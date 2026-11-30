"""Drogi OpenStreetMap z Overpass API: pobranie jednego pliku dla obszaru i budowa sieci drogowej do tras.

Plik to odpowiedź Overpass w formacie JSON (`out body` dróg i relacji zakazów skrętu oraz `out skel` węzłów dróg);
ten sam format ma eksport "raw OSM data" z Overpass Turbo, więc ręcznie pobrany plik też wystarczy. Topologia
wynika z identyfikatorów węzłów OSM: droga jest dzielona na krawędzie w węzłach wspólnych z innymi drogami i na
końcach, więc połączenia nie zależą od zaokrąglania współrzędnych. Reguły kierunku, prędkości, przejazdu i zakazów
skrętu: notatka E8_rozpoznanie.md w katalogu dokumentów roboczych projektu.

Publiczny serwer Overpass bywa przeciążony, więc pobranie to jedno zapytanie o cały obszar, najwyżej trzy próby
z długimi przerwami (z poszanowaniem nagłówka Retry-After), a gotowy plik bez `refresh` nie jest pobierany ponownie.
"""

import asyncio
import json
import os
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
from shapely import LineString, Point

from spacerownik.importers.crs import AxisOrder, to_epsg2180
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import OsmSource

# Katalog pobranych danych OSM (podmontowany w kontenerze jak cała data/, poza gitem)
DEFAULT_OSM_DIR = Path("data/osm")
# Obszar Overpass z relacji: 3600000000 + identyfikator relacji
OVERPASS_AREA_OFFSET = 3_600_000_000
WGS84_EPSG = 4326

# Przerwy między próbami pobrania w sekundach: długie, żeby nie dokładać obciążenia przeciążonemu serwerowi
RETRY_DELAYS_S = (60.0, 120.0)
# Najdłuższa przerwa z nagłówka Retry-After
MAX_RETRY_AFTER_S = 600.0
# Kody HTTP przeciążenia serwera, przy których ponowienie ma sens
_RETRY_STATUS_CODES = frozenset({429, 502, 503, 504})
# Zapas czasu klienta ponad limit zapytania po stronie serwera (kolejka, przesłanie odpowiedzi)
_CLIENT_TIMEOUT_MARGIN_S = 120.0
# Overpass prosi o nagłówek identyfikujący program
USER_AGENT = "Spacerownik (https://github.com/olimo54323/Spacerownik)"

# --- reguły atrybutów dróg ---

_ONEWAY_FORWARD = frozenset({"yes", "true", "1"})
_ONEWAY_BACKWARD = frozenset({"-1", "reverse"})
_ONEWAY_NO = frozenset({"no", "false", "0"})
# Bez tagu oneway jednokierunkowe są ronda i autostrady (kierunek zgodny z kolejnością węzłów)
_IMPLIED_ONEWAY_JUNCTIONS = frozenset({"roundabout", "circular"})
_IMPLIED_ONEWAY_CLASSES = frozenset({"motorway", "motorway_link"})

# Prędkości z typu ograniczenia (maxspeed:type, source:maxspeed albo wartość maxspeed), km/h
SPEED_TYPES: Mapping[str, int] = {
    "PL:urban": 50,
    "PL:rural": 90,
    "PL:expressway": 120,
    "PL:motorway": 140,
    "PL:living_street": 20,
}
_SPEED_ZONE = re.compile(r"^PL:zone(\d+)$")
_SPEED_MPH = re.compile(r"^(\d+(?:\.\d+)?)\s*mph$")
_KMH_PER_MPH = 1.609344
# Prędkości domyślne klas dróg w mieście, gdy droga nie ma ograniczenia ani jego typu
CLASS_SPEEDS: Mapping[str, int] = {"motorway": 140, "motorway_link": 60, "living_street": 20, "service": 20}
DEFAULT_SPEED_KMH = 50
# Drogi serwisowe przy budynkach i na parkingach
SLOW_SERVICE_SPEED_KMH = 10
_SLOW_SERVICES = frozenset({"parking_aisle", "driveway"})
MAX_SPEED_KMH = 250

# Tagi dostępu od najbardziej szczegółowego; pierwszy obecny rozstrzyga
_ACCESS_KEYS = ("motorcar", "motor_vehicle", "vehicle", "access")
# Wartości zamykające przejazd; destination, customers, delivery i podobne przejazd dopuszczają
_NO_ACCESS = frozenset({"no", "private", "agricultural", "forestry", "military"})

# Rodzaje relacji type=restriction obsługiwane przez wyszukiwanie tras
TURN_RESTRICTIONS = frozenset(
    {
        "no_left_turn",
        "no_right_turn",
        "no_straight_on",
        "no_u_turn",
        "no_entry",
        "no_exit",
        "only_left_turn",
        "only_right_turn",
        "only_straight_on",
        "only_u_turn",
    }
)
# Wartości except, które zwalniają samochód osobowy z zakazu
_EXCEPT_CARS = frozenset({"motorcar", "motor_vehicle"})

NAME_MAX_LENGTH = 255
REF_MAX_LENGTH = 100


class OsmError(ValueError):
    """Plik dróg OSM jest błędny albo niepełny (nie JSON Overpass, bez dróg, bez węzłów)."""


class OverpassBusyError(OsmError):
    """Serwer Overpass przerwał zapytanie (limit czasu albo pamięci); ponowienie może pomóc."""


# --- dane z pliku Overpass ---


@dataclass(frozen=True)
class OsmWay:
    id: int
    nodes: tuple[int, ...]
    tags: dict[str, str]


@dataclass(frozen=True)
class OsmMember:
    type: str
    ref: int
    role: str


@dataclass(frozen=True)
class OsmRelation:
    id: int
    members: tuple[OsmMember, ...]
    tags: dict[str, str]


@dataclass
class OverpassData:
    """Elementy odpowiedzi Overpass: współrzędne węzłów (długość, szerokość), drogi i relacje."""

    nodes: dict[int, tuple[float, float]] = field(default_factory=dict)
    ways: list[OsmWay] = field(default_factory=list)
    relations: list[OsmRelation] = field(default_factory=list)


def read_overpass(path: str | os.PathLike) -> OverpassData:
    """Czyta plik odpowiedzi Overpass; plik bez listy elementów albo bez dróg zgłasza `OsmError`, a odpowiedź
    przerwana po stronie serwera (pole remark z błędem) – `OverpassBusyError`."""
    path = Path(path)
    try:
        with path.open("rb") as file:
            document = json.load(file)
    except FileNotFoundError as error:
        raise OsmError(f"Brak pliku dróg OSM: {path}") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise OsmError(f"Plik {path} nie jest odpowiedzią JSON Overpass: {error}") from error
    if not isinstance(document, dict) or not isinstance(document.get("elements"), list):
        raise OsmError(f"Plik {path} nie jest odpowiedzią JSON Overpass (brak listy elements).")
    remark = document.get("remark")
    if isinstance(remark, str) and "error" in remark.lower():
        raise OverpassBusyError(f"Overpass przerwał zapytanie: {remark}")

    data = OverpassData()
    for element in document["elements"]:
        match element.get("type"):
            case "node" if "lat" in element and "lon" in element:
                data.nodes[element["id"]] = (float(element["lon"]), float(element["lat"]))
            case "way":
                data.ways.append(OsmWay(element["id"], tuple(element.get("nodes", ())), element.get("tags", {})))
            case "relation":
                members = tuple(
                    OsmMember(member["type"], member["ref"], member.get("role", ""))
                    for member in element.get("members", ())
                )
                data.relations.append(OsmRelation(element["id"], members, element.get("tags", {})))
    if not data.ways:
        raise OsmError(f"Plik {path} nie zawiera dróg.")
    return data


# --- sieć drogowa ---


@dataclass(frozen=True)
class DrogaWezel:
    """Węzeł grafu: skrzyżowanie albo koniec drogi (identyfikator węzła OSM, punkt w EPSG:2180)."""

    id_wezla: int
    geom: Point


@dataclass(frozen=True)
class DrogaKrawedz:
    """Odcinek drogi OSM między dwoma węzłami grafu; `przod` – jazda od `wezel_od` do `wezel_do`, `tyl` – odwrotnie."""

    id_drogi: int
    # Numer odcinka w drodze, od 0 w kolejności węzłów
    czesc: int
    wezel_od: int
    wezel_do: int
    klasa: str
    nazwa: str | None
    numer: str | None
    przod: bool
    tyl: bool
    predkosc_kmh: int
    # maxspeed (ograniczenie), typ (maxspeed:type, source:maxspeed) albo klasa (domyślna klasy drogi)
    zrodlo_predkosci: str
    # False: zakaz ruchu samochodów (access, motor_vehicle… = no, private); krawędź poza wyszukiwaniem tras
    przejazd: bool
    dlugosc_m: float
    geom: LineString


@dataclass(frozen=True)
class DrogaZakaz:
    """Zakaz albo nakaz skrętu: wjazd z drogi `droga_od` przez węzeł albo drogi `via` na drogę `droga_do`."""

    id_relacji: int
    rodzaj: str
    droga_od: int
    via_wezel: int | None
    via_drogi: list[int] | None
    droga_do: int


@dataclass
class RoadNetwork:
    wezly: list[DrogaWezel]
    krawedzie: list[DrogaKrawedz]
    zakazy: list[DrogaZakaz]


@dataclass(frozen=True)
class RoadSummary:
    """Liczby zapisanych wierszy sieci drogowej."""

    wezly: int
    krawedzie: int
    zakazy: int

    def __str__(self) -> str:
        return f"węzły {self.wezly}, krawędzie {self.krawedzie}, zakazy skrętu {self.zakazy}"


def road_classes(highway: Iterable[str]) -> frozenset[str]:
    """Klasy highway z wariantami _link."""
    classes = tuple(highway)
    return frozenset(classes) | {f"{name}_link" for name in classes}


def build_road_network(data: OverpassData, highway: Iterable[str], report: ImportReport) -> RoadNetwork:
    """Węzły, krawędzie i zakazy skrętu z danych Overpass.

    Drogi innych klas i wielokąty (`area=yes`) są pomijane, drogi bez współrzędnych węzłów – odrzucane. Do
    `report.read` wchodzą drogi i relacje zakazów, a pominięte zakazy (niekompletne, warunkowe, nie dla samochodów)
    trafiają do ostrzeżeń.
    """
    allowed = road_classes(highway)
    ways: list[OsmWay] = []
    for way in data.ways:
        report.read += 1
        klasa = way.tags.get("highway")
        if klasa not in allowed:
            report.skip(f"highway={klasa}")
            continue
        if way.tags.get("area") == "yes":
            report.skip("area=yes")
            continue
        missing = [node for node in way.nodes if node not in data.nodes]
        if len(way.nodes) < 2 or missing:
            reason = f"brak współrzędnych węzłów {missing[:3]}" if missing else "mniej niż dwa węzły"
            report.reject("way", str(way.id), f"Droga bez geometrii: {reason}.")
            continue
        ways.append(way)

    uses = Counter(node for way in ways for node in way.nodes)
    graph_nodes = {node for node, count in uses.items() if count > 1}
    graph_nodes.update(end for way in ways for end in (way.nodes[0], way.nodes[-1]))
    coordinates = _project(data.nodes, uses)

    krawedzie: list[DrogaKrawedz] = []
    for way in ways:
        krawedzie.extend(_split_way(way, graph_nodes, coordinates, report))
    wezly = [DrogaWezel(node, Point(coordinates[node])) for node in sorted(graph_nodes)]
    zakazy = build_restrictions(data.relations, {way.id: way for way in ways}, report)
    return RoadNetwork(wezly, krawedzie, zakazy)


def _project(nodes: Mapping[int, tuple[float, float]], used: Iterable[int]) -> dict[int, tuple[float, float]]:
    """Współrzędne użytych węzłów w EPSG:2180 (wschód, północ), przeliczone jednym wywołaniem."""
    ids = list(used)
    if not ids:
        return {}
    eastings, northings = to_epsg2180(
        [nodes[node][0] for node in ids], [nodes[node][1] for node in ids], WGS84_EPSG, AxisOrder.EAST_NORTH
    )
    return {node: (float(east), float(north)) for node, east, north in zip(ids, eastings, northings, strict=True)}


def _split_way(
    way: OsmWay, graph_nodes: set[int], coordinates: Mapping[int, tuple[float, float]], report: ImportReport
) -> Iterable[DrogaKrawedz]:
    """Krawędzie drogi podzielonej w węzłach grafu, z atrybutami całej drogi."""
    tags = way.tags
    kierunek = direction(tags)
    if kierunek is None:
        report.warn("way", str(way.id), f"Nieznana wartość oneway={tags.get('oneway')}; droga dwukierunkowa.")
        kierunek = (True, True)
    predkosc, zrodlo = speed(tags)
    przejazd = passable(tags)
    nazwa = _limited(tags.get("name"), NAME_MAX_LENGTH)
    numer = _limited(tags.get("ref"), REF_MAX_LENGTH)
    czesc = 0
    start = 0
    for index in range(1, len(way.nodes)):
        if way.nodes[index] not in graph_nodes:
            continue
        line = LineString([coordinates[node] for node in way.nodes[start : index + 1]])
        if line.length > 0:
            yield DrogaKrawedz(
                id_drogi=way.id,
                czesc=czesc,
                wezel_od=way.nodes[start],
                wezel_do=way.nodes[index],
                klasa=tags["highway"],
                nazwa=nazwa,
                numer=numer,
                przod=kierunek[0],
                tyl=kierunek[1],
                predkosc_kmh=predkosc,
                zrodlo_predkosci=zrodlo,
                przejazd=przejazd,
                dlugosc_m=round(line.length, 2),
                geom=line,
            )
            czesc += 1
        else:
            report.warn("way", str(way.id), f"Pominięty odcinek zerowej długości przy węźle {way.nodes[index]}.")
        start = index


def direction(tags: Mapping[str, str]) -> tuple[bool, bool] | None:
    """Kierunki jazdy (przód, tył) względem kolejności węzłów; None dla nieznanej wartości oneway."""
    value = tags.get("oneway")
    if value is None:
        implied = tags.get("junction") in _IMPLIED_ONEWAY_JUNCTIONS or tags.get("highway") in _IMPLIED_ONEWAY_CLASSES
        return (True, False) if implied else (True, True)
    if value in _ONEWAY_FORWARD:
        return True, False
    if value in _ONEWAY_BACKWARD:
        return False, True
    if value in _ONEWAY_NO:
        return True, True
    return None


def speed(tags: Mapping[str, str]) -> tuple[int, str]:
    """Prędkość w km/h i jej źródło: maxspeed, potem typ ograniczenia, na końcu domyślna klasy drogi."""
    value = speed_value(tags.get("maxspeed"))
    if value is not None:
        return value, "maxspeed"
    for key in ("maxspeed:type", "source:maxspeed"):
        value = speed_value(tags.get(key))
        if value is not None:
            return value, "typ"
    klasa = tags.get("highway")
    if klasa == "service" and tags.get("service") in _SLOW_SERVICES:
        return SLOW_SERVICE_SPEED_KMH, "klasa"
    return CLASS_SPEEDS.get(klasa, DEFAULT_SPEED_KMH), "klasa"


def speed_value(text: str | None) -> int | None:
    """Prędkość z wartości tagu: liczba km/h, "N mph", typ (PL:urban…) albo strefa (PL:zone30); inne – None."""
    if not text:
        return None
    text = text.strip()
    if text.isdigit():
        value = int(text)
    elif match := _SPEED_MPH.match(text):
        value = round(float(match.group(1)) * _KMH_PER_MPH)
    elif text in SPEED_TYPES:
        value = SPEED_TYPES[text]
    elif match := _SPEED_ZONE.match(text):
        value = int(match.group(1))
    else:
        return None
    return value if 0 < value <= MAX_SPEED_KMH else None


def passable(tags: Mapping[str, str]) -> bool:
    """Czy samochód osobowy może jechać drogą: rozstrzyga najbardziej szczegółowy obecny tag dostępu."""
    for key in _ACCESS_KEYS:
        value = tags.get(key)
        if value is not None:
            return value.split(";")[0].strip() not in _NO_ACCESS
    return True


def build_restrictions(
    relations: Iterable[OsmRelation], ways: Mapping[int, OsmWay], report: ImportReport
) -> list[DrogaZakaz]:
    """Zakazy i nakazy skrętu dla samochodów; relacja z kilkoma drogami from/to daje wiersz na każdą parę."""
    rows: list[DrogaZakaz] = []
    for relation in relations:
        if relation.tags.get("type") != "restriction":
            continue
        report.read += 1
        rows.extend(_restriction_rows(relation, ways, report))
    return rows


def _restriction_rows(relation: OsmRelation, ways: Mapping[int, OsmWay], report: ImportReport) -> list[DrogaZakaz]:
    tags = relation.tags
    id_ = str(relation.id)
    rodzaj = tags.get("restriction") or tags.get("restriction:motorcar") or tags.get("restriction:motor_vehicle")
    if rodzaj is None:
        conditional = any(key.endswith(":conditional") for key in tags)
        reason = "zakaz warunkowy (czas, pojazd)" if conditional else "zakaz nie dotyczy samochodów osobowych"
        report.warn("relation", id_, f"Pominięty: {reason}.")
        return []
    if rodzaj not in TURN_RESTRICTIONS:
        report.warn("relation", id_, f"Pominięty: nieznany rodzaj zakazu {rodzaj}.")
        return []
    if {value.strip() for value in tags.get("except", "").split(";")} & _EXCEPT_CARS:
        report.skip("zakaz z wyjątkiem dla samochodów")
        return []

    from_ways = [member.ref for member in relation.members if member.role == "from" and member.type == "way"]
    to_ways = [member.ref for member in relation.members if member.role == "to" and member.type == "way"]
    via_nodes = [member.ref for member in relation.members if member.role == "via" and member.type == "node"]
    via_ways = [member.ref for member in relation.members if member.role == "via" and member.type == "way"]
    members = from_ways + to_ways + via_ways
    complete = (
        from_ways
        and to_ways
        and ((len(via_nodes) == 1 and not via_ways) or (not via_nodes and via_ways))
        and all(ref in ways for ref in members)
    )
    if not complete:
        report.warn("relation", id_, "Pominięty: niekompletny (człon poza obszarem albo poza drogami samochodowymi).")
        return []
    if via_nodes:
        connected = all(via_nodes[0] in ways[ref].nodes for ref in from_ways + to_ways)
    else:
        via_chain = {node for ref in via_ways for node in ways[ref].nodes}
        connected = all(via_chain.intersection(ways[ref].nodes) for ref in from_ways + to_ways)
    if not connected:
        report.warn("relation", id_, "Pominięty: drogi from i to nie stykają się z via.")
        return []
    via_wezel = via_nodes[0] if via_nodes else None
    pairs = dict.fromkeys((from_way, to_way) for from_way in from_ways for to_way in to_ways)
    return [
        DrogaZakaz(relation.id, rodzaj, from_way, via_wezel, list(via_ways) or None, to_way)
        for from_way, to_way in pairs
    ]


def _limited(value: str | None, length: int) -> str | None:
    return value[:length] if value else None


# --- pobieranie z Overpass ---

# Postęp pobierania: bajty pobrane i wszystkie (None, gdy serwer nie podaje Content-Length)
DownloadProgress = Callable[[int, int | None], None]


def build_query(source: OsmSource) -> str:
    """Zapytanie Overpass QL: drogi samochodowe obszaru, relacje zakazów skrętu tych dróg i węzły dróg."""
    classes = "|".join(source.highway)
    return (
        f"[out:json][timeout:{source.timeout_s}];\n"
        f"area({OVERPASS_AREA_OFFSET + source.area_relation})->.a;\n"
        f'way(area.a)["highway"~"^({classes})(_link)?$"]->.w;\n'
        'rel(bw.w)["type"="restriction"]->.r;\n'
        "(.w; .r;);\n"
        "out body;\n"
        ".w >;\n"
        "out skel qt;\n"
    )


def roads_path(source: OsmSource, directory: str | os.PathLike = DEFAULT_OSM_DIR) -> Path:
    """Ścieżka pliku dróg w katalogu danych OSM (data/osm/drogi.json)."""
    return Path(directory) / source.file_name


async def download_roads(
    http: httpx2.AsyncClient,
    source: OsmSource,
    directory: str | os.PathLike = DEFAULT_OSM_DIR,
    *,
    refresh: bool = False,
    progress: DownloadProgress | None = None,
    retry_delays: Sequence[float] = RETRY_DELAYS_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[Path, bool]:
    """Pobiera drogi obszaru jednym zapytaniem do pliku; zwraca ścieżkę i to, czy plik został pobrany.

    Istniejący plik zostaje (chyba że `refresh`). Odpowiedź trafia na dysk przez plik tymczasowy i przed podmianą
    jest sprawdzana jak przy imporcie, więc strona błędu nie nadpisze poprzednich danych. Przeciążenie serwera
    (429, 502–504, przerwane zapytanie) i błędy sieci są ponawiane po `retry_delays`, a gdy serwer poda dłuższy
    Retry-After – po nim.
    """
    path = roads_path(source, directory)
    if path.is_file() and not refresh:
        return path, False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    query = build_query(source)
    timeout = source.timeout_s + _CLIENT_TIMEOUT_MARGIN_S

    async def attempt() -> None:
        try:
            request = http.stream(
                "POST", source.url, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=timeout
            )
            async with request as response:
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
            read_overpass(temp)
            temp.replace(path)
        finally:
            # Po udanej podmianie pliku tymczasowego już nie ma; po błędzie usuwamy niepełny plik
            temp.unlink(missing_ok=True)

    for delay in (*retry_delays, None):
        try:
            await attempt()
            return path, True
        except Exception as error:
            if delay is None or not _is_transient(error):
                raise
            await sleep(max(delay, _retry_after(error)))
    raise AssertionError("nieosiągalne: ostatnia próba zwraca wynik albo zgłasza błąd")


def _is_transient(error: Exception) -> bool:
    match error:
        case httpx2.HTTPStatusError():
            return error.response.status_code in _RETRY_STATUS_CODES
        case httpx2.TransportError() | OverpassBusyError():
            return True
    return False


def _retry_after(error: Exception) -> float:
    """Przerwa z nagłówka Retry-After (sekundy), ograniczona do `MAX_RETRY_AFTER_S`; 0, gdy brak."""
    if isinstance(error, httpx2.HTTPStatusError):
        value = error.response.headers.get("Retry-After", "")
        if value.isdigit():
            return min(float(value), MAX_RETRY_AFTER_S)
    return 0.0
