"""Testy klienta WFS i cache stron na atrapie usługi (httpx2.MockTransport), bez sieci."""

import asyncio
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from lxml import etree

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.sources import EgibTarget, WfsLayer, WfsSource
from spacerownik.importers.wfs import WfsClient, WfsError, build_get_feature_url, validate_page
from spacerownik.importers.wfs_cache import CacheIncompleteError, WfsCache, WfsManifest, download_layer

LAYER = WfsLayer(name="dzialki", type_name="ns:dzialki", target=EgibTarget.DZIALKA, sort_by="ID_DZIALKI")
SOURCE = WfsSource(
    name="test",
    url="https://example.com/wfs",
    axis_order=AxisOrder.NORTH_EAST,
    page_size=2,
    max_parallel_requests=2,
    namespaces="xmlns(ns,http://example.com/ns)",
    layers=(LAYER,),
)
# Ponowienia bez czekania, żeby testy były szybkie
NO_DELAYS = (0.0, 0.0, 0.0)

EXCEPTION_REPORT = (
    b'<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">'
    b'<ows:Exception exceptionCode="InvalidParameterValue">'
    b"<ows:ExceptionText>Nieznany typ ns:x</ows:ExceptionText>"
    b"</ows:Exception></ows:ExceptionReport>"
)


def _page(ids: list[str], matched: int | str) -> bytes:
    """Odpowiedź GetFeature w strukturze WFS 2.0 z obiektami o podanych identyfikatorach (bez geometrii)."""
    members = "".join(
        f'<wfs:member><ns:dzialki gml:id="d{id_}"><ns:ID_DZIALKI>{id_}</ns:ID_DZIALKI></ns:dzialki></wfs:member>'
        for id_ in ids
    )
    return (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"'
        f' xmlns:ns="http://example.com/ns" numberMatched="{matched}" numberReturned="{len(ids)}">'
        f"{members}</wfs:FeatureCollection>"
    ).encode()


class FakeService:
    """Atrapa usługi WFS: obiekty "1".."n" stronicowane według STARTINDEX i COUNT."""

    def __init__(self, total: int = 5) -> None:
        self.ids = [str(number) for number in range(1, total + 1)]
        # STARTINDEX żądań stron; żądanie liczby obiektów (COUNT=1) liczone osobno
        self.page_starts: list[int] = []
        self.count_requests = 0
        self.active = 0
        self.max_active = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        start = int(request.url.params["STARTINDEX"])
        count = int(request.url.params["COUNT"])
        if count == 1:
            self.count_requests += 1
        else:
            self.page_starts.append(start)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        # Oddanie sterowania pętli zdarzeń: równoległe żądania nakładają się w czasie
        await asyncio.sleep(0.01)
        self.active -= 1
        return httpx2.Response(200, content=_page(self.ids[start : start + count], len(self.ids)))


def _run(handler, operation):
    """Wykonuje `operation(client)` na kliencie WFS połączonym z atrapą usługi."""

    async def main():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
            return await operation(WfsClient(http, retry_delays=NO_DELAYS))

    return asyncio.run(main())


def _download(service: FakeService, cache: WfsCache, source: WfsSource = SOURCE, **options) -> WfsManifest:
    return _run(service, lambda client: download_layer(client, cache, source, source.layers[0], **options))


def _ids(cache: WfsCache, source: WfsSource = SOURCE) -> list[str | None]:
    return [record.value("ID_DZIALKI") for record in cache.read_features(source, source.layers[0])]


# --- adres żądania ---


def test_get_feature_url_contains_paging_sorting_and_namespaces():
    url = build_get_feature_url(SOURCE, LAYER, 4, 2)

    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://example.com/wfs"
    assert {name: values[0] for name, values in parse_qs(parts.query).items()} == {
        "SERVICE": "WFS",
        "VERSION": "2.0.0",
        "REQUEST": "GetFeature",
        "TYPENAMES": "ns:dzialki",
        "SRSNAME": "urn:ogc:def:crs:EPSG::2180",
        "COUNT": "2",
        "STARTINDEX": "4",
        "NAMESPACES": "xmlns(ns,http://example.com/ns)",
        "SORTBY": "ID_DZIALKI",
    }


def test_get_feature_url_keeps_existing_query_and_appends_extra_parameters():
    source = SOURCE.model_copy(update={"url": "https://example.com/wfs?map=egib", "extra_query": "&BBOX=1,2,3,4"})

    url = build_get_feature_url(source, LAYER, 0, 2)

    assert url.startswith("https://example.com/wfs?map=egib&SERVICE=WFS&")
    assert url.endswith("&BBOX=1,2,3,4")


# --- sprawdzenie strony ---


def test_validate_page_returns_number_returned(tmp_path):
    path = tmp_path / "page.gml"
    path.write_bytes(_page(["1", "2"], 5))

    assert validate_page(path) == 2


def test_validate_page_reports_service_exception(tmp_path):
    path = tmp_path / "page.gml"
    path.write_bytes(EXCEPTION_REPORT)

    with pytest.raises(WfsError, match="Nieznany typ ns:x"):
        validate_page(path)


def test_validate_page_detects_truncated_document(tmp_path):
    path = tmp_path / "page.gml"
    path.write_bytes(_page(["1", "2"], 5)[:-40])

    with pytest.raises(etree.XMLSyntaxError):
        validate_page(path)


def test_validate_page_rejects_other_document(tmp_path):
    path = tmp_path / "page.gml"
    path.write_bytes(b"<html><body>Przerwa techniczna</body></html>")

    with pytest.raises(WfsError, match="Nieoczekiwana odpowiedź"):
        validate_page(path)


# --- klient ---


def test_number_matched_reads_attribute():
    assert _run(FakeService(total=5), lambda client: client.number_matched(SOURCE, LAYER)) == 5


def test_number_matched_unknown_is_an_error():
    def handler(request):
        return httpx2.Response(200, content=_page(["1"], "unknown"))

    with pytest.raises(WfsError, match="numberMatched = unknown"):
        _run(handler, lambda client: client.number_matched(SOURCE, LAYER))


def test_download_page_retries_server_error_then_saves(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx2.Response(503)
        return httpx2.Response(200, content=_page(["1", "2"], 5))

    path = tmp_path / "page_00000.gml"
    returned = _run(handler, lambda client: client.download_page("https://example.com/wfs", path, 2))

    assert returned == 2
    assert len(calls) == 2
    assert validate_page(path) == 2
    assert [file.name for file in tmp_path.iterdir()] == ["page_00000.gml"]


def test_download_page_retries_truncated_response(tmp_path):
    responses = [_page(["1", "2"], 5)[:-40], _page(["1", "2"], 5)]

    def handler(request):
        return httpx2.Response(200, content=responses.pop(0))

    path = tmp_path / "page_00000.gml"

    assert _run(handler, lambda client: client.download_page("https://example.com/wfs", path, 2)) == 2
    assert not responses


def test_download_page_gives_up_after_last_retry(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(503)

    with pytest.raises(httpx2.HTTPStatusError):
        _run(handler, lambda client: client.download_page("https://example.com/wfs", tmp_path / "page.gml", 2))
    # Pierwsza próba i trzy ponowienia
    assert len(calls) == 4
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("response", "error"),
    [
        # Błąd zgłoszony przez usługę i błąd klienta nie miną przy ponowieniu
        (httpx2.Response(200, content=EXCEPTION_REPORT), WfsError),
        (httpx2.Response(404), httpx2.HTTPStatusError),
    ],
)
def test_download_page_does_not_retry_permanent_errors(tmp_path, response, error):
    calls = []

    def handler(request):
        calls.append(request)
        return response

    with pytest.raises(error):
        _run(handler, lambda client: client.download_page("https://example.com/wfs", tmp_path / "page.gml", 2))
    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == []


def test_download_page_rejects_truncated_page(tmp_path):
    def handler(request):
        return httpx2.Response(200, content=_page(["1"], 5))

    with pytest.raises(WfsError, match="zwrócił 1 obiektów zamiast 2"):
        _run(handler, lambda client: client.download_page("https://example.com/wfs", tmp_path / "page.gml", 2))
    assert list(tmp_path.iterdir()) == []


# --- manifest i cache ---


def test_manifest_counts_pages_and_last_page_size():
    manifest = WfsManifest(
        source="test",
        layer="dzialki",
        type_name="ns:dzialki",
        srs_name="urn:ogc:def:crs:EPSG::2180",
        sort_by="ID_DZIALKI",
        number_matched=5,
        page_size=2,
        created_utc=datetime.now(UTC),
    )

    assert manifest.page_count == 3
    assert [manifest.expected_count(page) for page in range(3)] == [2, 2, 1]
    assert manifest.model_copy(update={"number_matched": 0}).page_count == 0
    assert manifest.matches(SOURCE, LAYER)
    assert not manifest.matches(SOURCE.model_copy(update={"page_size": 3}), LAYER)


def test_download_layer_saves_all_pages_and_reads_features(tmp_path):
    service = FakeService(total=5)
    cache = WfsCache(tmp_path)

    manifest = _download(service, cache)

    assert manifest.number_matched == 5
    assert manifest.page_count == 3
    assert sorted(service.page_starts) == [0, 2, 4]
    assert cache.is_complete(SOURCE, LAYER)
    assert sorted(path.name for path in cache.layer_dir(SOURCE, LAYER).iterdir()) == [
        "manifest.json",
        "page_00000.gml",
        "page_00001.gml",
        "page_00002.gml",
    ]
    assert _ids(cache) == ["1", "2", "3", "4", "5"]


def test_download_layer_fetches_only_missing_pages(tmp_path):
    cache = WfsCache(tmp_path)
    _download(FakeService(total=5), cache)
    cache.page_path(SOURCE, LAYER, 1).unlink()
    service = FakeService(total=5)

    _download(service, cache)

    assert service.count_requests == 0
    assert service.page_starts == [2]
    assert _ids(cache) == ["1", "2", "3", "4", "5"]


def test_download_layer_refresh_downloads_everything_again(tmp_path):
    cache = WfsCache(tmp_path)
    _download(FakeService(total=5), cache)
    service = FakeService(total=6)

    manifest = _download(service, cache, refresh=True)

    assert service.count_requests == 1
    assert sorted(service.page_starts) == [0, 2, 4]
    assert manifest.number_matched == 6
    assert _ids(cache) == ["1", "2", "3", "4", "5", "6"]


def test_download_layer_starts_over_when_configuration_changed(tmp_path):
    cache = WfsCache(tmp_path)
    _download(FakeService(total=5), cache)
    source = SOURCE.model_copy(update={"page_size": 3})
    service = FakeService(total=5)

    manifest = _download(service, cache, source=source)

    assert service.count_requests == 1
    assert sorted(service.page_starts) == [0, 3]
    assert manifest.page_size == 3
    assert _ids(cache, source) == ["1", "2", "3", "4", "5"]


def test_download_layer_limits_parallel_requests(tmp_path):
    service = FakeService(total=10)

    _download(service, WfsCache(tmp_path))

    assert len(service.page_starts) == 5
    assert service.max_active == SOURCE.max_parallel_requests


def test_download_layer_reports_progress(tmp_path):
    reports = []

    _download(FakeService(total=5), WfsCache(tmp_path), progress=lambda done, total: reports.append((done, total)))

    assert reports[0] == (0, 3)
    assert reports[-1] == (3, 3)
    assert len(reports) == 4


def test_download_layer_raises_original_error_of_failed_page(tmp_path):
    service = FakeService(total=5)

    async def handler(request):
        if request.url.params["STARTINDEX"] == "2":
            return httpx2.Response(200, content=EXCEPTION_REPORT)
        return await service(request)

    with pytest.raises(WfsError, match="Nieznany typ"):
        _run(handler, lambda client: download_layer(client, WfsCache(tmp_path), SOURCE, LAYER))


def test_empty_layer_is_complete_without_pages(tmp_path):
    cache = WfsCache(tmp_path)

    manifest = _download(FakeService(total=0), cache)

    assert manifest.page_count == 0
    assert cache.is_complete(SOURCE, LAYER)
    assert _ids(cache) == []


def test_read_features_requires_downloaded_layer(tmp_path):
    with pytest.raises(CacheIncompleteError, match="Brak warstwy test/dzialki"):
        WfsCache(tmp_path).read_features(SOURCE, LAYER)


def test_read_features_reports_missing_pages_immediately(tmp_path):
    cache = WfsCache(tmp_path)
    _download(FakeService(total=5), cache)
    cache.page_path(SOURCE, LAYER, 2).unlink()

    with pytest.raises(CacheIncompleteError, match="brakuje 1 z 3 stron"):
        cache.read_features(SOURCE, LAYER)


def test_unreadable_manifest_is_treated_as_missing(tmp_path):
    cache = WfsCache(tmp_path)
    _download(FakeService(total=5), cache)
    (cache.layer_dir(SOURCE, LAYER) / "manifest.json").write_text("{", encoding="utf-8")

    assert cache.read_manifest(SOURCE, LAYER) is None
    assert not cache.is_complete(SOURCE, LAYER)
