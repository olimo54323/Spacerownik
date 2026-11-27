"""Obiekty warstwy WFS zamienione na wiersze tabeli docelowej, z kontrolą jakości liczoną w raporcie importu.

Wspólna część importu warstw EGiB i EMUiA (pętla `EgibImporter` z GeoBench bez zapisu do bazy):
obiekty innych typów są pomijane, obiekty z błędnymi polami odrzucane z powodem, a powtórzony identyfikator
(np. na styku stron WFS) pomijany – wygrywa pierwszy. Zapis do bazy tylko konsumuje wynik.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from spacerownik.importers import egib, emuia
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError
from spacerownik.importers.gml_features import FeatureRecord
from spacerownik.importers.report import ImportReport, MappedFeature
from spacerownik.importers.sources import WfsLayer, WfsTarget


@dataclass(frozen=True)
class _LayerMapping:
    map: Callable[[FeatureRecord, AxisOrder], MappedFeature[Any]]
    # Klucz biznesowy wiersza (kontrola duplikatów i identyfikator w raporcie)
    key: Callable[[Any], str]
    # Pole z identyfikatorem obiektu do raportu, gdy mapowanie się nie powiodło
    id_field: str


_MAPPINGS = {
    WfsTarget.DZIALKA: _LayerMapping(egib.map_dzialka, lambda row: row.id_dzialki, "ID_DZIALKI"),
    WfsTarget.BUDYNEK: _LayerMapping(egib.map_budynek, lambda row: row.id_budynku, "ID_BUDYNKU"),
    # UUID jako tekst w jednolitej postaci: ten sam identyfikator zapisany innymi literami to duplikat
    WfsTarget.ADRES_PUNKT: _LayerMapping(emuia.map_adres_punkt, lambda row: str(row.id_iip), "ID_IIP"),
    WfsTarget.MIEJSCOWOSC: _LayerMapping(emuia.map_miejscowosc, lambda row: row.id_miejscowosci, "ID_MIEJSCOWOSCI"),
}


def map_layer(
    records: Iterable[FeatureRecord], layer: WfsLayer, axis_order: AxisOrder, report: ImportReport
) -> Iterator[Any]:
    """Wiersze tabeli docelowej warstwy po kolei (generator); liczniki i powody trafiają do `report`."""
    mapping = _MAPPINGS[layer.target]
    type_name = layer.local_type_name
    seen: set[str] = set()
    for record in records:
        report.read += 1
        if record.type_name.lower() != type_name.lower():
            report.skip(record.type_name)
            continue
        try:
            mapped = mapping.map(record, axis_order)
        except FeatureMappingError as error:
            report.reject(record.type_name, record.value(mapping.id_field) or record.gml_id, str(error))
            continue

        key = mapping.key(mapped.entity)
        if key in seen:
            report.duplicates += 1
            continue
        seen.add(key)
        report.accept(type_name, key, mapped)
        yield mapped.entity
