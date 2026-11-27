"""Testy strumieniowego odczytu obiektów GML (WFS 2.0, GML 3.1 i 3.2)."""

import io

from spacerownik.importers.gml_features import read_features

POLYGON = (
    '<gml:Polygon srsName="urn:ogc:def:crs:EPSG::2180"><gml:exterior><gml:LinearRing>'
    "<gml:posList>0 0 10 0 10 10 0 10 0 0</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>"
)

# Odpowiedź WFS 2.0 w stylu usługi EGiB powiatu 2464 (GeoMedia)
WFS_RESPONSE = f"""<?xml version="1.0" encoding="utf-8"?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"
    xmlns:gmgml="http://www.intergraph.com/geomedia/gml" numberMatched="2" numberReturned="2">
  <wfs:boundedBy><gml:Envelope><gml:lowerCorner>0 0</gml:lowerCorner></gml:Envelope></wfs:boundedBy>
  <wfs:member>
    <gmgml:dzialki gml:id="dzialki.1">
      <gmgml:ID_DZIALKI>246401_1.0095.58/4</gmgml:ID_DZIALKI>
      <gmgml:NUMER_DZIALKI>58/4</gmgml:NUMER_DZIALKI>
      <gmgml:geom>{POLYGON}</gmgml:geom>
    </gmgml:dzialki>
  </wfs:member>
  <wfs:member>
    <gmgml:dzialki gml:id="dzialki.2">
      <gmgml:ID_DZIALKI>246401_1.0095.59/1</gmgml:ID_DZIALKI>
      <gmgml:geom>{POLYGON}</gmgml:geom>
    </gmgml:dzialki>
  </wfs:member>
</wfs:FeatureCollection>
"""

# Strefa w stylu planu ogólnego (schemat APP 2.0)
PLAN_DOCUMENT = f"""<?xml version="1.0" encoding="utf-8"?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"
    xmlns:app="https://www.gov.pl/static/zagospodarowanieprzestrzenne/schemas/app/2.0"
    xmlns:xlink="http://www.w3.org/1999/xlink">
  <wfs:member>
    <app:StrefaPlanistyczna gml:id="strefa.1">
      <gml:boundedBy><gml:Envelope><gml:lowerCorner>0 0</gml:lowerCorner></gml:Envelope></gml:boundedBy>
      <app:idIIP><app:Identyfikator>
        <app:przestrzenNazw>PL.ZIPPZP.9398/246401-POG</app:przestrzenNazw>
        <app:lokalnyId>1SPU</app:lokalnyId>
      </app:Identyfikator></app:idIIP>
      <app:nazwa xlink:href="https://example.invalid/RodzajStrefyKod/strefaUslugowa" xlink:title="usługowa"/>
      <app:maksWysokoscZabudowy uom="m">12.0</app:maksWysokoscZabudowy>
      <app:nazwaAlternatywna></app:nazwaAlternatywna>
      <app:geometria>{POLYGON}</app:geometria>
    </app:StrefaPlanistyczna>
  </wfs:member>
</wfs:FeatureCollection>
"""


def _read(document: str, bom: bool = False) -> list:
    data = document.encode("utf-8")
    return list(read_features(io.BytesIO(b"\xef\xbb\xbf" + data if bom else data)))


def test_wfs_members_are_read_as_records():
    records = _read(WFS_RESPONSE)

    assert [record.type_name for record in records] == ["dzialki", "dzialki"]
    assert [record.gml_id for record in records] == ["dzialki.1", "dzialki.2"]
    assert records[0].value("ID_DZIALKI") == "246401_1.0095.58/4"
    assert records[1].value("NUMER_DZIALKI") is None


def test_property_names_are_case_insensitive():
    record = _read(WFS_RESPONSE)[0]

    assert record.value("id_dzialki") == "246401_1.0095.58/4"
    assert record.geometry("GEOM") is not None


def test_geometry_is_parsed_with_srs_name():
    geometry = _read(WFS_RESPONSE)[0].geometry("geom")

    assert geometry.srs_name == "urn:ogc:def:crs:EPSG::2180"
    assert geometry.geometry.area == 100.0


def test_gml_feature_member_and_feature_members():
    document = f"""<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml" xmlns:x="urn:x">
      <gml:featureMember><x:A gml:id="a1"><x:geom>{POLYGON}</x:geom></x:A></gml:featureMember>
      <gml:featureMembers><x:B gml:id="b1"/><x:B gml:id="b2"/></gml:featureMembers>
    </gml:FeatureCollection>"""

    records = _read(document)

    assert [(record.type_name, record.gml_id) for record in records] == [("A", "a1"), ("B", "b1"), ("B", "b2")]
    assert records[0].geometry("geom") is not None  # GML 3.1 (przestrzeń nazw bez wersji)


def test_plan_zone_fields_are_flattened_and_read():
    record = _read(PLAN_DOCUMENT)[0]

    assert record.value("lokalnyId") == "1SPU"
    assert record.value("przestrzenNazw") == "PL.ZIPPZP.9398/246401-POG"
    assert record.find("nazwa").href.endswith("/strefaUslugowa")
    assert record.find("nazwa").title == "usługowa"
    assert record.value("maksWysokoscZabudowy") == "12.0"
    assert record.find("nazwaAlternatywna") is not None
    assert record.value("nazwaAlternatywna") is None
    assert record.find("boundedBy") is None
    assert record.geometry("geometria") is not None


def test_document_with_bom_is_read():
    # Plik planu ogólnego Częstochowy zaczyna się od znacznika BOM UTF-8
    assert len(_read(PLAN_DOCUMENT, bom=True)) == 1


def test_unsupported_geometry_is_reported_and_reading_continues():
    document = WFS_RESPONSE.replace(
        f"<gmgml:geom>{POLYGON}</gmgml:geom>",
        "<gmgml:geom><gml:LineString><gml:posList>0 0 10 10</gml:posList></gml:LineString></gmgml:geom>",
        1,
    )

    records = _read(document)

    assert len(records) == 2
    assert records[0].geometry("geom") is None
    assert "LineString" in records[0].geometry_error("geom")
    assert records[1].geometry("geom") is not None


def test_point_geometry_is_read():
    # Punkt adresowy w stylu usługi EMUiA (pole geom_spa)
    document = WFS_RESPONSE.replace(
        f"<gmgml:geom>{POLYGON}</gmgml:geom>",
        '<gmgml:geom_spa><gml:Point srsName="urn:ogc:def:crs:EPSG::2180">'
        "<gml:pos>324683.46 507749.86</gml:pos></gml:Point></gmgml:geom_spa>",
        1,
    )

    geometry = _read(document)[0].geometry("geom_spa")

    assert geometry.geometry.geom_type == "Point"
    assert (geometry.geometry.x, geometry.geometry.y) == (324683.46, 507749.86)
    assert geometry.srs_name == "urn:ogc:def:crs:EPSG::2180"


def test_features_are_read_from_file(tmp_path):
    path = tmp_path / "strona.gml"
    path.write_text(WFS_RESPONSE, encoding="utf-8")

    assert len(list(read_features(path))) == 2
