"""Opis tabel zapisywanych przez importery: nazwa ze schematem, kolumny w kolejności zapisu i kolumna geometrii.

Kolumny odpowiadają polom wierszy z mapperów (egib, emuia, plan, citygml) oraz wartościom stałym importu
(akt_planowania_oid, pobrano). Klucz techniczny oid nadaje baza, więc go tu nie ma.
"""

from dataclasses import dataclass

from psycopg import sql


@dataclass(frozen=True)
class TableSpec:
    schema: str
    name: str
    columns: tuple[str, ...]
    # None dla tabeli bez geometrii (np. profile stref)
    geometry_column: str | None

    @property
    def identifier(self) -> sql.Identifier:
        """Nazwa tabeli ze schematem, bezpiecznie cytowana w SQL."""
        return sql.Identifier(self.schema, self.name)

    @property
    def spatial_index(self) -> sql.Identifier:
        """Indeks GiST geometrii: ix_<tabela>_<kolumna>, jak w GeoBench; leży w schemacie tabeli."""
        return sql.Identifier(self.schema, f"ix_{self.name}_{self.geometry_column}")


DZIALKA = TableSpec(
    "public",
    "dzialka",
    (
        "id_dzialki",
        "numer_dzialki",
        "numer_obrebu",
        "nazwa_obrebu",
        "numer_jednostki",
        "nazwa_gminy",
        "pole_ewidencyjne",
        "klasouzytki_egib",
        "grupa_rejestrowa",
        "data",
        "geom",
    ),
    "geom",
)

BUDYNEK = TableSpec(
    "public",
    "budynek",
    ("id_budynku", "rodzaj", "kondygnacje_nadziemne", "kondygnacje_podziemne", "data", "geom"),
    "geom",
)

AKT_PLANOWANIA = TableSpec(
    "public",
    "akt_planowania",
    (
        "przestrzen_nazw",
        "lokalny_id",
        "tytul",
        "tytul_alternatywny",
        "status",
        "obowiazuje_od",
        "dane_badawcze",
        "zasieg",
    ),
    "zasieg",
)

STREFA_PLANISTYCZNA = TableSpec(
    "public",
    "strefa_planistyczna",
    (
        "akt_planowania_oid",
        "oznaczenie",
        "lokalny_id",
        "symbol",
        "nazwa",
        "nazwa_alternatywna",
        "maks_nadziemna_intensywnosc_zabudowy",
        "maks_udzial_powierzchni_zabudowy",
        "maks_wysokosc_zabudowy",
        "min_udzial_powierzchni_biologicznie_czynnej",
        "status",
        "charakter_ustalenia",
        "obowiazuje_od",
        "poczatek_wersji_obiektu",
        "geom",
    ),
    "geom",
)

REGULACJA = TableSpec(
    "public",
    "regulacja",
    (
        "akt_planowania_oid",
        "rodzaj",
        "oznaczenie",
        "lokalny_id",
        "symbol",
        "nazwa",
        "status",
        "charakter_ustalenia",
        "obowiazuje_od",
        "poczatek_wersji_obiektu",
        "geom",
    ),
    "geom",
)

ADRES_PUNKT = TableSpec(
    "spacerownik",
    "adres_punkt",
    (
        "id_iip",
        "id_gminy",
        "id_miejscowosci",
        "id_ulicy",
        "nazwa_ulicy",
        "numer_porzadkowy",
        "kod_pocztowy",
        "data",
        "aktualnosc",
        "pobrano",
        "geom",
    ),
    "geom",
)

MIEJSCOWOSC = TableSpec(
    "spacerownik",
    "miejscowosc",
    ("id_miejscowosci", "nazwa_miejscowosci", "id_gminy", "aktualnosc", "pobrano", "geom"),
    "geom",
)

# Budynki z modeli 3D LoD1 GUGiK (obiekty BDOT10k, bez identyfikatora EGiB)
BUDYNEK_LOD1 = TableSpec(
    "spacerownik",
    "budynek_lod1",
    ("id_lod1", "building_id", "przestrzen_nazw", "wersja_id", "zrodlo_dach", "rok", "wysokosc_m", "geom"),
    "geom",
)

# Sieć drogowa z OpenStreetMap (spacerownik.importers.osm): węzły grafu, odcinki dróg i zakazy skrętu
DROGA_WEZEL = TableSpec("spacerownik", "droga_wezel", ("id_wezla", "geom"), "geom")

DROGA_KRAWEDZ = TableSpec(
    "spacerownik",
    "droga_krawedz",
    (
        "id_drogi",
        "czesc",
        "wezel_od",
        "wezel_do",
        "klasa",
        "nazwa",
        "numer",
        "przod",
        "tyl",
        "predkosc_kmh",
        "zrodlo_predkosci",
        "przejazd",
        "dlugosc_m",
        "geom",
    ),
    "geom",
)

DROGA_ZAKAZ = TableSpec(
    "spacerownik",
    "droga_zakaz",
    ("id_relacji", "rodzaj", "droga_od", "via_wezel", "via_drogi", "droga_do"),
    None,
)

# Profile funkcjonalne stref planu ogólnego (nie ma ich w GeoBench); powiązane ze strefą przez akt i lokalny_id
STREFA_PROFIL = TableSpec(
    "spacerownik",
    "strefa_profil",
    ("akt_planowania_oid", "strefa_lokalny_id", "rodzaj", "kod", "nazwa"),
    None,
)
