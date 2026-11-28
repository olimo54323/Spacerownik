"""Testy przygotowania wierszy do COPY i opisu tabel importu, bez bazy."""

import dataclasses
from decimal import Decimal

import pytest
import shapely
from shapely import MultiPolygon, Point, box

from spacerownik.db.bulk import copy_row, copy_value
from spacerownik.db.tables import (
    ADRES_PUNKT,
    AKT_PLANOWANIA,
    BUDYNEK,
    BUDYNEK_LOD1,
    DZIALKA,
    MIEJSCOWOSC,
    REGULACJA,
    STREFA_PLANISTYCZNA,
    STREFA_PROFIL,
)
from spacerownik.importers.citygml import BudynekLod1
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.egib import Budynek, Dzialka
from spacerownik.importers.emuia import AdresPunkt, Miejscowosc
from spacerownik.importers.load import TABLES, load_wfs_layer
from spacerownik.importers.plan import AktPlanowania, ProfilStrefy, Regulacja, StrefaPlanistyczna
from spacerownik.importers.sources import WfsLayer, WfsSource, WfsTarget
from spacerownik.importers.wfs_cache import CacheIncompleteError, WfsCache

# EWKB little endian: bajt kolejności 01, typ MultiPolygon (6) z flagą SRID 0x20000000, SRID 2180 (0x0884)
EWKB_MULTIPOLYGON_2180_PREFIX = "010600002084080000"


@dataclasses.dataclass
class _Row:
    nazwa: str
    geom: Point | None


def test_geometry_is_ewkb_hex_with_srid_2180():
    geometry = MultiPolygon([box(0, 0, 1, 1)])

    value = copy_value(geometry)

    assert value.upper().startswith(EWKB_MULTIPOLYGON_2180_PREFIX)
    decoded = shapely.from_wkb(value)
    assert shapely.get_srid(decoded) == 2180
    assert decoded.equals(geometry)
    assert shapely.get_srid(geometry) == 0  # geometria wiersza nie jest zmieniana


@pytest.mark.parametrize("value", [None, "1SU", 7, Decimal("1.5")])
def test_other_values_are_passed_unchanged(value):
    assert copy_value(value) is value


def test_row_takes_columns_in_order_and_constants_first():
    row = _Row("ulica", None)

    assert copy_row(row, ("geom", "nazwa")) == (None, "ulica")
    assert copy_row(row, ("akt_planowania_oid", "nazwa"), {"akt_planowania_oid": 5}) == (5, "ulica")


@pytest.mark.parametrize(
    ("table", "row_type", "constants"),
    [
        (DZIALKA, Dzialka, set()),
        (BUDYNEK, Budynek, set()),
        (ADRES_PUNKT, AdresPunkt, {"pobrano"}),
        (MIEJSCOWOSC, Miejscowosc, {"pobrano"}),
        (AKT_PLANOWANIA, AktPlanowania, set()),
        (STREFA_PLANISTYCZNA, StrefaPlanistyczna, {"akt_planowania_oid"}),
        (REGULACJA, Regulacja, {"akt_planowania_oid"}),
        (STREFA_PROFIL, ProfilStrefy, {"akt_planowania_oid"}),
        (BUDYNEK_LOD1, BudynekLod1, set()),
    ],
)
def test_table_columns_are_row_fields_and_import_constants(table, row_type, constants):
    # Pola zapisywane do innej tabeli: profile strefy trafiają do spacerownik.strefa_profil
    other_table = {"profile"}
    fields = {field.name for field in dataclasses.fields(row_type)} - other_table

    assert set(table.columns) == fields | constants
    assert len(table.columns) == len(set(table.columns))
    assert table.geometry_column is None or table.geometry_column in table.columns


def test_every_wfs_target_has_table():
    assert set(TABLES) == set(WfsTarget)


def test_loading_layer_missing_in_cache_is_an_error_before_database(tmp_path):
    layer = WfsLayer(name="dzialki", type_name="gmgml:dzialki", target=WfsTarget.DZIALKA, sort_by="ID_DZIALKI")
    source = WfsSource(name="test", url="https://example.com/wfs", axis_order=AxisOrder.NORTH_EAST, layers=(layer,))

    # Bez połączenia: brak warstwy w cache musi zostać zgłoszony, zanim import dotknie bazy
    with pytest.raises(CacheIncompleteError, match="najpierw ją pobierz"):
        load_wfs_layer(None, WfsCache(tmp_path), source, layer)
