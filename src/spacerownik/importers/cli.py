"""Wiersz poleceń importu: pobieranie warstw WFS do cache oraz import warstw i planu ogólnego do bazy.

Uruchomienie: `python -m spacerownik.importers <komenda>` albo `spacerownik-import <komenda>`; opis: `--help`.
Pobieranie i import są osobnymi krokami: import czyta wyłącznie cache, więc da się go powtórzyć bez sieci.
Błędy danych, usługi i bazy kończą program kodem 1 z samym komunikatem, bez śladu stosu.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from pathlib import Path

import httpx2
import psycopg
from lxml import etree

from spacerownik.config import get_settings
from spacerownik.importers.load import load_plan, load_wfs_layer
from spacerownik.importers.plan import PlanError
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import DEFAULT_SOURCES_PATH, SourcesError, WfsLayer, WfsSource, load_sources
from spacerownik.importers.wfs import WfsClient, WfsError, create_http_client
from spacerownik.importers.wfs_cache import DEFAULT_CACHE_DIR, CacheIncompleteError, WfsCache, download_layer

HttpClientFactory = Callable[[], httpx2.AsyncClient]
ConnectionFactory = Callable[[], AbstractContextManager[psycopg.Connection]]

# Domyślna liczba odrzuconych obiektów i ostrzeżeń wypisywanych po imporcie warstwy
DEFAULT_DETAILS = 10

# Błędy zgłaszane użytkownikowi samym komunikatem
_USER_ERRORS = (
    SourcesError,
    WfsError,
    CacheIncompleteError,
    PlanError,
    psycopg.Error,
    httpx2.HTTPStatusError,
    httpx2.TransportError,
    etree.XMLSyntaxError,
    OSError,
)


def connect_database() -> psycopg.Connection:
    """Połączenie z bazą z ustawień; autocommit: każdy blok `conn.transaction()` importu jest zatwierdzany."""
    return psycopg.connect(get_settings().conninfo, autocommit=True)


def main(
    argv: Sequence[str] | None = None,
    *,
    http_client_factory: HttpClientFactory = create_http_client,
    connect: ConnectionFactory = connect_database,
) -> int:
    """Wykonuje komendę i zwraca kod wyjścia; fabryki klienta HTTP i połączenia można podmienić w testach."""
    args = build_parser().parse_args(argv)
    try:
        match args.command:
            case "sources":
                run_sources(args)
            case "download":
                asyncio.run(run_download(args, http_client_factory))
            case "load":
                run_load(args, connect)
            case "plan":
                run_plan(args, connect)
    except _USER_ERRORS as error:
        print(f"Błąd: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Przerwane pobieranie dociągnie przy następnym wywołaniu tylko brakujące strony
        print("\nPrzerwano.", file=sys.stderr)
        return 130
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spacerownik-import",
        description="Pobieranie danych źródłowych do cache i import do bazy PostGIS.",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--sources",
        type=Path,
        default=DEFAULT_SOURCES_PATH,
        help=f"plik konfiguracji źródeł (domyślnie {DEFAULT_SOURCES_PATH})",
    )
    wfs = argparse.ArgumentParser(add_help=False, parents=[common])
    wfs.add_argument("source", help="nazwa źródła WFS z pliku konfiguracji")
    wfs.add_argument(
        "--layer",
        action="append",
        dest="layers",
        metavar="WARSTWA",
        help="warstwa źródła; można podać kilka razy (domyślnie wszystkie warstwy)",
    )
    wfs.add_argument(
        "--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help=f"katalog cache (domyślnie {DEFAULT_CACHE_DIR})"
    )
    details = argparse.ArgumentParser(add_help=False)
    details.add_argument(
        "--details",
        type=_non_negative,
        default=DEFAULT_DETAILS,
        metavar="N",
        help=f"liczba wypisywanych odrzuconych obiektów i ostrzeżeń (domyślnie {DEFAULT_DETAILS})",
    )

    commands = parser.add_subparsers(dest="command", required=True, metavar="komenda")
    commands.add_parser("sources", parents=[common], help="wypisuje źródła i warstwy z pliku konfiguracji")
    download = commands.add_parser("download", parents=[wfs], help="pobiera warstwy WFS do cache")
    download.add_argument("--refresh", action="store_true", help="pobiera wszystkie strony od nowa")
    commands.add_parser(
        "load", parents=[wfs, details], help="importuje warstwy z cache do bazy (zastępuje zawartość tabel)"
    )
    plan = commands.add_parser(
        "plan", parents=[common, details], help="importuje plik planu ogólnego (zastępuje ten sam akt)"
    )
    plan.add_argument("file", type=Path, help="plik GML planu ogólnego gminy (APP 2.0)")
    plan.add_argument(
        "--dane-badawcze",
        action="store_true",
        help="plan nieobowiązujący, używany wyłącznie jako dane badawcze",
    )
    return parser


def run_sources(args: argparse.Namespace) -> None:
    sources = load_sources(args.sources)
    for source in sources.wfs:
        print(f"{source.name}: {source.title or source.url}")
        for layer in source.layers:
            print(f"  {layer.name} -> {layer.target.value}" + (f" ({layer.title})" if layer.title else ""))
    if sources.plan is not None:
        print(f"plan: kolejność osi {sources.plan.axis_order.value}")


async def run_download(args: argparse.Namespace, http_client_factory: HttpClientFactory) -> None:
    source, layers = _selected_layers(args)
    cache = WfsCache(args.cache_dir)
    async with http_client_factory() as http:
        client = WfsClient(http)
        for layer in layers:
            name = f"{source.name}/{layer.name}"
            progress = _progress(name)
            manifest = await download_layer(client, cache, source, layer, refresh=args.refresh, progress=progress)
            directory = cache.layer_dir(source, layer)
            print(f"{name}: {manifest.number_matched} obiektów, {manifest.page_count} stron w {directory}")


def run_load(args: argparse.Namespace, connect: ConnectionFactory) -> None:
    source, layers = _selected_layers(args)
    cache = WfsCache(args.cache_dir)
    # Kompletność cache wszystkich warstw przed połączeniem: brak jednej nie zostawia importu w połowie
    for layer in layers:
        cache.read_features(source, layer)
    with connect() as conn:
        for layer in layers:
            report = load_wfs_layer(conn, cache, source, layer)
            print_report(f"{source.name}/{layer.name}", report, args.details)


def run_plan(args: argparse.Namespace, connect: ConnectionFactory) -> None:
    sources = load_sources(args.sources)
    if sources.plan is None:
        raise SourcesError(f"Brak sekcji [plan] w pliku {args.sources}.")
    if not args.file.is_file():
        raise SourcesError(f"Brak pliku planu: {args.file}")
    with connect() as conn:
        report = load_plan(conn, args.file, sources.plan.axis_order, args.dane_badawcze)
    print_report(f"plan {args.file.name}", report, args.details)


def print_report(title: str, report: ImportReport, details: int) -> None:
    """Podsumowanie importu i pierwsze `details` odrzuconych obiektów oraz ostrzeżeń."""
    print(f"{title}: {report}")
    for rejected in report.rejected[:details]:
        print(f"  odrzucony {rejected.type_name} {rejected.id or '?'}: {rejected.reason}")
    for warning in report.warnings[:details]:
        print(f"  uwaga {warning.type_name} {warning.id or '?'}: {warning.message}")
    hidden = max(0, len(report.rejected) - details) + max(0, len(report.warnings) - details)
    if hidden:
        print(f"  ... i {hidden} kolejnych (więcej: --details)")


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("liczba nie może być ujemna")
    return number


def _selected_layers(args: argparse.Namespace) -> tuple[WfsSource, list[WfsLayer]]:
    source = load_sources(args.sources).wfs_source(args.source)
    if not args.layers:
        return source, list(source.layers)
    return source, [source.layer(name) for name in dict.fromkeys(args.layers)]


def _progress(name: str) -> Callable[[int, int], None]:
    """Postęp pobierania w jednym wierszu na stderr; wyjście zostaje na podsumowania."""

    def report(done: int, total: int) -> None:
        print(f"\r{name}: strony {done}/{total}", end="\n" if done >= total else "", file=sys.stderr, flush=True)

    return report
