"""Zamiana geometrii powierzchniowej i punktowej GML na geometrię shapely.

Współrzędne zostają w kolejności i układzie z pliku (bez SRID); kolejność osi i przeliczenie do EPSG:2180
obsługuje moduł `crs`. Obsługiwane: Polygon, Surface (PolygonPatch), MultiSurface, CompositeSurface,
MultiPolygon (GML 2), pierścienie LinearRing oraz Ring z segmentami LineStringSegment, Arc, ArcString i Circle,
a także Point i MultiPoint z jednym punktem (punkty adresowe EMUiA) oraz bryła Solid zamieniana na obrys
(rzut 2D, bryły LoD1 modeli 3D budynków GUGiK). Przy współrzędnych 3D zapamiętywany jest zakres wysokości Z.
Przeniesienie `GmlGeometryParser` z GeoBench.
"""

from dataclasses import dataclass

import shapely
from lxml import etree
from shapely import MultiPolygon, Polygon
from shapely import Point as PointGeometry

from spacerownik.importers.arcs import Point, linearize_arc, linearize_circle

# GML 3.1 (także w CityGML) i GML 3.2 mają przestrzenie nazw zaczynające się tak samo
GML_NAMESPACE_PREFIX = "http://www.opengis.net/gml"

SURFACE_TYPES = frozenset({"Polygon", "Surface", "MultiSurface", "CompositeSurface", "MultiPolygon"})

POINT_TYPES = frozenset({"Point", "MultiPoint"})

SOLID_TYPES = frozenset({"Solid"})

# Ściana bryły o rzucie mniejszym niż to pole (jednostki układu, w PL-1992 m²) jest pionowa i nie wchodzi do obrysu
MIN_FOOTPRINT_FACE_AREA = 0.01

# Typy rozpoznawane jako geometria, żeby nie trafiły do atrybutów obiektu; parser ich nie obsługuje
OTHER_GEOMETRY_TYPES = frozenset(
    {
        "LineString",
        "MultiLineString",
        "Curve",
        "MultiCurve",
        "CompositeCurve",
        "MultiGeometry",
    }
)

GEOMETRY_TYPES = SURFACE_TYPES | POINT_TYPES | SOLID_TYPES | OTHER_GEOMETRY_TYPES


@dataclass(frozen=True)
class SourceGeometry:
    """Geometria odczytana z GML: współrzędne z pliku, srsName z elementu i liczba wyprostowanych łuków.

    `z_min` i `z_max` to zakres trzeciej współrzędnej (wysokości), gdy geometria ma współrzędne 3D.
    """

    geometry: Polygon | MultiPolygon | PointGeometry
    srs_name: str | None
    arc_count: int
    z_min: float | None = None
    z_max: float | None = None


@dataclass
class _ParseState:
    arc_count: int = 0


def is_gml_namespace(namespace: str | None) -> bool:
    return namespace is not None and namespace.startswith(GML_NAMESPACE_PREFIX)


def is_geometry_element(element: etree._Element) -> bool:
    """Element jest geometrią GML (obsługiwaną lub nie)."""
    if not isinstance(element.tag, str):
        return False
    qname = etree.QName(element)
    return is_gml_namespace(qname.namespace) and qname.localname in GEOMETRY_TYPES


def parse_geometry(element: etree._Element) -> SourceGeometry:
    """Geometria punktowa, powierzchniowa albo obrys bryły, zależnie od typu elementu GML."""
    name = _local_name(element)
    if name in POINT_TYPES:
        return parse_point(element)
    if name in SOLID_TYPES:
        return parse_solid(element)
    return parse_surface(element)


def parse_surface(element: etree._Element) -> SourceGeometry:
    """Geometria powierzchniowa z elementu GML; ValueError dla nieobsługiwanej lub uszkodzonej geometrii."""
    state = _ParseState()
    geometry = _parse_surface(element, state)
    return SourceGeometry(geometry, _srs_name(element), state.arc_count, *_z_range(element))


def parse_solid(element: etree._Element) -> SourceGeometry:
    """Obrys bryły Solid: rzut 2D jej powierzchni zewnętrznej i zakres wysokości Z.

    Ściany pionowe mają rzut o zerowym polu i są pomijane; pozostałe powierzchnie (podstawa i dach) są łączone,
    więc dziedziniec bryły zostaje otworem obrysu. Bryła bez powierzchni o niezerowym rzucie daje ValueError.
    """
    if _local_name(element) not in SOLID_TYPES:
        raise ValueError(f"Nieobsługiwany typ bryły GML: {_local_name(element)}.")
    exterior = _gml_children(element, "exterior")
    if not exterior:
        raise ValueError("Bryła bez powierzchni zewnętrznej.")
    state = _ParseState()
    surface = _parse_surface(_first_child(exterior[0]), state)
    faces = [
        face if face.is_valid else shapely.make_valid(face)
        for face in (surface.geoms if isinstance(surface, MultiPolygon) else [surface])
        if face.area >= MIN_FOOTPRINT_FACE_AREA
    ]
    if not faces:
        raise ValueError("Bryła nie ma powierzchni poziomych (rzut obrysu ma zerowe pole).")
    footprint = shapely.unary_union(faces)
    polygons = [part for part in getattr(footprint, "geoms", [footprint]) if isinstance(part, Polygon)]
    if not polygons:
        raise ValueError("Rzut bryły nie zawiera poligonów.")
    return SourceGeometry(_polygon_or_multi(polygons), _srs_name(element), state.arc_count, *_z_range(element))


def parse_point(element: etree._Element) -> SourceGeometry:
    """Punkt z elementu Point albo MultiPoint z jednym punktem; ValueError dla innych lub uszkodzonych."""
    name = _local_name(element)
    if name == "Point":
        point = _parse_point(element)
    elif name == "MultiPoint":
        members = _members(element, "pointMember", "pointMembers")
        # Kolumna w bazie to Point: kilku punktów nie da się zapisać bez utraty danych
        if len(members) != 1:
            raise ValueError(f"MultiPoint ma {len(members)} punktów; obsługiwany jest dokładnie jeden.")
        point = _parse_point(members[0])
    else:
        raise ValueError(f"Nieobsługiwany typ geometrii punktowej GML: {name}.")
    return SourceGeometry(PointGeometry(point), _srs_name(element), 0)


def _srs_name(element: etree._Element) -> str | None:
    # srsName stoi zwykle na elemencie geometrii, ale może też na elemencie zagnieżdżonym
    return next((e.get("srsName") for e in element.iter(etree.Element) if e.get("srsName") is not None), None)


def _parse_point(element: etree._Element) -> Point:
    if _local_name(element) != "Point":
        raise ValueError(f"Nieobsługiwany element punktu GML: {_local_name(element)}.")
    points = _read_coordinates(element)
    if len(points) != 1:
        raise ValueError(f"Punkt ma {len(points)} par współrzędnych zamiast jednej.")
    return points[0]


def _parse_surface(element: etree._Element, state: _ParseState) -> Polygon | MultiPolygon:
    name = _local_name(element)
    if name in ("Polygon", "PolygonPatch"):
        return _parse_polygon(element, state)
    if name == "Surface":
        patches = [patch for container in _gml_children(element, "patches") for patch in _elements(container)]
        return _polygon_or_multi([_parse_polygon(patch, state) for patch in patches])
    if name in ("MultiSurface", "CompositeSurface"):
        members = _members(element, "surfaceMember", "surfaceMembers")
        return _to_multipolygon([_parse_surface(member, state) for member in members])
    if name == "MultiPolygon":
        members = _members(element, "polygonMember", None)
        return _to_multipolygon([_parse_surface(member, state) for member in members])
    raise ValueError(f"Nieobsługiwany typ geometrii GML: {name}.")


def _parse_polygon(element: etree._Element, state: _ParseState) -> Polygon:
    # GML 3: exterior/interior; GML 2: outerBoundaryIs/innerBoundaryIs
    exterior = _gml_children(element, "exterior") + _gml_children(element, "outerBoundaryIs")
    if not exterior:
        raise ValueError("Poligon bez granicy zewnętrznej.")
    shell = _parse_ring(_first_child(exterior[0]), state)
    interiors = _gml_children(element, "interior") + _gml_children(element, "innerBoundaryIs")
    holes = [_parse_ring(_first_child(interior), state) for interior in interiors]
    return Polygon(shell, holes)


def _parse_ring(ring: etree._Element, state: _ParseState) -> list[Point]:
    name = _local_name(ring)
    points: list[Point] = []
    if name == "LinearRing":
        points.extend(_read_coordinates(ring))
    elif name == "Ring":
        for member in _gml_children(ring, "curveMember"):
            _append_curve(_first_child(member), points, state)
    else:
        raise ValueError(f"Nieobsługiwany typ pierścienia GML: {name}.")

    if points and points[0] != points[-1]:
        points.append(points[0])  # pierścień musi być domknięty
    if len(points) < 4:
        raise ValueError(f"Pierścień ma za mało punktów ({len(points)}).")
    return points


def _append_curve(curve: etree._Element, target: list[Point], state: _ParseState) -> None:
    name = _local_name(curve)
    if name == "Curve":
        for segments in _gml_children(curve, "segments"):
            for segment in _elements(segments):
                _append_segment(segment, target, state)
    elif name in ("LineString", "LinearRing"):
        _append_points(target, _read_coordinates(curve))
    elif name == "CompositeCurve":
        for member in _gml_children(curve, "curveMember"):
            _append_curve(_first_child(member), target, state)
    else:
        raise ValueError(f"Nieobsługiwany typ krzywej GML: {name}.")


def _append_segment(segment: etree._Element, target: list[Point], state: _ParseState) -> None:
    name = _local_name(segment)
    points = _read_coordinates(segment)
    if name == "LineStringSegment":
        _append_points(target, points)
    elif name in ("Arc", "ArcString"):
        # Kolejne łuki dzielą punkty końcowe: start, środek, koniec = start następnego łuku, ...
        if len(points) < 3 or len(points) % 2 == 0:
            raise ValueError(f"{name} wymaga nieparzystej liczby punktów (co najmniej 3).")
        for i in range(0, len(points) - 2, 2):
            _append_points(target, linearize_arc(points[i], points[i + 1], points[i + 2]))
            state.arc_count += 1
    elif name == "Circle":
        if len(points) != 3:
            raise ValueError("Circle wymaga dokładnie 3 punktów.")
        _append_points(target, linearize_circle(points[0], points[1], points[2]))
        state.arc_count += 1
    else:
        raise ValueError(f"Nieobsługiwany segment krzywej GML: {name}.")


def _append_points(target: list[Point], points: list[Point]) -> None:
    # Kolejne segmenty dzielą punkt styku, więc pomijamy jego powtórzenie
    start = 1 if target and points and target[-1] == points[0] else 0
    target.extend(points[start:])


def _read_coordinates(element: etree._Element) -> list[Point]:
    pos_list = _gml_children(element, "posList")
    if pos_list:
        return _parse_positions(pos_list[0].text or "", _dimension(pos_list[0]))
    positions = _gml_children(element, "pos")
    if positions:
        return [point for pos in positions for point in _parse_positions(pos.text or "", _dimension(pos))]
    coordinates = _gml_children(element, "coordinates")
    if coordinates:
        return _parse_gml2_coordinates(coordinates[0].text or "")
    raise ValueError(f"Brak współrzędnych w elemencie {_local_name(element)}.")


def _dimension(element: etree._Element) -> int:
    """srsDimension z elementu współrzędnych albo z najbliższego elementu nadrzędnego; domyślnie 2."""
    for candidate in (element, *element.iterancestors()):
        value = candidate.get("srsDimension")
        if value is not None:
            dimension = int(value)
            if dimension < 2:
                raise ValueError(f"Nieprawidłowy wymiar współrzędnych: {dimension}.")
            return dimension
    return 2


def _parse_positions(text: str, dimension: int) -> list[Point]:
    """Pary z listy wartości; przy współrzędnych 3D trzecia wartość (wysokość) jest pomijana."""
    values = [float(value) for value in text.split()]
    if len(values) % dimension != 0:
        raise ValueError(f"Liczba wartości ({len(values)}) nie jest wielokrotnością wymiaru {dimension}.")
    return [(values[i], values[i + 1]) for i in range(0, len(values), dimension)]


def _z_range(element: etree._Element) -> tuple[float | None, float | None]:
    """Najmniejsza i największa trzecia współrzędna z posList i pos o wymiarze co najmniej 3; (None, None) dla 2D."""
    heights: list[float] = []
    for child in element.iter(etree.Element):
        qname = etree.QName(child)
        if qname.localname not in ("posList", "pos") or not is_gml_namespace(qname.namespace):
            continue
        dimension = _dimension(child)
        if dimension < 3:
            continue
        values = (child.text or "").split()
        heights.extend(float(value) for value in values[2::dimension])
    return (min(heights), max(heights)) if heights else (None, None)


def _parse_gml2_coordinates(text: str) -> list[Point]:
    # GML 2: krotki rozdzielone spacją, wartości przecinkiem ("x,y x,y")
    points = []
    for item in text.split():
        values = item.split(",")
        points.append((float(values[0]), float(values[1])))
    return points


def _polygon_or_multi(polygons: list[Polygon]) -> Polygon | MultiPolygon:
    return polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)


def _to_multipolygon(parts: list[Polygon | MultiPolygon]) -> MultiPolygon:
    polygons: list[Polygon] = []
    for part in parts:
        polygons.extend(part.geoms if isinstance(part, MultiPolygon) else [part])
    return MultiPolygon(polygons)


def _local_name(element: etree._Element) -> str:
    return etree.QName(element).localname


def _elements(element: etree._Element) -> list[etree._Element]:
    """Elementy potomne bez komentarzy i instrukcji przetwarzania."""
    return [child for child in element if isinstance(child.tag, str)]


def _gml_children(element: etree._Element, local_name: str) -> list[etree._Element]:
    return [
        child
        for child in _elements(element)
        if etree.QName(child).localname == local_name and is_gml_namespace(etree.QName(child).namespace)
    ]


def _members(element: etree._Element, single_name: str, multiple_name: str | None) -> list[etree._Element]:
    """Geometrie z elementów członkowskich: surfaceMember zawiera jedną, surfaceMembers wiele."""
    result: list[etree._Element] = []
    for child in _elements(element):
        if not is_gml_namespace(etree.QName(child).namespace):
            continue
        name = etree.QName(child).localname
        if name == single_name:
            result.extend(_elements(child)[:1])
        elif name == multiple_name:
            result.extend(_elements(child))
    return result


def _first_child(element: etree._Element) -> etree._Element:
    children = _elements(element)
    if not children:
        raise ValueError(f"Element {_local_name(element)} nie zawiera geometrii.")
    return children[0]
