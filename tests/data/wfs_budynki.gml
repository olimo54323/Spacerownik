<?xml version="1.0" encoding="utf-8"?>
<!--
  Próbka SYNTETYCZNA w strukturze odpowiedzi WFS EGiB powiatu 2464 (Intergraph GeoMedia, WFS 2.0, GML 3.2).
  Identyfikatory (obręb 9999) i współrzędne są zmyślone; kolejność osi jak w usłudze: (północ, wschód).
  Budynek 2 ma geometrię MultiSurface z dwiema częściami (w usłudze 6 takich budynków).
-->
<wfs:FeatureCollection numberMatched="3" numberReturned="3" timeStamp="2026-11-22T19:43:52" xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns="http://www.intergraph.com/geomedia/gml" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:gmgml="http://www.intergraph.com/geomedia/gml" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<wfs:boundedBy>
<gml:Envelope srsName="urn:ogc:def:crs:EPSG::2180">
<gml:lowerCorner>330005 508005</gml:lowerCorner>
<gml:upperCorner>330025 508055</gml:upperCorner>
</gml:Envelope>
</wfs:boundedBy>
<wfs:member>
<gmgml:budynki gml:id="budynki.246401_1_9999_1_BUD">
<gmgml:ID_BUDYNKU>246401_1.9999.1_BUD</gmgml:ID_BUDYNKU>
<gmgml:RODZAJ>m</gmgml:RODZAJ>
<gmgml:DATA>2026-11-21T01:01:31</gmgml:DATA>
<gmgml:geom>
<gml:Polygon srsName="urn:ogc:def:crs:EPSG::2180">
<gml:exterior>
<gml:LinearRing>
<gml:posList srsDimension="2">330005 508005 330005 508015 330015 508015 330015 508005 330005 508005</gml:posList>
</gml:LinearRing>
</gml:exterior>
</gml:Polygon>
</gmgml:geom>
</gmgml:budynki>
</wfs:member>
<wfs:member>
<gmgml:budynki gml:id="budynki.246401_1_9999_2_BUD">
<gmgml:ID_BUDYNKU>246401_1.9999.2_BUD</gmgml:ID_BUDYNKU>
<gmgml:RODZAJ>g</gmgml:RODZAJ>
<gmgml:DATA>2026-11-21T01:01:31</gmgml:DATA>
<gmgml:geom>
<gml:MultiSurface srsName="urn:ogc:def:crs:EPSG::2180">
<gml:surfaceMember>
<gml:Polygon>
<gml:exterior>
<gml:LinearRing>
<gml:posList srsDimension="2">330002 508032 330002 508038 330008 508038 330008 508032 330002 508032</gml:posList>
</gml:LinearRing>
</gml:exterior>
</gml:Polygon>
</gml:surfaceMember>
<gml:surfaceMember>
<gml:Polygon>
<gml:exterior>
<gml:LinearRing>
<gml:posList srsDimension="2">330022 508052 330022 508058 330028 508058 330028 508052 330022 508052</gml:posList>
</gml:LinearRing>
</gml:exterior>
</gml:Polygon>
</gml:surfaceMember>
</gml:MultiSurface>
</gmgml:geom>
</gmgml:budynki>
</wfs:member>
<wfs:member>
<gmgml:budynki gml:id="budynki.246401_1_9999_3_BUD">
<gmgml:ID_BUDYNKU>246401_1.9999.3_BUD</gmgml:ID_BUDYNKU>
<gmgml:RODZAJ>i</gmgml:RODZAJ>
<gmgml:DATA>2026-11-21T01:04:03</gmgml:DATA>
<gmgml:geom>
<gml:Polygon srsName="urn:ogc:def:crs:EPSG::2180">
<gml:exterior>
<gml:LinearRing>
<gml:posList srsDimension="2">330045 508005 330045 508012 330055 508012 330055 508005 330045 508005</gml:posList>
</gml:LinearRing>
</gml:exterior>
</gml:Polygon>
</gmgml:geom>
</gmgml:budynki>
</wfs:member>
</wfs:FeatureCollection>
