"""Zamiana obiektów planu ogólnego gminy (GML, schemat APP 2.0) na wiersze tabel akt_planowania,
strefa_planistyczna i regulacja oraz profili funkcjonalnych stref (spacerownik.strefa_profil, poza GeoBench).

Plik zawiera dokładnie jeden akt planowania; strefy i regulacje (OUZ, OZS) muszą do niego należeć, a ich oznaczenia
są unikalne w obrębie aktu. Dokumenty formalne są pomijane i liczone w raporcie. Kody list kodowych pochodzą
z końcówki xlink:href; rodzaj strefy jest zapisywany jak w GeoBench (nazwa wartości enuma, np. StrefaUslugowa).
Przeniesienie `PlanOgolnyMapper` i kontroli z `PlanOgolnyImporter` z GeoBench, bez zapisu do bazy.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from shapely import MultiPolygon

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import (
    FeatureMappingError,
    code,
    date_value,
    decimal_value,
    required,
    text,
    utc_datetime,
)
from spacerownik.importers.geometry import map_record_geometry
from spacerownik.importers.gml_features import FeatureRecord
from spacerownik.importers.report import ImportReport, MappedFeature

AKT_TYPE_NAME = "AktPlanowaniaPrzestrzennego"
STREFA_TYPE_NAME = "StrefaPlanistyczna"
# Typy regulacji importowanych do tabeli regulacja; nazwa typu jest zapisywana jako rodzaj (jak enum w GeoBench)
REGULACJA_TYPE_NAMES = frozenset({"ObszarUzupelnieniaZabudowy", "ObszarZabudowySrodmiejskiej"})

# Rodzaje stref (lista kodowa RodzajStrefyPlanistycznejKod) w zapisie GeoBench; kod z pliku zaczyna się małą literą
RODZAJE_STREF = (
    "StrefaWielofunkcyjnaZZabudowaMieszkaniowaWielorodzinna",  # SW
    "StrefaWielofunkcyjnaZZabudowaMieszkaniowaJednorodzinna",  # SJ
    "StrefaWielofunkcyjnaZZabudowaZagrodowa",  # SZ
    "StrefaUslugowa",  # SU
    "StrefaHandluWielkopowierzchniowego",  # SH
    "StrefaGospodarcza",  # SP
    "StrefaProdukcjiRolniczej",  # SR
    "StrefaInfrastrukturalna",  # SI
    "StrefaZieleniIRekreacji",  # SN
    "StrefaCmentarzy",  # SC
    "StrefaGornictwa",  # SG
    "StrefaOtwarta",  # SO
    "StrefaKomunikacyjna",  # SK
)
_RODZAJ_BY_CODE = {rodzaj.lower(): rodzaj for rodzaj in RODZAJE_STREF}


# Profile funkcjonalne strefy (pola powtarzalne APP) i ich rodzaj w tabeli spacerownik.strefa_profil
PROFILE_FIELDS = (("podstawowy", "profilPodstawowy"), ("dodatkowy", "profilDodatkowy"))


class PlanError(ValueError):
    """Plik nie daje się zaimportować jako całość (brak aktu planowania albo więcej niż jeden)."""


@dataclass
class AktPlanowania:
    """Wiersz tabeli akt_planowania (nazwy pól jak kolumny)."""

    przestrzen_nazw: str
    lokalny_id: str
    tytul: str
    tytul_alternatywny: str | None
    status: str | None
    obowiazuje_od: date | None
    # True dla planu nieobowiązującego, używanego wyłącznie jako dane badawcze
    dane_badawcze: bool
    zasieg: MultiPolygon | None


@dataclass
class ProfilStrefy:
    """Wiersz tabeli spacerownik.strefa_profil bez klucza aktu: profil funkcjonalny strefy z ontologii KPT."""

    strefa_lokalny_id: str
    # "podstawowy" albo "dodatkowy"
    rodzaj: str
    # Końcówka odnośnika, np. KPT-MPZP-U
    kod: str
    # xlink:title, np. "teren usług"
    nazwa: str | None


@dataclass
class StrefaPlanistyczna:
    """Wiersz tabeli strefa_planistyczna bez klucza aktu (nadaje go zapis do bazy).

    `profile` nie jest kolumną tej tabeli – profile zapisuje się do spacerownik.strefa_profil.
    """

    oznaczenie: str
    lokalny_id: str
    symbol: str
    nazwa: str
    nazwa_alternatywna: str | None
    maks_nadziemna_intensywnosc_zabudowy: Decimal | None
    maks_udzial_powierzchni_zabudowy: Decimal | None
    maks_wysokosc_zabudowy: Decimal | None
    min_udzial_powierzchni_biologicznie_czynnej: Decimal | None
    status: str | None
    charakter_ustalenia: str | None
    obowiazuje_od: date | None
    poczatek_wersji_obiektu: datetime | None
    geom: MultiPolygon | None
    profile: list[ProfilStrefy] = field(default_factory=list)


@dataclass
class Regulacja:
    """Wiersz tabeli regulacja bez klucza aktu (nadaje go zapis do bazy)."""

    rodzaj: str
    oznaczenie: str
    lokalny_id: str
    symbol: str
    # W regulacjach pole nazwa jest tekstem, nie kodem
    nazwa: str | None
    status: str | None
    charakter_ustalenia: str | None
    obowiazuje_od: date | None
    poczatek_wersji_obiektu: datetime | None
    geom: MultiPolygon | None


@dataclass
class PlanData:
    """Akt planowania z przyjętymi strefami i regulacjami."""

    akt: AktPlanowania
    strefy: list[StrefaPlanistyczna] = field(default_factory=list)
    regulacje: list[Regulacja] = field(default_factory=list)

    @property
    def profile(self) -> list[ProfilStrefy]:
        """Profile funkcjonalne przyjętych stref."""
        return [profil for strefa in self.strefy for profil in strefa.profile]


def read_plan(
    records: Iterable[FeatureRecord], axis_order: AxisOrder, dane_badawcze: bool, report: ImportReport
) -> PlanData:
    """Akt planowania ze strefami i regulacjami z obiektów pliku planu; liczniki i powody trafiają do `report`.

    Kolejność obiektów w pliku jest dowolna, więc strefy i regulacje czekają na akt (ok. 2,5 tys. obiektów
    mieści się w pamięci). Błąd pliku jako całości zgłasza `PlanError`.
    """
    mapped_akt: MappedFeature[AktPlanowania] | None = None
    strefy: list[tuple[MappedFeature[StrefaPlanistyczna], str | None]] = []
    regulacje: list[tuple[MappedFeature[Regulacja], str | None]] = []

    for record in records:
        report.read += 1
        try:
            if record.type_name == AKT_TYPE_NAME:
                if mapped_akt is not None:
                    raise PlanError("Plik zawiera więcej niż jeden akt planowania.")
                mapped_akt = map_akt(record, axis_order, dane_badawcze)
            elif record.type_name == STREFA_TYPE_NAME:
                strefy.append((map_strefa(record, axis_order), plan_reference(record)))
            elif record.type_name in REGULACJA_TYPE_NAMES:
                regulacje.append((map_regulacja(record, axis_order), plan_reference(record)))
            else:
                report.skip(record.type_name)
        except FeatureMappingError as error:
            report.reject(record.type_name, identifier(record), str(error))

    if mapped_akt is None:
        reason = next((r.reason for r in report.rejected if r.type_name == AKT_TYPE_NAME), None)
        raise PlanError("Plik nie zawiera poprawnego aktu planowania." + (f" {reason}" if reason else ""))

    akt = mapped_akt.entity
    report.accept(AKT_TYPE_NAME, akt.lokalny_id, mapped_akt)
    plan = PlanData(akt)
    plan.strefy = _attach(report, akt, strefy, lambda strefa: STREFA_TYPE_NAME)
    plan.regulacje = _attach(report, akt, regulacje, lambda regulacja: regulacja.rodzaj)
    return plan


def map_akt(record: FeatureRecord, axis_order: AxisOrder, dane_badawcze: bool) -> MappedFeature[AktPlanowania]:
    geometry = map_record_geometry(record, "zasiegPrzestrzenny", axis_order)
    akt = AktPlanowania(
        przestrzen_nazw=required(record, "przestrzenNazw"),
        lokalny_id=required(record, "lokalnyId"),
        tytul=required(record, "tytul"),
        tytul_alternatywny=text(record, "tytulAlternatywny"),
        status=code(record, "status"),
        obowiazuje_od=date_value(record, "obowiazujeOd"),
        dane_badawcze=dane_badawcze,
        zasieg=geometry.geometry,
    )
    return MappedFeature(akt, geometry.status, geometry.reason, geometry.arc_count)


def map_strefa(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[StrefaPlanistyczna]:
    geometry = map_record_geometry(record, "geometria", axis_order)
    strefa = StrefaPlanistyczna(
        oznaczenie=required(record, "oznaczenie"),
        lokalny_id=required(record, "lokalnyId"),
        symbol=required(record, "symbol"),
        nazwa=_rodzaj_strefy(record),
        nazwa_alternatywna=text(record, "nazwaAlternatywna"),
        maks_nadziemna_intensywnosc_zabudowy=decimal_value(record, "maksNadziemnaIntensywnoscZabudowy"),
        maks_udzial_powierzchni_zabudowy=decimal_value(record, "maksUdzialPowierzchniZabudowy"),
        maks_wysokosc_zabudowy=decimal_value(record, "maksWysokoscZabudowy"),
        min_udzial_powierzchni_biologicznie_czynnej=decimal_value(record, "minUdzialPowierzchniBiologicznieCzynnej"),
        status=code(record, "status"),
        charakter_ustalenia=code(record, "charakterUstalenia"),
        obowiazuje_od=date_value(record, "obowiazujeOd"),
        poczatek_wersji_obiektu=utc_datetime(record, "poczatekWersjiObiektu"),
        geom=geometry.geometry,
    )
    strefa.profile = _profile(record, strefa.lokalny_id)
    return MappedFeature(strefa, geometry.status, geometry.reason, geometry.arc_count)


def _profile(record: FeatureRecord, lokalny_id: str) -> list[ProfilStrefy]:
    """Profile podstawowe i dodatkowe strefy; kod z końcówki xlink:href po "#" lub "/", powtórzenia pomijane."""
    profile: list[ProfilStrefy] = []
    seen: set[tuple[str, str]] = set()
    for rodzaj, name in PROFILE_FIELDS:
        for prop in record.find_all(name):
            href = (prop.href or "").strip().rstrip("/")
            kod = href[max(href.rfind("/"), href.rfind("#")) + 1 :]
            if not kod or (rodzaj, kod) in seen:
                continue
            seen.add((rodzaj, kod))
            profile.append(ProfilStrefy(lokalny_id, rodzaj, kod, prop.title))
    return profile


def map_regulacja(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[Regulacja]:
    geometry = map_record_geometry(record, "geometria", axis_order)
    regulacja = Regulacja(
        rodzaj=record.type_name,
        oznaczenie=required(record, "oznaczenie"),
        lokalny_id=required(record, "lokalnyId"),
        symbol=required(record, "symbol"),
        nazwa=text(record, "nazwa"),
        status=code(record, "status"),
        charakter_ustalenia=code(record, "charakterUstalenia"),
        obowiazuje_od=date_value(record, "obowiazujeOd"),
        poczatek_wersji_obiektu=utc_datetime(record, "poczatekWersjiObiektu"),
        geom=geometry.geometry,
    )
    return MappedFeature(regulacja, geometry.status, geometry.reason, geometry.arc_count)


def plan_reference(record: FeatureRecord) -> str | None:
    """Odnośnik obiektu do aktu planowania (pole plan); None, gdy go brak.

    Np. …/AktPlanowaniaPrzestrzennego/PL.ZIPPZP.9398/246401-POG/1POG.
    """
    prop = record.find("plan")
    return prop.href if prop is not None else None


def identifier(record: FeatureRecord) -> str | None:
    """Identyfikator obiektu do raportu: lokalnyId z idIIP, a gdy go brak – gml:id."""
    return record.value("lokalnyId") or record.gml_id


def _rodzaj_strefy(record: FeatureRecord) -> str:
    value = code(record, "nazwa")
    if value is None:
        raise FeatureMappingError("Brak rodzaju strefy (pole nazwa).")
    rodzaj = _RODZAJ_BY_CODE.get(value.lower())
    if rodzaj is None:
        raise FeatureMappingError(f"Nieznany rodzaj strefy: {value}.")
    return rodzaj


def _attach[T: (StrefaPlanistyczna, Regulacja)](
    report: ImportReport,
    akt: AktPlanowania,
    items: list[tuple[MappedFeature[T], str | None]],
    type_name: Callable[[T], str],
) -> list[T]:
    """Przyjmuje obiekty należące do aktu, z oznaczeniem niepowtórzonym w obrębie aktu (drugiego pilnuje też baza)."""
    akt_reference = f"/{akt.przestrzen_nazw}/{akt.lokalny_id}"
    oznaczenia: set[str] = set()
    accepted: list[T] = []
    for mapped, plan in items:
        entity = mapped.entity
        name = type_name(entity)
        if not _belongs_to(plan, akt_reference):
            report.reject(name, entity.lokalny_id, f"Obiekt należy do innego aktu: {plan}.")
            continue
        if entity.oznaczenie in oznaczenia:
            report.reject(name, entity.lokalny_id, f"Powtórzone oznaczenie: {entity.oznaczenie}.")
            continue
        oznaczenia.add(entity.oznaczenie)
        report.accept(name, entity.lokalny_id, mapped)
        accepted.append(entity)
    return accepted


def _belongs_to(plan: str | None, akt_reference: str) -> bool:
    """Brak odnośnika nie wyklucza obiektu; odnośnik musi kończyć się aktem albo wskazywać jego wersję."""
    return plan is None or plan.endswith(akt_reference) or f"{akt_reference}/" in plan
