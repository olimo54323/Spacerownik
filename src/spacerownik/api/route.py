"""Endpoint trasy samochodowej przez przystanki: POST /api/route.

Punkty przychodzą w WGS 84 (EPSG:4326), są przeliczane do układu bazy (EPSG:2180) i przyciągane do dróg największej
składowej sieci; geometrie odcinków wracają w GeoJSON w WGS 84. Graf sieci drogowej trzyma `GraphCache` (wczytanie
z bazy przy pierwszym żądaniu i po zmianie sieci). Wyznaczenie trasy z 25 przystankami zajmuje kilka sekund, więc
naraz liczy się jedna trasa – drugie żądanie w tym czasie dostaje 409. Błędy wyznaczania (punkt za daleko od drogi,
brak przejazdu, brak sieci) dają 422 z komunikatem, a niedostępną bazę zamienia na 503 obsługa błędów w `app.py`.
"""

import threading
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field
from pyproj import Transformer

from spacerownik.api.deps import DB_TIMEOUT_S, get_graph_cache, get_pool
from spacerownik.importers.crs import TARGET_EPSG, AxisOrder, to_epsg2180
from spacerownik.routing.graph import GraphCache, RoadGraph
from spacerownik.routing.search import Metric, Route, RoutingError, Snap, SnapError, snap
from spacerownik.routing.stops import MAX_STOPS, Ending, OrderMethod, plan_stops

router = APIRouter(prefix="/api", tags=["route"])

WGS84_EPSG = 4326
BUSY_MESSAGE = "Trwa wyznaczanie innej trasy; spróbuj za chwilę."
NO_NETWORK_MESSAGE = "Brak sieci drogowej w bazie (import: spacerownik-import osm albo zakładka Dane w ustawieniach)."
# Jedno wyznaczanie trasy naraz (kilka sekund obliczeń na wątek)
_LOCK = threading.Lock()


class RoutePoint(BaseModel):
    """Punkt w WGS 84."""

    lon: float = Field(ge=-180, le=180, description="Długość geograficzna (WGS 84)")
    lat: float = Field(ge=-90, le=90, description="Szerokość geograficzna (WGS 84)")


class RouteRequest(BaseModel):
    """Start, przystanki (w kolejności użytkownika), zakończenie trasy i to, co trasa minimalizuje."""

    start: RoutePoint
    przystanki: list[RoutePoint] = Field(min_length=1, max_length=MAX_STOPS)
    koniec: RoutePoint | None = Field(default=None, description="Punkt końcowy; tylko przy zakończeniu `staly`")
    zakonczenie: Ending = Ending.DOWOLNY
    metryka: Metric = Metric.CZAS
    optymalizuj: bool = Field(default=True, description="false – przystanki w podanej kolejności")


class SnappedPointResponse(BaseModel):
    """Punkt przyciągnięty do drogi i jego odległość od punktu z żądania."""

    lon: float
    lat: float
    odleglosc_m: float


class LegResponse(BaseModel):
    """Odcinek trasy między kolejnymi punktami z linią w GeoJSON (WGS 84)."""

    dlugosc_m: float
    czas_s: float
    ulice: list[str]
    geometria: dict[str, Any]


class RouteResponse(BaseModel):
    """Trasa: kolejność przystanków (numery od 0 w kolejności z żądania), odcinki i sumy."""

    kolejnosc: list[int]
    metoda: OrderMethod
    dlugosc_m: float
    czas_s: float
    odcinki: list[LegResponse]
    start: SnappedPointResponse
    przystanki: list[SnappedPointResponse]
    koniec: SnappedPointResponse | None = None


@lru_cache
def _to_wgs84() -> Transformer:
    return Transformer.from_crs(TARGET_EPSG, WGS84_EPSG, always_xy=True)


def _snap(graph: RoadGraph, point: RoutePoint, name: str) -> Snap:
    x, y = to_epsg2180(point.lon, point.lat, WGS84_EPSG, AxisOrder.EAST_NORTH)
    try:
        return snap(graph, x, y)
    except SnapError as error:
        raise HTTPException(status_code=422, detail=f"{name}: {error}") from error


def _snapped(found: Snap) -> SnappedPointResponse:
    lon, lat = _to_wgs84().transform(*found.point)
    return SnappedPointResponse(lon=round(lon, 7), lat=round(lat, 7), odleglosc_m=round(found.distance_m, 1))


def _leg(leg: Route) -> LegResponse:
    xs, ys = zip(*leg.coords, strict=True)
    lons, lats = _to_wgs84().transform(xs, ys)
    coordinates = [[round(lon, 7), round(lat, 7)] for lon, lat in zip(lons, lats, strict=True)]
    if len(coordinates) == 1:
        # Start i cel w tym samym miejscu: linia zerowej długości
        coordinates.append(coordinates[0])
    return LegResponse(
        dlugosc_m=round(leg.length_m, 1),
        czas_s=round(leg.time_s, 1),
        ulice=leg.streets,
        geometria={"type": "LineString", "coordinates": coordinates},
    )


@router.post(
    "/route",
    response_model=RouteResponse,
    summary="Trasa samochodowa przez przystanki",
    responses={
        409: {"description": "Trwa wyznaczanie innej trasy"},
        422: {"description": "Nie da się wyznaczyć trasy albo błędne żądanie"},
        503: {"description": "Baza danych nie odpowiada"},
    },
)
def route_endpoint(
    body: RouteRequest,
    pool: Annotated[ConnectionPool, Depends(get_pool)],
    cache: Annotated[GraphCache, Depends(get_graph_cache)],
) -> RouteResponse:
    """Trasa ze startu przez wszystkie przystanki po drogach OSM z kierunkami jazdy i zakazami skrętu.
    Kolejność przystanków jest optymalna (do 10 dokładnie, powyżej przybliżona) albo taka jak w żądaniu.
    Trasa kończy się na ostatnim przystanku (`dowolny`), w punkcie `koniec` (`staly`) albo na starcie (`powrot`).
    `metryka` `czas` minimalizuje czas przejazdu przy dopuszczalnych prędkościach, `dlugosc` – długość."""
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail=BUSY_MESSAGE)
    try:
        with pool.connection(timeout=DB_TIMEOUT_S) as conn:
            graph = cache.get(conn)
        if graph.snap_tree is None:
            raise HTTPException(status_code=422, detail=NO_NETWORK_MESSAGE)
        start = _snap(graph, body.start, "Start")
        stops = [_snap(graph, point, f"Przystanek {i}") for i, point in enumerate(body.przystanki, start=1)]
        end = _snap(graph, body.koniec, "Koniec") if body.koniec is not None else None
        try:
            plan = plan_stops(
                graph,
                start,
                stops,
                metric=body.metryka,
                ending=body.zakonczenie,
                end=end,
                optimize=body.optymalizuj,
            )
        except RoutingError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return RouteResponse(
            kolejnosc=plan.order,
            metoda=plan.method,
            dlugosc_m=round(plan.length_m, 1),
            czas_s=round(plan.time_s, 1),
            odcinki=[_leg(leg) for leg in plan.legs],
            start=_snapped(start),
            przystanki=[_snapped(stop) for stop in stops],
            koniec=_snapped(end) if end is not None else None,
        )
    finally:
        _LOCK.release()
