"""Testy zamiany warstwy WFS na wiersze tabeli z kontrolą jakości w raporcie importu."""

from pathlib import Path

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.layers import map_layer
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import WfsLayer, WfsTarget

DATA = Path(__file__).parent / "data"

DZIALKI = WfsLayer(name="dzialki", type_name="gmgml:dzialki", target=WfsTarget.DZIALKA, sort_by="ID_DZIALKI")
ADRESY = WfsLayer(
    name="punkty_adresowe", type_name="gmgml:punkty_adresowe", target=WfsTarget.ADRES_PUNKT, sort_by="ID_IIP"
)


def _map(file_name: str, layer: WfsLayer) -> tuple[list, ImportReport]:
    report = ImportReport()
    rows = list(map_layer(read_features(DATA / file_name), layer, AxisOrder.NORTH_EAST, report))
    return rows, report


def test_parcels_are_mapped_and_repair_is_reported():
    rows, report = _map("wfs_dzialki.gml", DZIALKI)

    assert [row.id_dzialki for row in rows] == ["246401_1.9999.1", "246401_1.9999.2/1", "246401_1.9999.3"]
    assert (report.read, report.geometry_valid, report.geometry_repaired) == (3, 2, 1)
    assert report.warnings[0].id == "246401_1.9999.3"
    assert report.warnings[0].message.startswith("Geometria naprawiona: Self-intersection")
    assert not report.rejected


def test_addresses_reject_missing_number_and_skip_duplicate_identifier():
    rows, report = _map("wfs_punkty_adresowe.gml", ADRESY)

    assert [row.numer_porzadkowy for row in rows] == ["1", "53/55"]
    assert report.read == 4
    assert report.duplicates == 1  # punkt 4 powtarza identyfikator punktu 1 innymi literami
    assert len(report.rejected) == 1
    assert report.rejected[0].id == "0A1B2C3D-0000-4000-8000-000000000003"
    assert report.rejected[0].reason == "Brak pola NUMER_PORZADKOWY."
    assert report.geometry_valid == 2
    assert not report.warnings


def test_objects_of_other_types_are_skipped():
    rows, report = _map("wfs_budynki.gml", DZIALKI)

    assert rows == []
    assert report.read == 3
    assert report.skipped_by_type == {"budynki": 3}


def test_rows_are_produced_lazily():
    report = ImportReport()

    rows = map_layer(read_features(DATA / "wfs_dzialki.gml"), DZIALKI, AxisOrder.NORTH_EAST, report)
    first = next(rows)

    assert first.id_dzialki == "246401_1.9999.1"
    assert report.read == 1
