"""Graf sieci drogowej w pamięci: łuki skierowane, zakazy skrętu, składowe spójności i indeks przestrzenny.

Łuk to krawędź drogi (spacerownik.droga_krawedz) w jednym dozwolonym kierunku. Wyszukiwanie tras idzie po łukach
(stan = łuk wejściowy), bo zakaz skrętu zależy od tego, skąd się przyjechało:
- zakaz przez węzeł (`no_*`) zabrania pary łuków: z drogi `from` do węzła via i z węzła via na drogę `to`;
- nakaz przez węzeł (`only_*`) zostawia z łuku drogi `from` tylko łuki drogi `to`;
- zakaz przez drogi (via = drogi) jest "obserwowany": wjazd z drogi `from` na drogę via go uruchamia, jazda drogami
  via go podtrzymuje, a wyjazd z nich rozstrzyga (`no_*` – nie na `to`, `only_*` – tylko na `to`).
Zawracanie na tej samej krawędzi jest dozwolone tylko w ślepym końcu drogi.

Graf powstaje z wierszy (`build`), więc testy nie potrzebują bazy; `load_graph` czyta je z bazy, a `GraphCache`
trzyma graf w pamięci procesu i wczytuje go ponownie, gdy sieć w bazie się zmieni (nowy import dróg).
"""

import threading
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

import psycopg
import shapely
from shapely import STRtree

from spacerownik.importers.osm import DrogaKrawedz, DrogaZakaz

# Prędkość w km/h na m/s
_KMH_TO_MS = 1 / 3.6


@dataclass(frozen=True)
class Arc:
    """Krawędź w jednym kierunku jazdy; `length_m` to długość geometrii, a `time_s` – czas przejazdu."""

    index: int
    edge: int
    forward: bool
    start: int
    end: int
    way: int
    length_m: float
    time_s: float


@dataclass(frozen=True)
class WayRestriction:
    """Zakaz albo nakaz skrętu przez drogi (via = drogi), obserwowany w stanie wyszukiwania."""

    only: bool
    from_way: int
    via_ways: frozenset[int]
    to_way: int


@dataclass
class RoadGraph:
    """Sieć drogowa do wyszukiwania tras; budowana przez `build`."""

    # Krawędzie przejezdne (przejazd = true); łuki wskazują je numerem na tej liście
    edges: list[DrogaKrawedz] = field(default_factory=list)
    arcs: list[Arc] = field(default_factory=list)
    # Łuki krawędzi (jeden albo dwa kierunki)
    edge_arcs: list[list[int]] = field(default_factory=list)
    # Łuki wychodzące z węzła
    out_arcs: dict[int, list[int]] = field(default_factory=dict)
    # Współrzędne węzłów (EPSG:2180)
    nodes: dict[int, tuple[float, float]] = field(default_factory=dict)
    # Zakazy przez węzeł: zabronione pary (łuk wejściowy, łuk wyjściowy) i łuki dozwolone po nakazie
    banned: set[tuple[int, int]] = field(default_factory=set)
    only: dict[int, frozenset[int]] = field(default_factory=dict)
    # Zakazy przez drogi i ich uruchomienie przejazdem (droga from, droga via)
    way_restrictions: list[WayRestriction] = field(default_factory=list)
    watch_starts: dict[tuple[int, int], list[int]] = field(default_factory=dict)
    # Największa prędkość w m/s (heurystyka A* przy metryce czasu)
    max_speed_ms: float = 0.0
    # Krawędzie największej składowej spójności i ich indeks przestrzenny (przyciąganie punktów)
    snap_edges: list[int] = field(default_factory=list)
    snap_tree: STRtree | None = None

    @classmethod
    def build(cls, krawedzie: Iterable[DrogaKrawedz], zakazy: Iterable[DrogaZakaz] = ()) -> RoadGraph:
        graph = cls()
        graph.edges = [edge for edge in krawedzie if edge.przejazd]
        out_arcs: dict[int, list[int]] = defaultdict(list)
        for index, edge in enumerate(graph.edges):
            graph.nodes[edge.wezel_od] = edge.geom.coords[0][:2]
            graph.nodes[edge.wezel_do] = edge.geom.coords[-1][:2]
            length = edge.geom.length
            speed = edge.predkosc_kmh * _KMH_TO_MS
            graph.max_speed_ms = max(graph.max_speed_ms, speed)
            arcs = []
            for forward, allowed in ((True, edge.przod), (False, edge.tyl)):
                if not allowed:
                    continue
                start, end = (edge.wezel_od, edge.wezel_do) if forward else (edge.wezel_do, edge.wezel_od)
                arc = Arc(len(graph.arcs), index, forward, start, end, edge.id_drogi, length, length / speed)
                graph.arcs.append(arc)
                out_arcs[start].append(arc.index)
                arcs.append(arc.index)
            graph.edge_arcs.append(arcs)
        graph.out_arcs = dict(out_arcs)
        graph._add_restrictions(zakazy)
        graph._index_largest_component()
        return graph

    def _add_restrictions(self, zakazy: Iterable[DrogaZakaz]) -> None:
        ending: dict[tuple[int, int], list[int]] = defaultdict(list)
        starting: dict[tuple[int, int], list[int]] = defaultdict(list)
        for arc in self.arcs:
            ending[arc.way, arc.end].append(arc.index)
            starting[arc.way, arc.start].append(arc.index)
        only: dict[int, set[int]] = defaultdict(set)
        watch_starts: dict[tuple[int, int], list[int]] = defaultdict(list)
        for zakaz in zakazy:
            is_only = zakaz.rodzaj.startswith("only_")
            if zakaz.via_wezel is not None:
                incoming = ending.get((zakaz.droga_od, zakaz.via_wezel), [])
                outgoing = starting.get((zakaz.droga_do, zakaz.via_wezel), [])
                # Droga to poza grafem (np. prywatna): nakaz bez dozwolonego wyjazdu zablokowałby skrzyżowanie
                if not incoming or not outgoing:
                    continue
                for arc_in in incoming:
                    if is_only:
                        only[arc_in].update(outgoing)
                    else:
                        self.banned.update((arc_in, arc_out) for arc_out in outgoing)
            elif zakaz.via_drogi:
                restriction = WayRestriction(is_only, zakaz.droga_od, frozenset(zakaz.via_drogi), zakaz.droga_do)
                self.way_restrictions.append(restriction)
                for via_way in restriction.via_ways:
                    watch_starts[zakaz.droga_od, via_way].append(len(self.way_restrictions) - 1)
        self.only = {arc: frozenset(allowed) for arc, allowed in only.items()}
        self.watch_starts = dict(watch_starts)

    def _index_largest_component(self) -> None:
        """Krawędzie największej składowej spójności (bez kierunków) z indeksem przestrzennym: punkt przyciągnięty
        do wyspy (parking odcięty granicą gminy) dawałby trasy nie do wyznaczenia."""
        parent: dict[int, int] = {}

        def find(node: int) -> int:
            parent.setdefault(node, node)
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        for edge in self.edges:
            parent[find(edge.wezel_od)] = find(edge.wezel_do)
        sizes: dict[int, int] = defaultdict(int)
        for node in list(parent):
            sizes[find(node)] += 1
        if not sizes:
            return
        largest = max(sizes, key=sizes.__getitem__)
        self.snap_edges = [index for index, edge in enumerate(self.edges) if find(edge.wezel_od) == largest]
        self.snap_tree = STRtree([self.edges[index].geom for index in self.snap_edges])

    def step(self, arc_in: int, watch: frozenset[int], arc_out: int) -> frozenset[int] | None:
        """Przejście z łuku `arc_in` na łuk `arc_out` (w węźle końcowym `arc_in`): nowe obserwowane zakazy przez
        drogi albo None, gdy przejście jest zabronione."""
        if (arc_in, arc_out) in self.banned:
            return None
        allowed = self.only.get(arc_in)
        if allowed is not None and arc_out not in allowed:
            return None
        incoming, outgoing = self.arcs[arc_in], self.arcs[arc_out]
        # Zawracanie na tej samej krawędzi tylko w ślepym końcu
        if outgoing.edge == incoming.edge and outgoing.forward != incoming.forward:
            if len(self.out_arcs.get(incoming.end, ())) > 1:
                return None
        next_watch = set()
        for restriction_index in watch:
            restriction = self.way_restrictions[restriction_index]
            if outgoing.way in restriction.via_ways:
                next_watch.add(restriction_index)
            elif restriction.only != (outgoing.way == restriction.to_way):
                # Wyjazd z dróg via: no_* zabrania drogi to, only_* – każdej innej
                return None
        if incoming.way != outgoing.way:
            next_watch.update(self.watch_starts.get((incoming.way, outgoing.way), ()))
        return frozenset(next_watch)


def load_graph(conn: psycopg.Connection) -> RoadGraph:
    """Graf z tabel sieci drogowej (tylko krawędzie przejezdne)."""
    rows = conn.execute(
        "SELECT id_drogi, czesc, wezel_od, wezel_do, klasa, nazwa, numer, przod, tyl, predkosc_kmh,"
        " zrodlo_predkosci, przejazd, dlugosc_m, ST_AsBinary(geom) FROM spacerownik.droga_krawedz WHERE przejazd"
        " ORDER BY id_drogi, czesc"
    ).fetchall()
    krawedzie = [DrogaKrawedz(*row[:12], float(row[12]), shapely.from_wkb(bytes(row[13]))) for row in rows]
    zakazy = [
        DrogaZakaz(*row)
        for row in conn.execute(
            "SELECT id_relacji, rodzaj, droga_od, via_wezel, via_drogi, droga_do FROM spacerownik.droga_zakaz"
        )
    ]
    return RoadGraph.build(krawedzie, zakazy)


# Sygnatura sieci: zmienia się po każdym imporcie, który zmienia krawędzie albo zakazy
_SIGNATURE_QUERY = (
    "SELECT count(*), coalesce(sum(id_drogi), 0), (SELECT count(*) FROM spacerownik.droga_zakaz)"
    " FROM spacerownik.droga_krawedz"
)


def network_signature(conn: psycopg.Connection) -> tuple:
    return tuple(conn.execute(_SIGNATURE_QUERY).fetchone())


class GraphCache:
    """Graf w pamięci procesu (wczytanie trwa około sekundy), wczytywany ponownie po zmianie sieci w bazie."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._signature: tuple | None = None
        self._graph: RoadGraph | None = None

    def get(self, conn: psycopg.Connection) -> RoadGraph:
        signature = network_signature(conn)
        with self._lock:
            if self._graph is None or signature != self._signature:
                self._graph = load_graph(conn)
                self._signature = signature
            return self._graph
