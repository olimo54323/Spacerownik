"""Strumieniowy odczyt obiektów z dokumentu GML (odpowiedź WFS albo plik).

W pamięci jest naraz tylko jeden element członkowski (wfs:member, gml:featureMember, gml:featureMembers,
cityObjectMember z CityGML). Obsługiwane są GML 3.1 i 3.2, WFS 2.0 i CityGML 2.0; kolejność elementów i wielkość
liter w nazwach pól nie mają znaczenia. Atrybuty generyczne CityGML (gen:stringAttribute name="…") są właściwościami
o nazwie z atrybutu `name`.
Przeniesienie `GmlFeatureReader` i `FeatureRecord` z GeoBench.
"""

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import BinaryIO

from lxml import etree

from spacerownik.importers.gml_geometry import SourceGeometry, is_geometry_element, is_gml_namespace, parse_geometry

WFS_NAMESPACE_PREFIX = "http://www.opengis.net/wfs"
# CityGML 1.0 i 2.0: moduł główny (cityObjectMember) i atrybuty generyczne mają przestrzenie nazw z tym początkiem
CITYGML_NAMESPACE_PREFIX = "http://www.opengis.net/citygml"
CITYGML_GENERICS_NAMESPACE_PREFIX = "http://www.opengis.net/citygml/generics"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_XLINK_TITLE = "{http://www.w3.org/1999/xlink}title"


@dataclass(frozen=True)
class FeatureProperty:
    """Właściwość obiektu: tekst elementu albo odnośnik xlink (href i title)."""

    name: str
    value: str | None
    href: str | None = None
    title: str | None = None


@dataclass
class FeatureRecord:
    """Obiekt odczytany ze źródła, niezależny od tabeli docelowej.

    Nazwy właściwości porównujemy bez rozróżniania wielkości liter, bo usługi różnią się zapisem
    (ID_BUDYNKU, id_budynku). Zagnieżdżone pola (idIIP/Identyfikator/lokalnyId) są dostępne po nazwie liścia.
    Geometrie i błędy ich odczytu są zapisane pod nazwą właściwości (np. geom, geometria).
    """

    type_name: str
    gml_id: str | None
    properties: list[FeatureProperty] = field(default_factory=list)
    geometries: dict[str, SourceGeometry] = field(default_factory=dict)
    geometry_errors: dict[str, str] = field(default_factory=dict)

    def find(self, name: str) -> FeatureProperty | None:
        """Pierwsza właściwość o danej nazwie."""
        wanted = name.lower()
        return next((prop for prop in self.properties if prop.name.lower() == wanted), None)

    def find_all(self, name: str) -> list[FeatureProperty]:
        """Wszystkie właściwości o danej nazwie w kolejności z pliku (pola powtarzalne, np. profilPodstawowy)."""
        wanted = name.lower()
        return [prop for prop in self.properties if prop.name.lower() == wanted]

    def value(self, name: str) -> str | None:
        """Tekst właściwości; None, gdy jej brak albo jest pusta."""
        prop = self.find(name)
        return prop.value if prop is not None else None

    def geometry(self, name: str) -> SourceGeometry | None:
        return _get_ignore_case(self.geometries, name)

    def geometry_error(self, name: str) -> str | None:
        """Powód, dla którego geometrii z tej właściwości nie dało się odczytać."""
        return _get_ignore_case(self.geometry_errors, name)


def read_features(source: str | os.PathLike | BinaryIO) -> Iterator[FeatureRecord]:
    """Obiekty z dokumentu GML po kolei (generator); `source` to ścieżka albo plik otwarty w trybie binarnym."""
    if isinstance(source, os.PathLike):
        source = os.fspath(source)
    # Bez rozwijania encji i bez sieci: dokument może pochodzić z zewnętrznej usługi
    context = etree.iterparse(
        source,
        events=("end",),
        resolve_entities=False,
        no_network=True,
        remove_comments=True,
        remove_pis=True,
    )
    for _, element in context:
        if not _is_member(element):
            continue
        for feature in _elements(element):
            yield _read_feature(feature)
        # Zwolnienie pamięci: czyścimy przetworzony element i usuwamy z drzewa elementy przed nim
        element.clear()
        while element.getprevious() is not None:
            del element.getparent()[0]


def _is_member(element: etree._Element) -> bool:
    qname = etree.QName(element)
    if qname.localname == "member":
        return qname.namespace is not None and qname.namespace.startswith(WFS_NAMESPACE_PREFIX)
    if qname.localname == "cityObjectMember":
        return qname.namespace is not None and qname.namespace.startswith(CITYGML_NAMESPACE_PREFIX)
    return qname.localname in ("featureMember", "featureMembers") and is_gml_namespace(qname.namespace)


def _read_feature(feature: etree._Element) -> FeatureRecord:
    gml_id = next((value for key, value in feature.attrib.items() if _is_gml_attribute(key, "id")), None)
    record = FeatureRecord(type_name=etree.QName(feature).localname, gml_id=gml_id)
    for child in _elements(feature):
        _read_property(child, record)
    return record


def _read_property(element: etree._Element, record: FeatureRecord) -> None:
    qname = etree.QName(element)
    if qname.localname == "boundedBy" and is_gml_namespace(qname.namespace):
        return  # zasięg obiektu – nie jest atrybutem
    if _is_generic_attribute(element):
        # <gen:stringAttribute name="buildingId"><gen:value>…</gen:value></gen:stringAttribute>
        value = next((child for child in _elements(element) if etree.QName(child).localname == "value"), None)
        text = (value.text or "").strip() if value is not None else ""
        record.properties.append(FeatureProperty(element.get("name"), text or None))
        return

    children = _elements(element)
    geometry_element = next((child for child in children if is_geometry_element(child)), None)
    if geometry_element is not None:
        try:
            record.geometries[qname.localname] = parse_geometry(geometry_element)
        except ValueError as error:
            # Błąd jednej geometrii nie przerywa odczytu; importer odrzuci tylko tę geometrię
            record.geometry_errors[qname.localname] = str(error)
        return

    if children:
        # Pole złożone (np. idIIP/Identyfikator): spłaszczamy do liści
        for child in children:
            _read_property(child, record)
        return

    text = (element.text or "").strip()
    record.properties.append(
        FeatureProperty(qname.localname, text or None, element.get(_XLINK_HREF), element.get(_XLINK_TITLE))
    )


def _is_generic_attribute(element: etree._Element) -> bool:
    """Atrybut generyczny CityGML z nazwą (stringAttribute, intAttribute, doubleAttribute, dateAttribute…)."""
    qname = etree.QName(element)
    return (
        qname.namespace is not None
        and qname.namespace.startswith(CITYGML_GENERICS_NAMESPACE_PREFIX)
        and qname.localname.endswith("Attribute")
        and element.get("name") is not None
    )


def _is_gml_attribute(key: str, local_name: str) -> bool:
    qname = etree.QName(key)
    return qname.localname == local_name and is_gml_namespace(qname.namespace)


def _elements(element: etree._Element) -> list[etree._Element]:
    """Elementy potomne bez komentarzy i instrukcji przetwarzania."""
    return [child for child in element if isinstance(child.tag, str)]


def _get_ignore_case[T](items: dict[str, T], name: str) -> T | None:
    wanted = name.lower()
    return next((value for key, value in items.items() if key.lower() == wanted), None)
