"""Listy wartości do pól wyszukiwania szczegółowego (miejscowości, ulice, jednostki, obręby, symbole stref,
profile, rodzaje regulacji, rodzaje budynków) z liczbą obiektów, wyliczane z danych w bazie.
"""

from dataclasses import dataclass
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

# Ulic w mieście jest ok. tysiąca; lista podpowiedzi nie musi mieć więcej
MAX_ENTRIES = 2000


class Dictionary(StrEnum):
    MIEJSCOWOSCI = "miejscowosci"
    # Zawężenie: identyfikator miejscowości
    ULICE = "ulice"
    JEDNOSTKI = "jednostki"
    # Zawężenie: numer jednostki ewidencyjnej
    OBREBY = "obreby"
    SYMBOLE_STREF = "symbole_stref"
    PROFILE_PODSTAWOWE = "profile_podstawowe"
    PROFILE_DODATKOWE = "profile_dodatkowe"
    RODZAJE_REGULACJI = "rodzaje_regulacji"
    RODZAJE_BUDYNKOW = "rodzaje_budynkow"


@dataclass(frozen=True)
class DictionaryEntry:
    # Wartość pola filtra (np. kod profilu KPT-MPZP-U, numer obrębu 0095)
    value: str
    # Tekst do wyświetlenia (np. "teren usług", "0095 Śródmieście")
    label: str
    # Liczba obiektów z tą wartością
    count: int


_QUERIES = {
    Dictionary.MIEJSCOWOSCI: """
        SELECT a.id_miejscowosci AS value, coalesce(m.nazwa_miejscowosci, a.id_miejscowosci) AS label,
               count(*) AS count
        FROM spacerownik.adres_punkt a
        LEFT JOIN spacerownik.miejscowosc m USING (id_miejscowosci)
        WHERE a.id_miejscowosci IS NOT NULL
        GROUP BY a.id_miejscowosci, m.nazwa_miejscowosci
        ORDER BY label
    """,
    Dictionary.ULICE: """
        SELECT a.nazwa_ulicy AS value, a.nazwa_ulicy AS label, count(*) AS count
        FROM spacerownik.adres_punkt a
        WHERE a.nazwa_ulicy IS NOT NULL AND (%(parent)s::text IS NULL OR a.id_miejscowosci = %(parent)s::text)
        GROUP BY a.nazwa_ulicy
        ORDER BY a.nazwa_ulicy
    """,
    Dictionary.JEDNOSTKI: """
        SELECT d.numer_jednostki AS value, concat_ws(' ', d.numer_jednostki, max(d.nazwa_gminy)) AS label,
               count(*) AS count
        FROM public.dzialka d
        WHERE d.numer_jednostki IS NOT NULL
        GROUP BY d.numer_jednostki
        ORDER BY d.numer_jednostki
    """,
    # Nazwa obrębu bywa równa numerowi (usługa podaje wtedy sam numer), więc nie powtarzamy jej w etykiecie
    Dictionary.OBREBY: """
        SELECT d.numer_obrebu AS value,
               concat_ws(' ', d.numer_obrebu, NULLIF(max(d.nazwa_obrebu), d.numer_obrebu)) AS label,
               count(*) AS count
        FROM public.dzialka d
        WHERE d.numer_obrebu IS NOT NULL AND (%(parent)s::text IS NULL OR d.numer_jednostki = %(parent)s::text)
        GROUP BY d.numer_obrebu
        ORDER BY d.numer_obrebu
    """,
    Dictionary.SYMBOLE_STREF: """
        SELECT s.symbol AS value, s.symbol AS label, count(*) AS count
        FROM public.strefa_planistyczna s
        GROUP BY s.symbol
        ORDER BY s.symbol
    """,
    Dictionary.PROFILE_PODSTAWOWE: """
        SELECT p.kod AS value, coalesce(max(p.nazwa), p.kod) AS label, count(*) AS count
        FROM spacerownik.strefa_profil p
        WHERE p.rodzaj = 'podstawowy'
        GROUP BY p.kod
        ORDER BY label
    """,
    Dictionary.PROFILE_DODATKOWE: """
        SELECT p.kod AS value, coalesce(max(p.nazwa), p.kod) AS label, count(*) AS count
        FROM spacerownik.strefa_profil p
        WHERE p.rodzaj = 'dodatkowy'
        GROUP BY p.kod
        ORDER BY label
    """,
    Dictionary.RODZAJE_REGULACJI: """
        SELECT r.rodzaj AS value, r.rodzaj AS label, count(*) AS count
        FROM public.regulacja r
        GROUP BY r.rodzaj
        ORDER BY r.rodzaj
    """,
    # Kody z danych (także spoza słownika KŚT – wtedy etykietą jest sam kod), np. "mieszkalny (m)"
    Dictionary.RODZAJE_BUDYNKOW: """
        SELECT b.rodzaj AS value, coalesce(rk.nazwa || ' (' || b.rodzaj || ')', b.rodzaj) AS label,
               count(*) AS count
        FROM public.budynek b
        LEFT JOIN spacerownik.rodzaj_budynku rk ON rk.kod = b.rodzaj
        WHERE b.rodzaj IS NOT NULL
        GROUP BY b.rodzaj, rk.nazwa
        ORDER BY label
    """,
}


def entries(conn: psycopg.Connection, dictionary: Dictionary, parent: str | None = None) -> list[DictionaryEntry]:
    """Wartości listy z liczbą obiektów; `parent` zawęża ulice do miejscowości, a obręby do jednostki."""
    query = f"{_QUERIES[dictionary]} LIMIT {MAX_ENTRIES}"
    with conn.cursor(row_factory=class_row(DictionaryEntry)) as cursor:
        return cursor.execute(query, {"parent": parent or None}).fetchall()
