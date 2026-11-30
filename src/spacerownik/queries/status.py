"""Stan danych w bazie: liczby obiektów, data pobrania adresów i status planu ogólnego."""

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import class_row


@dataclass(frozen=True)
class DataStatus:
    dzialki: int
    budynki: int
    adresy: int
    miejscowosci: int
    akty: int
    strefy: int
    regulacje: int
    # Najnowszy czas pobrania punktów adresowych z usługi (z cache), None przy braku adresów
    adresy_pobrano: datetime | None
    # Czy któryś akt planowania to dane badawcze (plan nieobowiązujący); None przy braku planu
    plan_dane_badawcze: bool | None
    # Bryły LoD1 i wysokości budynków według źródła (spacerownik.budynek_wysokosc); nie wpływają na `empty`
    budynki_lod1: int = 0
    wysokosci_lod1: int = 0
    wysokosci_domyslne: int = 0
    # Sieć drogowa OSM (krawędzie i zakazy skrętu); nie wpływa na `empty`
    drogi_krawedzie: int = 0
    drogi_zakazy: int = 0

    @property
    def empty(self) -> bool:
        """Pusta baza w rozumieniu inicjalnego zasilenia (bez działek, budynków, adresów i aktów)."""
        return not (self.dzialki or self.budynki or self.adresy or self.akty)


def data_status(conn: psycopg.Connection) -> DataStatus:
    query = """
        SELECT
            (SELECT count(*) FROM public.dzialka) AS dzialki,
            (SELECT count(*) FROM public.budynek) AS budynki,
            (SELECT count(*) FROM spacerownik.adres_punkt) AS adresy,
            (SELECT count(*) FROM spacerownik.miejscowosc) AS miejscowosci,
            (SELECT count(*) FROM public.akt_planowania) AS akty,
            (SELECT count(*) FROM public.strefa_planistyczna) AS strefy,
            (SELECT count(*) FROM public.regulacja) AS regulacje,
            (SELECT count(*) FROM spacerownik.budynek_lod1) AS budynki_lod1,
            (SELECT count(*) FROM spacerownik.budynek_wysokosc WHERE zrodlo = 'lod1') AS wysokosci_lod1,
            (SELECT count(*) FROM spacerownik.budynek_wysokosc WHERE zrodlo = 'domyslna') AS wysokosci_domyslne,
            (SELECT count(*) FROM spacerownik.droga_krawedz) AS drogi_krawedzie,
            (SELECT count(*) FROM spacerownik.droga_zakaz) AS drogi_zakazy,
            (SELECT max(pobrano) FROM spacerownik.adres_punkt) AS adresy_pobrano,
            (SELECT bool_or(dane_badawcze) FROM public.akt_planowania) AS plan_dane_badawcze
    """
    with conn.cursor(row_factory=class_row(DataStatus)) as cursor:
        return cursor.execute(query).fetchone()
