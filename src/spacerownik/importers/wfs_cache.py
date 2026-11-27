"""Strony WFS na dysku i pobieranie warstwy do cache.

Układ: <katalog cache>/<źródło>/<warstwa>/page_00000.gml i manifest.json. Import czyta obiekty z cache,
więc ponowny import nie wymaga sieci, a przerwane pobieranie dociąga tylko brakujące strony.
Przeniesienie `WfsCache` i `WfsDownloader` z GeoBench.
"""

import asyncio
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from spacerownik.importers.gml_features import FeatureRecord, read_features
from spacerownik.importers.sources import WfsLayer, WfsSource
from spacerownik.importers.wfs import WfsClient, build_get_feature_url

# Katalog względem katalogu roboczego; data/cache/ jest w .gitignore
DEFAULT_CACHE_DIR = Path("data/cache")
MANIFEST_FILE = "manifest.json"

# Postęp pobierania: (pobrane strony, wszystkie strony)
ProgressCallback = Callable[[int, int], None]


class CacheIncompleteError(RuntimeError):
    """Warstwy nie ma w cache albo brakuje w nim stron; trzeba ją najpierw pobrać."""


class WfsManifest(BaseModel):
    """Opis pobranej warstwy: z jakimi parametrami i ile stron powinno leżeć w cache."""

    source: str
    layer: str
    type_name: str
    srs_name: str
    sort_by: str
    number_matched: int = Field(ge=0)
    page_size: int = Field(gt=0)
    created_utc: datetime

    @property
    def page_count(self) -> int:
        return -(-self.number_matched // self.page_size)

    def expected_count(self, page: int) -> int:
        """Liczba obiektów oczekiwana na stronie (ostatnia bywa niepełna)."""
        return min(self.page_size, self.number_matched - page * self.page_size)

    def matches(self, source: WfsSource, layer: WfsLayer) -> bool:
        """Czy manifest pasuje do bieżącej konfiguracji; inaczej strony trzeba pobrać od nowa."""
        return (
            self.page_size == source.page_size
            and self.srs_name == source.srs_name
            and self.type_name == layer.type_name
            and self.sort_by == layer.sort_by
        )


class WfsCache:
    """Strony warstw WFS w katalogu na dysku."""

    def __init__(self, root: Path | str = DEFAULT_CACHE_DIR) -> None:
        self.root = Path(root)

    def layer_dir(self, source: WfsSource, layer: WfsLayer) -> Path:
        return self.root / source.name / layer.name

    def page_path(self, source: WfsSource, layer: WfsLayer, page: int) -> Path:
        return self.layer_dir(source, layer) / f"page_{page:05d}.gml"

    def read_manifest(self, source: WfsSource, layer: WfsLayer) -> WfsManifest | None:
        """Manifest warstwy; None, gdy go brak albo jest nieczytelny (wtedy warstwa zostanie pobrana od nowa)."""
        path = self.layer_dir(source, layer) / MANIFEST_FILE
        try:
            return WfsManifest.model_validate_json(path.read_bytes())
        except FileNotFoundError, ValidationError:
            return None

    def write_manifest(self, source: WfsSource, layer: WfsLayer, manifest: WfsManifest) -> None:
        directory = self.layer_dir(source, layer)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / MANIFEST_FILE
        # Przez plik tymczasowy: przerwany zapis nie zostawia uszkodzonego manifestu
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        temp.replace(path)

    def missing_pages(self, source: WfsSource, layer: WfsLayer, manifest: WfsManifest) -> list[int]:
        return [page for page in range(manifest.page_count) if not self.page_path(source, layer, page).exists()]

    def is_complete(self, source: WfsSource, layer: WfsLayer) -> bool:
        """Manifest zgodny z konfiguracją i wszystkie strony na dysku."""
        manifest = self.read_manifest(source, layer)
        return (
            manifest is not None and manifest.matches(source, layer) and not self.missing_pages(source, layer, manifest)
        )

    def read_features(self, source: WfsSource, layer: WfsLayer) -> Iterator[FeatureRecord]:
        """Obiekty warstwy strona po stronie (w pamięci jest jeden obiekt naraz).

        Kompletność cache jest sprawdzana od razu przy wywołaniu, a nie dopiero przy pierwszym obiekcie.
        """
        manifest = self.read_manifest(source, layer)
        if manifest is None:
            raise CacheIncompleteError(f"Brak warstwy {source.name}/{layer.name} w cache; najpierw ją pobierz.")
        if not manifest.matches(source, layer):
            raise CacheIncompleteError(
                f"Warstwa {source.name}/{layer.name} w cache pochodzi z innej konfiguracji; pobierz ją ponownie."
            )
        missing = self.missing_pages(source, layer, manifest)
        if missing:
            raise CacheIncompleteError(
                f"W cache brakuje {len(missing)} z {manifest.page_count} stron warstwy {source.name}/{layer.name}."
            )
        return self._read_pages(source, layer, manifest.page_count)

    def _read_pages(self, source: WfsSource, layer: WfsLayer, page_count: int) -> Iterator[FeatureRecord]:
        for page in range(page_count):
            yield from read_features(self.page_path(source, layer, page))


async def download_layer(
    client: WfsClient,
    cache: WfsCache,
    source: WfsSource,
    layer: WfsLayer,
    *,
    refresh: bool = False,
    progress: ProgressCallback | None = None,
) -> WfsManifest:
    """Pobiera warstwę do cache i zwraca jej manifest.

    Liczba stron wynika z numberMatched. Strony są pobierane równolegle, najwyżej `max_parallel_requests` naraz;
    przy kolejnym wywołaniu dociągane są tylko brakujące. `refresh` pobiera wszystkie strony od nowa.
    """
    manifest = None if refresh else cache.read_manifest(source, layer)
    if manifest is None or not manifest.matches(source, layer):
        manifest = WfsManifest(
            source=source.name,
            layer=layer.name,
            type_name=layer.type_name,
            srs_name=source.srs_name,
            sort_by=layer.sort_by,
            number_matched=await client.number_matched(source, layer),
            page_size=source.page_size,
            created_utc=datetime.now(UTC),
        )
        cache.write_manifest(source, layer, manifest)
        pages = list(range(manifest.page_count))
    else:
        pages = cache.missing_pages(source, layer, manifest)

    total = manifest.page_count
    done = total - len(pages)
    if progress is not None:
        progress(done, total)

    semaphore = asyncio.Semaphore(source.max_parallel_requests)

    async def fetch(page: int) -> None:
        nonlocal done
        async with semaphore:
            url = build_get_feature_url(source, layer, page * manifest.page_size, manifest.page_size)
            await client.download_page(url, cache.page_path(source, layer, page), manifest.expected_count(page))
        done += 1
        if progress is not None:
            progress(done, total)

    try:
        # TaskGroup przerywa pozostałe pobierania po pierwszym błędzie
        async with asyncio.TaskGroup() as group:
            for page in pages:
                group.create_task(fetch(page))
    except ExceptionGroup as errors:
        # Wywołujący dostaje pierwotny błąd (np. WfsError z komunikatem usługi), a nie grupę wyjątków
        raise errors.exceptions[0] from None
    return manifest
