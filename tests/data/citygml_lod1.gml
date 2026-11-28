<?xml version="1.0" encoding="UTF-8"?>
<!--
  Syntetyczna próbka modelu 3D budynków LoD1 w strukturze plików GUGiK (CityGML 2.0, arkusz powiatu 2464).
  Identyfikatory, współrzędne i wysokości są zmyślone; układ, kolejność osi (wschód, północ, wysokość) i atrybuty
  generyczne jak w prawdziwych plikach. Z to wysokości bezwzględne (m n.p.m.).
  Budynki ułożone względem próbek EGiB (wfs_budynki.gml, EPSG:2180):
  - A: obrys 508005–508015 × 330005–330015, ten sam co budynek EGiB 246401_1.9999.1_BUD; pełna bryła ze ścianami;
  - B: obrys 508034–508040 × 330002–330008, częściowo na pierwszej części budynku 246401_1.9999.2_BUD;
  - C: obrys 508070–508080 × 330070–330080, bez odpowiednika w EGiB;
  - D: obrys 508100–508130 × 330000–330030 z dziedzińcem 508110–508120 × 330010–330020, bez measuredHeight
    (wysokość z Z: 252,40 − 240,00 = 12,40 m).
  B, C i D mają tylko podstawę, dach i jedną ścianę – ściany pionowe nie wpływają na obrys.
-->
<CityModel xmlns="http://www.opengis.net/citygml/2.0" xmlns:gml="http://www.opengis.net/gml"
    xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gen="http://www.opengis.net/citygml/generics/2.0">
  <gml:boundedBy>
    <gml:Envelope srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">
      <gml:lowerCorner>508005 330000 240</gml:lowerCorner>
      <gml:upperCorner>508130 330080 262</gml:upperCorner>
    </gml:Envelope>
  </gml:boundedBy>
  <cityObjectMember>
    <bldg:Building gml:id="ID-2464-0000000A-0000-0000-0000-00000000000A">
      <gen:stringAttribute name="buildingId"><gen:value>0000000A-0000-0000-0000-00000000000A</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="przestNazw"><gen:value>PL.PZGiK.238.BDOT10k</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="wersjaId"><gen:value>2023-11-02T00:00:00</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="zrodloDach"><gen:value>ALS_II</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="aktZrodla"><gen:value>2024</gen:value></gen:stringAttribute>
      <bldg:roofType>1000</bldg:roofType>
      <bldg:measuredHeight uom="meter">6.5</bldg:measuredHeight>
      <bldg:lod1Solid>
        <gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">
          <gml:exterior>
            <gml:CompositeSurface>
              <!-- podstawa -->
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508005 330005 250 508005 330015 250 508015 330015 250 508015 330005 250 508005 330005 250</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <!-- ściany -->
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508005 330005 250 508015 330005 250 508015 330005 256.5 508005 330005 256.5 508005 330005 250</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508015 330005 250 508015 330015 250 508015 330015 256.5 508015 330005 256.5 508015 330005 250</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508015 330015 250 508005 330015 250 508005 330015 256.5 508015 330015 256.5 508015 330015 250</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508005 330015 250 508005 330005 250 508005 330005 256.5 508005 330015 256.5 508005 330015 250</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <!-- dach -->
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508005 330005 256.5 508015 330005 256.5 508015 330015 256.5 508005 330015 256.5 508005 330005 256.5</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
            </gml:CompositeSurface>
          </gml:exterior>
        </gml:Solid>
      </bldg:lod1Solid>
    </bldg:Building>
  </cityObjectMember>
  <cityObjectMember>
    <bldg:Building gml:id="ID-2464-0000000B-0000-0000-0000-00000000000B">
      <gen:stringAttribute name="buildingId"><gen:value>0000000B-0000-0000-0000-00000000000B</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="przestNazw"><gen:value>PL.PZGiK.238.BDOT10k</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="wersjaId"><gen:value>2023-11-02T00:00:00</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="zrodloDach"><gen:value>ALS_II</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="aktZrodla"><gen:value>2024</gen:value></gen:stringAttribute>
      <bldg:roofType>1000</bldg:roofType>
      <bldg:measuredHeight uom="meter">3.2</bldg:measuredHeight>
      <bldg:lod1Solid>
        <gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">
          <gml:exterior>
            <gml:CompositeSurface>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508034 330002 251 508034 330008 251 508040 330008 251 508040 330002 251 508034 330002 251</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508034 330002 251 508040 330002 251 508040 330002 254.2 508034 330002 254.2 508034 330002 251</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508034 330002 254.2 508040 330002 254.2 508040 330008 254.2 508034 330008 254.2 508034 330002 254.2</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
            </gml:CompositeSurface>
          </gml:exterior>
        </gml:Solid>
      </bldg:lod1Solid>
    </bldg:Building>
  </cityObjectMember>
  <cityObjectMember>
    <bldg:Building gml:id="ID-2464-0000000C-0000-0000-0000-00000000000C">
      <gen:stringAttribute name="buildingId"><gen:value>0000000C-0000-0000-0000-00000000000C</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="przestNazw"><gen:value>PL.PZGiK.238.BDOT10k</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="wersjaId"><gen:value>2022-05-10T00:00:00</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="zrodloDach"><gen:value>ALS_II</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="aktZrodla"><gen:value>2024</gen:value></gen:stringAttribute>
      <bldg:roofType>1000</bldg:roofType>
      <bldg:measuredHeight uom="meter">9.75</bldg:measuredHeight>
      <bldg:lod1Solid>
        <gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">
          <gml:exterior>
            <gml:CompositeSurface>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508070 330070 252 508070 330080 252 508080 330080 252 508080 330070 252 508070 330070 252</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508070 330070 252 508080 330070 252 508080 330070 261.75 508070 330070 261.75 508070 330070 252</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508070 330070 261.75 508080 330070 261.75 508080 330080 261.75 508070 330080 261.75 508070 330070 261.75</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
            </gml:CompositeSurface>
          </gml:exterior>
        </gml:Solid>
      </bldg:lod1Solid>
    </bldg:Building>
  </cityObjectMember>
  <cityObjectMember>
    <bldg:Building gml:id="ID-2464-0000000D-0000-0000-0000-00000000000D">
      <gen:stringAttribute name="buildingId"><gen:value>0000000D-0000-0000-0000-00000000000D</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="przestNazw"><gen:value>PL.PZGiK.238.BDOT10k</gen:value></gen:stringAttribute>
      <gen:stringAttribute name="aktZrodla"><gen:value>2024</gen:value></gen:stringAttribute>
      <bldg:roofType>1000</bldg:roofType>
      <bldg:lod1Solid>
        <gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">
          <gml:exterior>
            <gml:CompositeSurface>
              <gml:surfaceMember><gml:Polygon>
                <gml:exterior><gml:LinearRing>
                  <gml:posList>508100 330000 240 508100 330030 240 508130 330030 240 508130 330000 240 508100 330000 240</gml:posList>
                </gml:LinearRing></gml:exterior>
                <gml:interior><gml:LinearRing>
                  <gml:posList>508110 330010 240 508120 330010 240 508120 330020 240 508110 330020 240 508110 330010 240</gml:posList>
                </gml:LinearRing></gml:interior>
              </gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
                <gml:posList>508110 330010 240 508110 330020 240 508110 330020 252.4 508110 330010 252.4 508110 330010 240</gml:posList>
              </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>
              <gml:surfaceMember><gml:Polygon>
                <gml:exterior><gml:LinearRing>
                  <gml:posList>508100 330000 252.4 508130 330000 252.4 508130 330030 252.4 508100 330030 252.4 508100 330000 252.4</gml:posList>
                </gml:LinearRing></gml:exterior>
                <gml:interior><gml:LinearRing>
                  <gml:posList>508110 330010 252.4 508110 330020 252.4 508120 330020 252.4 508120 330010 252.4 508110 330010 252.4</gml:posList>
                </gml:LinearRing></gml:interior>
              </gml:Polygon></gml:surfaceMember>
            </gml:CompositeSurface>
          </gml:exterior>
        </gml:Solid>
      </bldg:lod1Solid>
    </bldg:Building>
  </cityObjectMember>
</CityModel>
