"""Endpointy mapy: wyszukiwanie, działka i budynek w punkcie, szczegóły działki, stan danych.

Cienka warstwa nad `spacerownik.queries`: walidacja parametrów, połączenie z puli, 404 dla braku obiektu.
Niedostępną bazę (`PoolTimeout`, `psycopg.OperationalError`) zamienia na 503 obsługa błędów w `app.py`.
Współrzędne `lon`/`lat` i geometrie GeoJSON są w WGS 84 (EPSG:4326).
"""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from spacerownik.api.deps import DB_TIMEOUT_S, get_pool
from spacerownik.queries import buildings, parcels, search, status, tiles

router = APIRouter(prefix="/api", tags=["map"])

Pool = Annotated[ConnectionPool, Depends(get_pool)]
Lon = Annotated[float, Query(ge=-180, le=180, description="Długość geograficzna (WGS 84)")]
Lat = Annotated[float, Query(ge=-90, le=90, description="Szerokość geograficzna (WGS 84)")]

NOT_FOUND = {404: {"description": "Brak obiektu"}, 503: {"description": "Baza danych nie odpowiada"}}


class _FromQuery(BaseModel):
    # Modele odpowiedzi tworzone wprost z dataclass zwracanych przez spacerownik.queries
    model_config = ConfigDict(from_attributes=True)


class SearchResultResponse(_FromQuery):
    """Dopasowanie wyszukiwania: adres albo działka z punktem do przybliżenia mapy."""

    kind: str
    label: str
    id: str
    lon: float
    lat: float
    id_dzialki: str | None = None
    id_budynku: str | None = None


class ParcelResponse(_FromQuery):
    id_dzialki: str
    numer_dzialki: str | None
    numer_obrebu: str | None
    nazwa_obrebu: str | None
    numer_jednostki: str | None
    nazwa_gminy: str | None
    data: datetime | None
    pole_m2: float | None
    geometry: dict[str, Any] | None


class ParcelBuildingResponse(_FromQuery):
    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    pole_m2: float | None


class ZonePartResponse(_FromQuery):
    oznaczenie: str
    symbol: str
    nazwa: str
    pole_m2: float
    udzial: float
    maks_nadziemna_intensywnosc_zabudowy: float | None
    maks_udzial_powierzchni_zabudowy: float | None
    maks_wysokosc_zabudowy: float | None
    min_udzial_powierzchni_biologicznie_czynnej: float | None
    akt_tytul: str
    dane_badawcze: bool


class ParcelRegulationResponse(_FromQuery):
    rodzaj: str
    oznaczenie: str
    nazwa: str | None
    pole_m2: float
    dane_badawcze: bool


class ParcelDetailsResponse(_FromQuery):
    parcel: ParcelResponse
    buildings: list[ParcelBuildingResponse]
    zones: list[ZonePartResponse]
    regulations: list[ParcelRegulationResponse]


class BuildingResponse(_FromQuery):
    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    kondygnacje_podziemne: int | None
    data: datetime | None
    pole_m2: float | None
    adresy: list[str]
    geometry: dict[str, Any] | None


class DataStatusResponse(_FromQuery):
    dzialki: int
    budynki: int
    adresy: int
    miejscowosci: int
    akty: int
    strefy: int
    regulacje: int
    adresy_pobrano: datetime | None
    plan_dane_badawcze: bool | None
    # Pusta baza: interfejs proponuje inicjalne zasilenie (POST /api/import/initial)
    empty: bool


def _query[T](pool: ConnectionPool, function: Callable[..., T], *args) -> T:
    with pool.connection(timeout=DB_TIMEOUT_S) as conn:
        return function(conn, *args)


def _found[T](value: T | None, what: str) -> T:
    if value is None:
        raise HTTPException(status_code=404, detail=f"Brak {what}.")
    return value


# Zwykłe `def`: sterownik bazy jest synchroniczny, a FastAPI uruchamia takie funkcje w puli wątków
@router.get(
    "/search",
    response_model=list[SearchResultResponse],
    summary="Wyszukiwanie adresu lub działki",
    responses={503: NOT_FOUND[503]},
)
def search_endpoint(
    pool: Pool,
    q: Annotated[str, Query(max_length=200, description="Adres, identyfikator działki albo obręb i numer")],
    limit: Annotated[int, Query(ge=1, le=search.MAX_LIMIT)] = search.DEFAULT_LIMIT,
) -> list[search.SearchResult]:
    """Adresy (bez względu na wielkość liter i polskie znaki, z budynkiem i działką) albo działki
    po identyfikatorze lub obrębie i numerze. Zapytanie krótsze niż 2 znaki daje pustą listę."""
    return _query(pool, search.search, q, limit)


@router.get("/parcels/at", response_model=ParcelResponse, summary="Działka w punkcie", responses=NOT_FOUND)
def parcel_at(pool: Pool, lon: Lon, lat: Lat) -> parcels.Parcel:
    """Działka zawierająca punkt (np. kliknięty na mapie) z obrysem w GeoJSON."""
    return _found(_query(pool, parcels.parcel_at, lon, lat), "działki w tym punkcie")


@router.get("/parcel", response_model=ParcelDetailsResponse, summary="Szczegóły działki", responses=NOT_FOUND)
def parcel(
    pool: Pool, id: Annotated[str, Query(max_length=250, description="Identyfikator działki, np. 246401_1.0095.58/4")]
) -> parcels.ParcelDetails:
    """Działka z budynkami, częściami według stref planu ogólnego (pole, udział, parametry zabudowy)
    i regulacjami. Pole `dane_badawcze` oznacza plan nieobowiązujący, który nie jest stanem prawnym."""
    return _found(_query(pool, parcels.parcel_details, id), f"działki {id}")


@router.get("/buildings/at", response_model=BuildingResponse, summary="Budynek w punkcie", responses=NOT_FOUND)
def building_at(pool: Pool, lon: Lon, lat: Lat) -> buildings.Building:
    """Budynek, którego obrys zawiera punkt, z adresami w obrysie."""
    return _found(_query(pool, buildings.building_at, lon, lat), "budynku w tym punkcie")


@router.get("/building", response_model=BuildingResponse, summary="Budynek", responses=NOT_FOUND)
def building(
    pool: Pool, id: Annotated[str, Query(max_length=200, description="Identyfikator budynku EGiB")]
) -> buildings.Building:
    """Budynek o podanym identyfikatorze z adresami w obrysie."""
    return _found(_query(pool, buildings.building, id), f"budynku {id}")


@router.get("/data/status", response_model=DataStatusResponse, summary="Stan danych", responses={503: NOT_FOUND[503]})
def data_status(pool: Pool) -> DataStatusResponse:
    """Liczby obiektów w bazie, data pobrania adresów i status planu; `empty` – baza do inicjalnego zasilenia."""
    current = _query(pool, status.data_status)
    return DataStatusResponse.model_validate({**vars(current), "empty": current.empty})


MVT_MEDIA_TYPE = "application/vnd.mapbox-vector-tile"
# Dane zmieniają się tylko przy imporcie, więc przeglądarka może trzymać kafelek przez godzinę
TILE_CACHE_CONTROL = "public, max-age=3600"


@router.get(
    "/tiles/{layer}/{z}/{x}/{y}.pbf",
    summary="Kafelek wektorowy warstwy",
    response_class=Response,
    responses={
        200: {"content": {MVT_MEDIA_TYPE: {}}, "description": "Kafelek MVT"},
        204: {"description": "Pusty kafelek (brak obiektów albo poziom poniżej minimalnego dla warstwy)"},
        422: {"description": "Nieznana warstwa albo współrzędne kafelka poza siatką"},
        503: NOT_FOUND[503],
    },
)
def tile(
    pool: Pool,
    layer: tiles.TileLayer,
    z: Annotated[int, Path(ge=0, le=tiles.MAX_ZOOM)],
    x: Annotated[int, Path(ge=0)],
    y: Annotated[int, Path(ge=0)],
) -> Response:
    """Kafelek Mapbox Vector Tile (schemat XYZ, Web Mercator) z obiektami warstwy i ich atrybutami: `dzialki`
    (od poziomu 14), `budynki` (14), `strefy` (10, z `dane_badawcze`) i `regulacje` (12)."""
    if x >= tiles.tile_count(z) or y >= tiles.tile_count(z):
        raise HTTPException(status_code=422, detail=f"Kafelek {z}/{x}/{y} jest poza siatką poziomu {z}.")
    content = _query(pool, tiles.tile, layer, z, x, y)
    headers = {"Cache-Control": TILE_CACHE_CONTROL}
    if not content:
        return Response(status_code=204, headers=headers)
    return Response(content=content, media_type=MVT_MEDIA_TYPE, headers=headers)
