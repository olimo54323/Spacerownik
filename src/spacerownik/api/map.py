"""Endpointy mapy: wyszukiwanie, działka i budynek w punkcie, szczegóły działki, strefa i regulacja planu,
stan danych, kafelki.

Cienka warstwa nad `spacerownik.queries`: walidacja parametrów, połączenie z puli, 404 dla braku obiektu.
Niedostępną bazę (`PoolTimeout`, `psycopg.OperationalError`) zamienia na 503 obsługa błędów w `app.py`.
Współrzędne `lon`/`lat` i geometrie GeoJSON są w WGS 84 (EPSG:4326).
"""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from spacerownik.api.deps import DB_TIMEOUT_S, get_pool
from spacerownik.queries import (
    buildings,
    compliance,
    dictionaries,
    envelope,
    filters,
    parcels,
    plan,
    search,
    status,
    tiles,
)
from spacerownik.queries.compliance import ComplianceStatus, Parameter

router = APIRouter(prefix="/api", tags=["map"])

Pool = Annotated[ConnectionPool, Depends(get_pool)]
Lon = Annotated[float, Query(ge=-180, le=180, description="Długość geograficzna (WGS 84)")]
Lat = Annotated[float, Query(ge=-90, le=90, description="Szerokość geograficzna (WGS 84)")]

NOT_FOUND = {404: {"description": "Brak obiektu"}, 503: {"description": "Baza danych nie odpowiada"}}


class _FromQuery(BaseModel):
    # Modele odpowiedzi tworzone wprost z dataclass zwracanych przez spacerownik.queries
    model_config = ConfigDict(from_attributes=True)


class SearchResultResponse(_FromQuery):
    """Dopasowanie wyszukiwania: adres, działka, budynek, strefa albo regulacja z punktem do przybliżenia mapy."""

    kind: str
    label: str
    id: str
    lon: float
    lat: float
    id_dzialki: str | None = None
    id_budynku: str | None = None
    symbol: str | None = None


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
    wysokosc_m: float | None = None
    # "lod1" (bryła modelu 3D) albo "domyslna" (szacowana: mediana rodzaju, mediana wszystkich albo 3 m)
    zrodlo_wysokosci: str | None = None
    # Nazwa rodzaju ze słownika KŚT, np. "mieszkalny"; None dla kodu spoza słownika
    rodzaj_nazwa: str | None = None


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
    lokalny_id: str | None = None
    profile_podstawowe: list[str] = []
    profile_dodatkowe: list[str] = []


class ParcelRegulationResponse(_FromQuery):
    rodzaj: str
    oznaczenie: str
    nazwa: str | None
    pole_m2: float
    dane_badawcze: bool
    lokalny_id: str | None = None


class ParcelDetailsResponse(_FromQuery):
    parcel: ParcelResponse
    buildings: list[ParcelBuildingResponse]
    zones: list[ZonePartResponse]
    regulations: list[ParcelRegulationResponse]


class IndicatorResponse(_FromQuery):
    """Wskaźnik części działki: limit strefy, wartość z zabudowy i wynik porównania."""

    parametr: Parameter
    limit: float | None
    wartosc: float | None
    status: ComplianceStatus
    # Wysokość domyślna budynku albo kondygnacje szacowane z wysokości
    szacowana: bool


class ZoneComplianceResponse(_FromQuery):
    oznaczenie: str
    symbol: str
    lokalny_id: str | None
    pole_m2: float
    budynki: int
    dane_badawcze: bool
    wskazniki: list[IndicatorResponse]


class ParcelComplianceResponse(_FromQuery):
    id_dzialki: str
    strefy: list[ZoneComplianceResponse]
    # Wysokość kondygnacji przy szacowaniu kondygnacji z wysokości budynku (intensywność zabudowy)
    wysokosc_kondygnacji_m: float = compliance.FLOOR_HEIGHT_M


class EnvelopePropertiesResponse(_FromQuery):
    """Część działki w strefie: limit wysokości bryły i dopuszczalne pola; `null`, gdy strefa nie określa parametru."""

    oznaczenie: str
    symbol: str
    lokalny_id: str | None
    dane_badawcze: bool
    pole_m2: float
    wysokosc_m: float | None
    maks_pole_zabudowy_m2: float | None
    maks_powierzchnia_kondygnacji_m2: float | None
    min_pole_biologicznie_czynne_m2: float | None


class EnvelopeFeatureResponse(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: dict[str, Any] | None
    properties: EnvelopePropertiesResponse


class EnvelopeResponse(BaseModel):
    """GeoJSON FeatureCollection części działki w strefach (wprost jako źródło danych mapy)."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    id_dzialki: str
    features: list[EnvelopeFeatureResponse]


class BuildingResponse(_FromQuery):
    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    kondygnacje_podziemne: int | None
    data: datetime | None
    pole_m2: float | None
    adresy: list[str]
    geometry: dict[str, Any] | None
    wysokosc_m: float | None = None
    # "lod1" (bryła modelu 3D) albo "domyslna" (szacowana: mediana rodzaju, mediana wszystkich albo 3 m)
    zrodlo_wysokosci: str | None = None
    # Nazwa rodzaju ze słownika KŚT, np. "mieszkalny"; None dla kodu spoza słownika
    rodzaj_nazwa: str | None = None


class ZoneResponse(_FromQuery):
    lokalny_id: str
    oznaczenie: str
    symbol: str
    nazwa: str
    nazwa_alternatywna: str | None
    maks_nadziemna_intensywnosc_zabudowy: float | None
    maks_udzial_powierzchni_zabudowy: float | None
    maks_wysokosc_zabudowy: float | None
    min_udzial_powierzchni_biologicznie_czynnej: float | None
    status: str | None
    obowiazuje_od: date | None
    pole_m2: float | None
    akt_tytul: str
    dane_badawcze: bool
    geometry: dict[str, Any] | None
    profile_podstawowe: list[str] = []
    profile_dodatkowe: list[str] = []


class RegulationResponse(_FromQuery):
    lokalny_id: str
    rodzaj: str
    oznaczenie: str
    symbol: str
    nazwa: str | None
    status: str | None
    obowiazuje_od: date | None
    pole_m2: float | None
    akt_tytul: str
    dane_badawcze: bool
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
    budynki_lod1: int
    wysokosci_lod1: int
    wysokosci_domyslne: int
    # Sieć drogowa OSM: krawędzie i zakazy skrętu
    drogi_krawedzie: int
    drogi_zakazy: int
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
    summary="Wyszukiwanie szybkie (adres, działka, budynek, plan ogólny)",
    responses={503: NOT_FOUND[503]},
)
def search_endpoint(
    pool: Pool,
    q: Annotated[str, Query(max_length=200, description="Adres, identyfikator działki albo obręb i numer")],
    limit: Annotated[int, Query(ge=1, le=search.MAX_LIMIT)] = search.DEFAULT_LIMIT,
    kind: Annotated[search.SearchKind | None, Query(description="Rodzaj obiektów; brak – adres albo działka")] = None,
) -> list[search.SearchResult]:
    """Bez `kind`: adresy (bez względu na wielkość liter i polskie znaki, z budynkiem i działką) albo działki
    po identyfikatorze lub obrębie i numerze. Z `kind`: `adres`, `dzialka` (także sam numer we wszystkich
    obrębach), `budynek` (identyfikator albo adres) albo `pog` (oznaczenie, symbol lub nazwa strefy
    i regulacji). Zapytanie krótsze niż 2 znaki daje pustą listę (poza numerem działki)."""
    if kind is None:
        return _query(pool, search.search, q, limit)
    return _query(pool, search.search_kind, kind, q, limit)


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


@router.get(
    "/parcel/compliance",
    response_model=ParcelComplianceResponse,
    summary="Zgodność zabudowy działki ze strefami planu",
    responses=NOT_FOUND,
)
def parcel_compliance(
    pool: Pool, id: Annotated[str, Query(max_length=250, description="Identyfikator działki, np. 246401_1.0095.58/4")]
) -> compliance.ParcelCompliance:
    """Wskaźniki zabudowy każdej części działki w strefie planu ogólnego (wysokość, udział powierzchni zabudowy,
    intensywność nadziemna, wymagana powierzchnia biologicznie czynna) z wynikiem porównania z parametrami strefy.
    Działka poza planem ma pustą listę `strefy`. Plan z `dane_badawcze` jest nieobowiązujący: wynik to analiza,
    a nie ocena stanu prawnego."""
    return _found(_query(pool, compliance.parcel_compliance, id), f"działki {id}")


@router.get(
    "/parcel/envelope",
    response_model=EnvelopeResponse,
    summary="Bryła dopuszczalnej zabudowy działki",
    responses=NOT_FOUND,
)
def parcel_envelope(
    pool: Pool, id: Annotated[str, Query(max_length=250, description="Identyfikator działki, np. 246401_1.0095.58/4")]
) -> EnvelopeResponse:
    """Części działki w strefach planu ogólnego jako GeoJSON FeatureCollection: `wysokosc_m` to limit wysokości
    zabudowy strefy (bryła pokazuje górną granicę, a nie kształt zabudowy), a pola dopuszczalne wynikają z udziałów
    i intensywności strefy. Działka poza planem ma pustą listę `features`. Plan z `dane_badawcze` jest
    nieobowiązujący."""
    parts = _found(_query(pool, envelope.parcel_envelope, id), f"działki {id}")
    features = [
        EnvelopeFeatureResponse(geometry=part.geometry, properties=EnvelopePropertiesResponse.model_validate(part))
        for part in parts
    ]
    return EnvelopeResponse(id_dzialki=id, features=features)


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


PlanId = Annotated[str, Query(max_length=255, description="Identyfikator lokalny z planu, np. 1POG-1SU")]


@router.get("/zone", response_model=ZoneResponse, summary="Strefa planu ogólnego", responses=NOT_FOUND)
def zone(pool: Pool, id: PlanId) -> plan.Zone:
    """Strefa planistyczna z parametrami zabudowy, polem, aktem i obrysem. Pole `dane_badawcze` oznacza plan
    nieobowiązujący, który nie jest stanem prawnym."""
    return _found(_query(pool, plan.zone, id), f"strefy {id}")


@router.get("/regulation", response_model=RegulationResponse, summary="Regulacja planu ogólnego", responses=NOT_FOUND)
def regulation(pool: Pool, id: PlanId) -> plan.Regulation:
    """Regulacja planu (np. obszar uzupełnienia zabudowy) z polem, aktem i obrysem."""
    return _found(_query(pool, plan.regulation, id), f"regulacji {id}")


# --- wyszukiwanie szczegółowe i listy wartości pól ---


class _Filter(BaseModel):
    # Nieznany parametr jest błędem: literówka w nazwie pola nie może po cichu pominąć warunku
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(filters.DEFAULT_LIMIT, ge=1, le=search.MAX_LIMIT)


class AddressFilterQuery(_Filter):
    miejscowosc: str | None = Field(None, max_length=20, description="Identyfikator miejscowości (SIMC)")
    ulica: str | None = Field(None, max_length=200, description="Nazwa ulicy albo jej fragment")
    numer: str | None = Field(None, max_length=50, description="Numer porządkowy albo jego początek")


class ParcelFilterQuery(_Filter):
    id: str | None = Field(None, max_length=250, description="Początek identyfikatora działki")
    jednostka: str | None = Field(None, max_length=50, description="Jednostka ewidencyjna, np. 246401_1")
    obreb: str | None = Field(None, max_length=50, description="Numer obrębu, np. 0095")
    numer: str | None = Field(None, max_length=50, description="Numer działki; bez ułamka także działki podzielone")


class BuildingFilterQuery(_Filter):
    id: str | None = Field(None, max_length=200, description="Początek identyfikatora budynku")
    jednostka: str | None = Field(None, max_length=50)
    obreb: str | None = Field(None, max_length=50)
    numer: str | None = Field(None, max_length=50, description="Numer budynku w obrębie z identyfikatora")
    ulica: str | None = Field(None, max_length=200, description="Ulica adresu budynku albo jej fragment")
    numer_adresu: str | None = Field(None, max_length=50, description="Numer porządkowy adresu albo jego początek")
    rodzaj: str | None = Field(None, max_length=10, description="Kod rodzaju KŚT, np. m (mieszkalny)")


class PlanFilterQuery(_Filter):
    obiekt: filters.PlanObject = filters.PlanObject.STREFA
    oznaczenie: str | None = Field(None, max_length=100, description="Początek oznaczenia, np. 1S")
    symbol: str | None = Field(None, max_length=10, description="Symbol strefy, np. SU")
    profil_podstawowy: str | None = Field(None, max_length=50, description="Kod profilu, np. KPT-MPZP-U")
    profil_dodatkowy: str | None = Field(None, max_length=50)
    wysokosc_od: float | None = Field(None, ge=0, description="Maks. wysokość zabudowy strefy (m), od")
    wysokosc_do: float | None = Field(None, ge=0)
    intensywnosc_od: float | None = Field(None, ge=0, description="Maks. nadziemna intensywność zabudowy, od")
    intensywnosc_do: float | None = Field(None, ge=0)
    zabudowa_od: float | None = Field(None, ge=0, le=100, description="Maks. udział powierzchni zabudowy (%), od")
    zabudowa_do: float | None = Field(None, ge=0, le=100)
    pbc_od: float | None = Field(None, ge=0, le=100, description="Min. udział powierzchni biologicznie czynnej (%)")
    pbc_do: float | None = Field(None, ge=0, le=100)
    rodzaj: str | None = Field(None, max_length=100, description="Rodzaj regulacji (obiekt=regulacja)")


def _where[T](cls: Callable[..., T], query: _Filter) -> T:
    return cls(**query.model_dump(exclude={"limit"}))


FILTER_RESPONSES = {422: {"description": "Nieznany parametr albo wartość poza zakresem"}, 503: NOT_FOUND[503]}


@router.get(
    "/search/adres",
    response_model=list[SearchResultResponse],
    summary="Wyszukiwanie szczegółowe adresu",
    responses=FILTER_RESPONSES,
)
def search_addresses(pool: Pool, query: Annotated[AddressFilterQuery, Query()]) -> list[search.SearchResult]:
    """Punkty adresowe po miejscowości, ulicy (także fragment, bez polskich znaków) i numerze; pola łączy AND,
    a zapytanie bez pól daje pustą listę."""
    return _query(pool, filters.addresses, _where(filters.AddressFilter, query), query.limit)


@router.get(
    "/search/dzialka",
    response_model=list[SearchResultResponse],
    summary="Wyszukiwanie szczegółowe działki",
    responses=FILTER_RESPONSES,
)
def search_parcels(pool: Pool, query: Annotated[ParcelFilterQuery, Query()]) -> list[search.SearchResult]:
    """Działki po początku identyfikatora, jednostce ewidencyjnej, obrębie i numerze; pola łączy AND."""
    return _query(pool, filters.parcels, _where(filters.ParcelFilter, query), query.limit)


@router.get(
    "/search/budynek",
    response_model=list[SearchResultResponse],
    summary="Wyszukiwanie szczegółowe budynku",
    responses=FILTER_RESPONSES,
)
def search_buildings(pool: Pool, query: Annotated[BuildingFilterQuery, Query()]) -> list[search.SearchResult]:
    """Budynki po identyfikatorze (początek, jednostka, obręb, numer), adresie i rodzaju KŚT; pola łączy AND."""
    return _query(pool, filters.buildings, _where(filters.BuildingFilter, query), query.limit)


@router.get(
    "/search/pog",
    response_model=list[SearchResultResponse],
    summary="Wyszukiwanie szczegółowe w planie ogólnym",
    responses=FILTER_RESPONSES,
)
def search_plan(pool: Pool, query: Annotated[PlanFilterQuery, Query()]) -> list[search.SearchResult]:
    """Strefy po symbolu, profilach funkcjonalnych i zakresach parametrów zabudowy (od–do, włącznie; strefa
    bez wartości parametru nie spełnia zakresu) albo regulacje po rodzaju (`obiekt=regulacja`); oba po początku
    oznaczenia. Pola łączy AND."""
    return _query(pool, filters.plan_objects, _where(filters.PlanFilter, query), query.limit)


class DictionaryEntryResponse(_FromQuery):
    value: str
    label: str
    count: int


@router.get(
    "/dictionary/{name}",
    response_model=list[DictionaryEntryResponse],
    summary="Lista wartości pola wyszukiwania",
    responses=FILTER_RESPONSES,
)
def dictionary(
    pool: Pool,
    name: dictionaries.Dictionary,
    parent: Annotated[str | None, Query(max_length=50, description="Miejscowość (ulice), jednostka (obręby)")] = None,
) -> list[dictionaries.DictionaryEntry]:
    """Wartości z liczbą obiektów: miejscowości, ulice, jednostki, obręby, symbole stref, profile podstawowe
    i dodatkowe, rodzaje regulacji, rodzaje budynków KŚT."""
    return _query(pool, dictionaries.entries, name, parent)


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
