"""Testy zamiany budynków CityGML LoD1 na wiersze z obrysem i wysokością (próbka tests/data/citygml_lod1.gml)."""

import asyncio
import io
import shutil
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest

from spacerownik.importers.citygml import (
    BUILDING_TYPE_NAME,
    CityGmlError,
    download_package,
    map_budynek_lod1,
    map_buildings,
    package_path,
    read_citygml,
    sheet_names,
)
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError
from spacerownik.importers.geometry import GeometryStatus, map_geometry
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import CityGmlSource

DATA = Path(__file__).parent / "data"
# Kolejność osi plików GUGiK (sources.toml, sekcja [citygml])
AXIS_ORDER = AxisOrder.EAST_NORTH


def _records():
    return list(read_features(DATA / "citygml_lod1.gml"))


def _mapped():
    return [map_budynek_lod1(record, AXIS_ORDER) for record in _records()]


def test_sample_buildings_are_read_with_bdot10k_attributes():
    records = _records()
    a = _mapped()[0].entity

    assert [record.type_name for record in records] == [BUILDING_TYPE_NAME] * 4
    assert a.id_lod1 == "ID-2464-0000000A-0000-0000-0000-00000000000A"
    assert a.building_id == "0000000A-0000-0000-0000-00000000000A"
    assert a.przestrzen_nazw == "PL.PZGiK.238.BDOT10k"
    assert a.wersja_id == datetime(2023, 11, 2)
    assert a.zrodlo_dach == "ALS_II"
    assert a.rok == 2024


def test_height_is_measured_height_or_difference_of_z():
    heights = [mapped.entity.wysokosc_m for mapped in _mapped()]

    # D nie ma measuredHeight: 252,40 − 240,00 m
    assert heights == [Decimal("6.5"), Decimal("3.2"), Decimal("9.75"), Decimal("12.40")]


def test_footprints_are_valid_in_epsg2180_with_courtyard():
    mapped = _mapped()
    footprints = [result.entity.geom for result in mapped]

    assert all(result.geometry_status is GeometryStatus.VALID for result in mapped)
    assert [footprint.area for footprint in footprints] == pytest.approx([100.0, 36.0, 100.0, 800.0])
    assert footprints[0].bounds == (508005.0, 330005.0, 508015.0, 330015.0)
    assert len(footprints[3].geoms[0].interiors) == 1


def test_footprint_of_building_a_matches_egib_building_from_samples():
    egib = next(read_features(DATA / "wfs_budynki.gml"))
    egib_geometry = map_geometry(egib.geometry("geom"), AxisOrder.NORTH_EAST).geometry

    footprint = _mapped()[0].entity.geom

    assert egib.value("ID_BUDYNKU") == "246401_1.9999.1_BUD"
    assert footprint.equals(egib_geometry)


def _building(content: str, gml_id: str = 'gml:id="ID-X"') -> str:
    return f"""<CityModel xmlns="http://www.opengis.net/citygml/2.0" xmlns:gml="http://www.opengis.net/gml"
        xmlns:bldg="http://www.opengis.net/citygml/building/2.0">
      <cityObjectMember><bldg:Building {gml_id}>{content}</bldg:Building></cityObjectMember>
    </CityModel>"""


SOLID = (
    '<bldg:lod1Solid><gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">'
    "<gml:exterior><gml:CompositeSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>"
    "<gml:posList>508000 330000 250 508010 330000 250 508010 330010 250 508000 330010 250 508000 330000 250"
    "</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember></gml:CompositeSurface>"
    "</gml:exterior></gml:Solid></bldg:lod1Solid>"
)


def _map(document: str):
    [record] = read_features(io.BytesIO(document.encode("utf-8")))
    return map_budynek_lod1(record, AXIS_ORDER)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (_building(f'<bldg:measuredHeight uom="meter">4</bldg:measuredHeight>{SOLID}', gml_id=""), "gml:id"),
        # Bryła płaska (jedna wysokość Z) i brak measuredHeight: wysokość 0
        (_building(SOLID), "nie jest dodatnia"),
        (_building(""), "Brak wysokości"),
        (_building('<bldg:measuredHeight uom="meter">wysoki</bldg:measuredHeight>'), "measuredHeight"),
    ],
)
def test_building_without_identifier_or_height_is_rejected(document, message):
    with pytest.raises(FeatureMappingError, match=message):
        _map(document)


def test_building_without_solid_is_kept_without_geometry():
    mapped = _map(_building('<bldg:measuredHeight uom="meter">4</bldg:measuredHeight>'))

    assert mapped.entity.wysokosc_m == Decimal("4")
    assert mapped.entity.geom is None
    assert mapped.geometry_status is GeometryStatus.REJECTED


# --- arkusze: plik, katalog i paczka ZIP ---

SAMPLE = DATA / "citygml_lod1.gml"


def _sheets(tmp_path: Path) -> Path:
    """Katalog z dwoma arkuszami (oba to próbka: te same budynki jak na styku arkuszy) i plikiem, który arkuszem nie
    jest."""
    directory = tmp_path / "2464"
    directory.mkdir()
    shutil.copyfile(SAMPLE, directory / "2464_M-34-39-b.gml")
    shutil.copyfile(SAMPLE, directory / "2464_M-34-39-a.gml")
    (directory / "opis.txt").write_text("nie arkusz", encoding="utf-8")
    return directory


def _zip(tmp_path: Path, directory: Path) -> Path:
    path = tmp_path / "2464.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for sheet in sorted(directory.iterdir()):
            # Paczka GUGiK ma arkusze w katalogu powiatu
            archive.write(sheet, f"2464/{sheet.name}")
    return path


def test_sheet_names_of_file_directory_and_zip_are_sorted_gml_files(tmp_path):
    directory = _sheets(tmp_path)

    assert sheet_names(SAMPLE) == ["citygml_lod1.gml"]
    assert sheet_names(directory) == ["2464_M-34-39-a.gml", "2464_M-34-39-b.gml"]
    assert sheet_names(_zip(tmp_path, directory)) == ["2464/2464_M-34-39-a.gml", "2464/2464_M-34-39-b.gml"]


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda tmp_path: tmp_path / "brak", "Brak pliku ani katalogu"),
        (lambda tmp_path: tmp_path, "Brak plików .gml"),
        (lambda tmp_path: _write(tmp_path / "opis.txt", "tekst"), "Brak plików .gml"),
        (lambda tmp_path: _write(tmp_path / "2464.zip", "to nie ZIP"), "Uszkodzona paczka ZIP"),
    ],
)
def test_path_without_gml_sheets_is_an_error(tmp_path, make, message):
    with pytest.raises(CityGmlError, match=message):
        sheet_names(make(tmp_path))


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_zip_and_directory_give_the_same_buildings(tmp_path):
    directory = _sheets(tmp_path)

    from_directory = [record.gml_id for record in read_citygml(directory)]
    from_zip = [record.gml_id for record in read_citygml(_zip(tmp_path, directory))]

    assert len(from_directory) == 8  # dwa arkusze po 4 budynki
    assert from_zip == from_directory


def test_map_buildings_skips_duplicates_from_neighbouring_sheets_and_other_types(tmp_path):
    other = _building("", gml_id='gml:id="ID-X"').replace("bldg:Building", "bldg:BuildingInstallation")
    _write(_sheets(tmp_path) / "2464_M-34-39-c.gml", other)
    report = ImportReport()

    rows = list(map_buildings(read_citygml(tmp_path / "2464"), AXIS_ORDER, report))

    assert len(rows) == 4
    assert (report.read, report.duplicates, report.skipped) == (9, 4, 1)
    assert report.geometry_valid == 4


def test_map_buildings_rejects_building_without_height_with_reason():
    report = ImportReport()
    records = read_features(io.BytesIO(_building("").encode("utf-8")))

    assert list(map_buildings(records, AXIS_ORDER, report)) == []
    assert [(rejected.id, rejected.reason) for rejected in report.rejected] == [
        ("ID-X", "Brak wysokości budynku (measuredHeight ani współrzędnych Z bryły).")
    ]


# --- pobieranie paczki z opendata GUGiK (atrapa usługi) ---

PACKAGE_URL = "https://opendata.example.com/LOD1/2024/24/2464.zip"
SOURCE = CityGmlSource(axis_order=AxisOrder.EAST_NORTH, url=PACKAGE_URL)
# Ponowienia bez czekania, żeby testy były szybkie
NO_DELAYS = (0.0, 0.0, 0.0)


def _package_bytes() -> bytes:
    """Paczka ZIP z próbką jako jedynym arkuszem, jak paczka GUGiK (arkusze w katalogu powiatu)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.write(SAMPLE, "2464/2464_M-34-39-a.gml")
    return buffer.getvalue()


def _download(handler, directory: Path, **options):
    progress = []

    async def main():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
            return await download_package(
                http, SOURCE, directory, progress=lambda *step: progress.append(step), retry_delays=NO_DELAYS, **options
            )

    return asyncio.run(main()), progress


def test_package_is_downloaded_to_directory_with_name_from_url(tmp_path):
    content = _package_bytes()
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx2.Response(200, content=content, headers={"Content-Length": str(len(content))})

    (path, downloaded), progress = _download(handler, tmp_path / "citygml")

    assert (path, downloaded) == (tmp_path / "citygml" / "2464.zip", True)
    assert requests == [PACKAGE_URL]
    assert path.read_bytes() == content
    assert progress[-1] == (len(content), len(content))
    assert sheet_names(path) == ["2464/2464_M-34-39-a.gml"]
    assert len(list(read_citygml(path))) == 4


def test_existing_package_is_kept_unless_refresh(tmp_path):
    path = tmp_path / "2464.zip"
    path.write_bytes(b"stara paczka")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(200, content=_package_bytes())

    (kept, downloaded), _ = _download(handler, tmp_path)
    assert (kept, downloaded, calls) == (path, False, [])
    assert path.read_bytes() == b"stara paczka"

    (_, downloaded), _ = _download(handler, tmp_path, refresh=True)
    assert downloaded and len(calls) == 1
    assert path.read_bytes() == _package_bytes()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        # Strona błędu zamiast paczki
        (b"<html>Przerwa techniczna</html>", "Uszkodzona paczka ZIP"),
        (b"", "Uszkodzona paczka ZIP"),
    ],
)
def test_response_that_is_not_package_keeps_previous_file(tmp_path, content, message):
    path = tmp_path / "2464.zip"
    path.write_bytes(b"poprzednia paczka")

    with pytest.raises(CityGmlError, match=message):
        _download(lambda request: httpx2.Response(200, content=content), tmp_path, refresh=True)

    assert path.read_bytes() == b"poprzednia paczka"
    assert sorted(child.name for child in tmp_path.iterdir()) == ["2464.zip"]


def test_package_without_gml_sheets_is_rejected(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("2464/opis.txt", "brak arkuszy")

    with pytest.raises(CityGmlError, match="nie zawiera arkuszy"):
        _download(lambda request: httpx2.Response(200, content=buffer.getvalue()), tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_server_error_is_retried(tmp_path):
    responses = [httpx2.Response(503), httpx2.Response(200, content=_package_bytes())]

    (path, downloaded), _ = _download(lambda request: responses.pop(0), tmp_path)

    assert downloaded and path.is_file()
    assert responses == []


def test_package_path_requires_url():
    with pytest.raises(CityGmlError, match="Brak adresu url"):
        package_path(CityGmlSource(axis_order=AxisOrder.EAST_NORTH))
