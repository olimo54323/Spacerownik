"""Testy dróg OSM bez bazy i sieci: odczyt pliku Overpass, sieć drogowa z próbki, reguły atrybutów i pobieranie."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest

from spacerownik.importers.osm import (
    OsmError,
    OverpassBusyError,
    build_query,
    build_road_network,
    direction,
    download_roads,
    passable,
    read_overpass,
    road_classes,
    roads_path,
    speed,
    speed_value,
)
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import OsmSource

SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"
CLASSES = ("motorway", "primary", "tertiary", "residential", "service", "living_street")
SOURCE = OsmSource(url="https://overpass.example.com/api/interpreter", area_relation=2831099, highway=CLASSES)


def _network():
    report = ImportReport()
    return build_road_network(read_overpass(SAMPLE), CLASSES, report), report


def _edges(network) -> dict[tuple[int, int], object]:
    return {(edge.id_drogi, edge.czesc): edge for edge in network.krawedzie}


# --- odczyt pliku ---


def test_sample_is_read_with_nodes_ways_and_relations():
    data = read_overpass(SAMPLE)

    assert (len(data.nodes), len(data.ways), len(data.relations)) == (11, 11, 9)
    assert data.nodes[2] == (19.121, 50.81)
    assert data.ways[0].nodes == (1, 2, 3)
    assert data.relations[2].members[1].type == "way"


@pytest.mark.parametrize(
    ("content", "error", "message"),
    [
        ("<html>Przerwa</html>", OsmError, "nie jest odpowiedzią JSON Overpass"),
        ('{"version": 0.6}', OsmError, "brak listy elements"),
        ('{"elements": [{"type": "node", "id": 1, "lat": 50.8, "lon": 19.1}]}', OsmError, "nie zawiera dróg"),
        ('{"elements": [], "remark": "runtime error: Query timed out"}', OverpassBusyError, "przerwał zapytanie"),
    ],
)
def test_invalid_file_is_reported(tmp_path, content, error, message):
    path = tmp_path / "drogi.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(error, match=message):
        read_overpass(path)


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(OsmError, match="Brak pliku dróg OSM"):
        read_overpass(tmp_path / "brak.json")


# --- sieć drogowa ---


def test_ways_are_split_at_shared_nodes_and_ends():
    network, report = _network()

    assert [node.id_wezla for node in network.wezly] == [1, 2, 3, 4, 5, 7, 9, 10, 11, 12]
    assert sorted(_edges(network)) == [
        (101, 0),
        (101, 1),
        (102, 0),
        (103, 0),
        (104, 0),
        (104, 1),
        (105, 0),
        (106, 0),
        (109, 0),
        (111, 0),
    ]
    edges = _edges(network)
    assert (edges[101, 0].wezel_od, edges[101, 0].wezel_do) == (1, 2)
    # Rondo zamknięte w węźle 3 jest dzielone w węźle 7 (styk z ul. Strefową); węzeł 8 zostaje wewnątrz krawędzi
    assert (edges[104, 0].wezel_od, edges[104, 0].wezel_do) == (3, 7)
    assert (edges[104, 1].wezel_od, edges[104, 1].wezel_do) == (7, 3)
    assert len(edges[104, 1].geom.coords) == 3


def test_skipped_and_rejected_ways_are_counted_in_report():
    _, report = _network()

    # 11 dróg i 9 relacji zakazów
    assert report.read == 20
    assert report.skipped_by_type == {"highway=footway": 1, "area=yes": 1, "zakaz z wyjątkiem dla samochodów": 1}
    assert [(item.id, item.reason) for item in report.rejected] == [
        ("110", "Droga bez geometrii: brak współrzędnych węzłów [99].")
    ]


def test_edge_geometry_is_in_epsg2180_with_length():
    edge = _edges(_network()[0])[101, 0]

    east, north = edge.geom.coords[0]
    assert 500_000 < east < 516_500 and 318_000 < north < 335_500
    # 0,001° długości na szerokości 50,81° to ok. 70,3 m
    assert edge.dlugosc_m == pytest.approx(70.3, abs=0.5)
    assert edge.dlugosc_m == round(edge.geom.length, 2)


def test_edge_attributes_follow_tags():
    edges = _edges(_network()[0])
    attributes = {
        key: (edge.przod, edge.tyl, edge.predkosc_kmh, edge.zrodlo_predkosci, edge.przejazd)
        for key, edge in edges.items()
    }

    assert attributes[101, 0] == (True, True, 50, "maxspeed", True)
    assert attributes[102, 0] == (True, False, 50, "klasa", True)  # oneway=yes
    assert attributes[103, 0] == (True, True, 20, "klasa", False)  # access=private
    assert attributes[104, 0] == (True, False, 50, "klasa", True)  # rondo bez oneway
    assert attributes[105, 0] == (False, True, 50, "klasa", True)  # oneway=-1
    assert attributes[106, 0] == (True, True, 30, "typ", True)  # source:maxspeed=PL:zone30
    assert attributes[109, 0] == (True, False, 140, "klasa", True)  # autostrada bez oneway
    assert attributes[111, 0] == (True, True, 10, "klasa", True)  # access=no, ale motor_vehicle=destination
    assert (edges[101, 0].nazwa, edges[101, 0].numer, edges[101, 0].klasa) == ("Aleja Testowa", "46", "primary")
    assert (edges[103, 0].nazwa, edges[103, 0].numer) == (None, None)


def test_turn_restrictions_via_node_and_way_for_cars_only():
    network, report = _network()

    rows = [
        (row.id_relacji, row.rodzaj, row.droga_od, row.via_wezel, row.via_drogi, row.droga_do) for row in network.zakazy
    ]
    assert rows == [
        (201, "no_left_turn", 101, 2, None, 102),
        (202, "only_straight_on", 101, 2, None, 101),
        (203, "no_u_turn", 102, None, [105], 106),
        # except=bus nie zwalnia samochodów
        (204, "no_right_turn", 104, 3, None, 101),
        # no_entry z dwiema drogami from: wiersz na każdą parę
        (209, "no_entry", 101, 2, None, 102),
        (209, "no_entry", 103, 2, None, 102),
    ]
    warnings = {item.id: item.message for item in report.warnings}
    assert warnings == {
        "206": "Pominięty: zakaz warunkowy (czas, pojazd).",
        "207": "Pominięty: niekompletny (człon poza obszarem albo poza drogami samochodowymi).",
        "208": "Pominięty: zakaz nie dotyczy samochodów osobowych.",
    }


def test_restriction_with_via_node_outside_ways_is_skipped(tmp_path):
    document = json.loads(SAMPLE.read_text(encoding="utf-8"))
    document["elements"].append(
        {
            "type": "relation",
            "id": 210,
            "members": [
                {"type": "way", "ref": 101, "role": "from"},
                {"type": "node", "ref": 9, "role": "via"},
                {"type": "way", "ref": 106, "role": "to"},
            ],
            "tags": {"type": "restriction", "restriction": "no_left_turn"},
        }
    )
    path = tmp_path / "drogi.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    report = ImportReport()

    network = build_road_network(read_overpass(path), CLASSES, report)

    assert 210 not in {row.id_relacji for row in network.zakazy}
    assert report.warnings[-1].message == "Pominięty: drogi from i to nie stykają się z via."


def test_unknown_oneway_value_gives_two_way_edge_with_warning(tmp_path):
    document = json.loads(SAMPLE.read_text(encoding="utf-8"))
    document["elements"][1]["tags"]["oneway"] = "reversible"
    path = tmp_path / "drogi.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    report = ImportReport()

    edges = _edges(build_road_network(read_overpass(path), CLASSES, report))

    assert (edges[102, 0].przod, edges[102, 0].tyl) == (True, True)
    assert report.warnings[0].message == "Nieznana wartość oneway=reversible; droga dwukierunkowa."


# --- reguły atrybutów ---


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "residential"}, (True, True)),
        ({"highway": "residential", "oneway": "yes"}, (True, False)),
        ({"highway": "residential", "oneway": "-1"}, (False, True)),
        ({"highway": "motorway"}, (True, False)),
        ({"highway": "motorway_link"}, (True, False)),
        # Jawne oneway=no wygrywa z domyślnym kierunkiem ronda
        ({"highway": "tertiary", "junction": "roundabout", "oneway": "no"}, (True, True)),
        ({"highway": "tertiary", "junction": "circular"}, (True, False)),
        ({"highway": "residential", "oneway": "alternating"}, None),
    ],
)
def test_direction(tags, expected):
    assert direction(tags) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("50", 50),
        ("30 mph", 48),
        ("PL:urban", 50),
        ("PL:zone30", 30),
        ("PL:living_street", 20),
        ("none", None),
        ("signals", None),
        ("0", None),
        (None, None),
    ],
)
def test_speed_value(text, expected):
    assert speed_value(text) == expected


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "primary", "maxspeed": "70", "maxspeed:type": "PL:urban"}, (70, "maxspeed")),
        ({"highway": "primary", "maxspeed": "none", "maxspeed:type": "PL:rural"}, (90, "typ")),
        ({"highway": "residential", "source:maxspeed": "PL:zone30"}, (30, "typ")),
        ({"highway": "motorway_link"}, (60, "klasa")),
        ({"highway": "service", "service": "parking_aisle"}, (10, "klasa")),
        ({"highway": "service"}, (20, "klasa")),
        ({"highway": "unclassified"}, (50, "klasa")),
    ],
)
def test_speed(tags, expected):
    assert speed(tags) == expected


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({}, True),
        ({"access": "private"}, False),
        ({"access": "no"}, False),
        ({"access": "destination"}, True),
        ({"access": "customers"}, True),
        ({"motor_vehicle": "private"}, False),
        # Bardziej szczegółowy tag rozstrzyga
        ({"access": "no", "motor_vehicle": "yes"}, True),
        ({"access": "yes", "motorcar": "no"}, False),
        ({"vehicle": "private"}, False),
    ],
)
def test_passable(tags, expected):
    assert passable(tags) == expected


def test_road_classes_include_link_variants():
    assert road_classes(("primary", "service")) == {"primary", "primary_link", "service", "service_link"}


# --- pobieranie ---

NO_DELAYS = (0.0, 0.0)


def test_query_asks_for_area_roads_restrictions_and_nodes():
    query = build_query(SOURCE)

    assert query.startswith("[out:json][timeout:300];\narea(3602831099)->.a;\n")
    assert 'way(area.a)["highway"~"^(motorway|primary|tertiary|residential|service|living_street)(_link)?$"]' in query
    assert 'rel(bw.w)["type"="restriction"]' in query
    assert query.endswith("out body;\n.w >;\nout skel qt;\n")


def _download(handler, directory: Path, **options):
    sleeps: list[float] = []
    progress: list[tuple] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def main():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
            return await download_roads(
                http,
                SOURCE,
                directory,
                progress=lambda *step: progress.append(step),
                retry_delays=NO_DELAYS,
                sleep=sleep,
                **options,
            )

    return asyncio.run(main()), sleeps, progress


def test_roads_are_downloaded_with_one_post_request(tmp_path):
    content = SAMPLE.read_bytes()
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=content, headers={"Content-Length": str(len(content))})

    (path, downloaded), sleeps, progress = _download(handler, tmp_path / "osm")

    assert (path, downloaded) == (tmp_path / "osm" / "drogi.json", True)
    assert path == roads_path(SOURCE, tmp_path / "osm")
    assert path.read_bytes() == content
    assert len(requests) == 1 and requests[0].method == "POST"
    assert str(requests[0].url) == SOURCE.url
    assert requests[0].headers["User-Agent"].startswith("Spacerownik")
    assert b"area%283602831099%29" in requests[0].content
    assert progress[-1] == (len(content), len(content))
    assert sleeps == []


def test_existing_file_is_kept_unless_refresh(tmp_path):
    path = tmp_path / "drogi.json"
    path.write_bytes(b"poprzednie dane")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(200, content=SAMPLE.read_bytes())

    (kept, downloaded), _, _ = _download(handler, tmp_path)
    assert (kept, downloaded, calls) == (path, False, [])

    (_, downloaded), _, _ = _download(handler, tmp_path, refresh=True)
    assert downloaded and len(calls) == 1
    assert path.read_bytes() == SAMPLE.read_bytes()


def test_busy_server_is_retried_with_retry_after(tmp_path):
    responses = [
        httpx2.Response(429, headers={"Retry-After": "90"}),
        httpx2.Response(504),
        httpx2.Response(200, content=SAMPLE.read_bytes()),
    ]

    (path, downloaded), sleeps, _ = _download(lambda request: responses.pop(0), tmp_path)

    assert downloaded and path.is_file()
    # Retry-After dłuższy niż przerwa z listy wydłuża czekanie; bez nagłówka – przerwa z listy
    assert sleeps == [90.0, 0.0]


def test_query_timeout_in_response_is_retried_and_last_error_is_reported(tmp_path):
    busy = b'{"elements": [], "remark": "runtime error: Query timed out in \\"query\\""}'
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(200, content=busy)

    with pytest.raises(OverpassBusyError, match="przerwał zapytanie"):
        _download(handler, tmp_path)

    # Trzy próby i ani jednej więcej: serwer jest przeciążony
    assert len(calls) == 3
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", [400, 404])
def test_client_error_is_not_retried(tmp_path, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(status)

    with pytest.raises(httpx2.HTTPStatusError):
        _download(handler, tmp_path)

    assert len(calls) == 1


def test_error_page_keeps_previous_file(tmp_path):
    path = tmp_path / "drogi.json"
    path.write_bytes(SAMPLE.read_bytes())

    with pytest.raises(OsmError, match="nie jest odpowiedzią JSON Overpass"):
        _download(lambda request: httpx2.Response(200, content=b"<html>Przerwa</html>"), tmp_path, refresh=True)

    assert path.read_bytes() == SAMPLE.read_bytes()
    assert sorted(child.name for child in tmp_path.iterdir()) == ["drogi.json"]
