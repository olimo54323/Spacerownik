"""Testy mappera planu ogólnego gminy (akt, strefy, regulacje) na syntetycznej próbce APP 2.0."""

import io
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.plan import PlanData, PlanError, read_plan
from spacerownik.importers.report import ImportReport

SAMPLE = (Path(__file__).parent / "data" / "plan_ogolny.gml").read_text(encoding="utf-8-sig")

# Odnośnik strefy lub regulacji do aktu (pole plan); elementy plan w próbce kolejno: strefa 1SU, strefa 1SK,
# regulacja 1OUZ. Sam odnośnik bez cudzysłowu występuje wcześniej także w gml:identifier aktu (z wersją)
PLAN_REFERENCE = "AktPlanowaniaPrzestrzennego/PL.ZIPPZP.0000/246401-POG/1POG"
PLAN_ELEMENT = f'<app:plan xlink:href="https://www.gov.pl/zagospodarowanieprzestrzenne/app/{PLAN_REFERENCE}"/>'


def _read(document: str = SAMPLE, dane_badawcze: bool = True) -> tuple[PlanData, ImportReport]:
    report = ImportReport()
    records = read_features(io.BytesIO(document.encode("utf-8")))
    return read_plan(records, AxisOrder.NORTH_EAST, dane_badawcze, report), report


def _replace_second(text: str, old: str, new: str) -> str:
    """Zamienia drugie wystąpienie, czyli w próbce to, które dotyczy strefy 1SK."""
    first = text.index(old)
    second = text.index(old, first + len(old))
    return text[:second] + new + text[second + len(old) :]


def _akt_member() -> str:
    start = SAMPLE.index("<wfs:member>")
    return SAMPLE[start : SAMPLE.index("</wfs:member>", start) + len("</wfs:member>")]


def test_act_fields():
    plan, _ = _read()
    akt = plan.akt

    assert (akt.przestrzen_nazw, akt.lokalny_id) == ("PL.ZIPPZP.0000/246401-POG", "1POG")
    assert akt.tytul == "Plan ogólny gminy – próbka syntetyczna"
    assert akt.tytul_alternatywny == "POG – próbka"
    assert akt.status == "elaboration"
    assert akt.obowiazuje_od == date(2026, 7, 14)
    assert akt.dane_badawcze is True
    assert all(akt.zasieg.contains(strefa.geom) for strefa in plan.strefy)


def test_dane_badawcze_flag_is_taken_from_caller():
    plan, _ = _read(dane_badawcze=False)

    assert plan.akt.dane_badawcze is False


def test_zones_with_kind_in_geobench_notation_and_parameters():
    plan, _ = _read()
    strefa = plan.strefy[0]

    assert [s.oznaczenie for s in plan.strefy] == ["1SU", "1SK"]
    assert [s.nazwa for s in plan.strefy] == ["StrefaUslugowa", "StrefaKomunikacyjna"]
    assert (strefa.lokalny_id, strefa.symbol) == ("1POG-1SU", "SU")
    assert strefa.maks_nadziemna_intensywnosc_zabudowy == Decimal("1.5")
    assert strefa.maks_udzial_powierzchni_zabudowy == Decimal("70.0")
    assert strefa.maks_wysokosc_zabudowy == Decimal("24.0")  # element z atrybutem uom="m"
    assert strefa.min_udzial_powierzchni_biologicznie_czynnej == Decimal("30.0")
    assert (strefa.status, strefa.charakter_ustalenia) == ("elaboration", "generallyBinding")
    assert strefa.obowiazuje_od == date(2025, 6, 26)
    assert strefa.poczatek_wersji_obiektu == datetime(2026, 7, 13, 7, 26, 30, tzinfo=UTC)
    assert strefa.nazwa_alternatywna is None
    assert plan.strefy[1].maks_wysokosc_zabudowy is None


def test_regulation_kind_is_type_name_and_name_is_text():
    plan, _ = _read()

    assert len(plan.regulacje) == 1
    regulacja = plan.regulacje[0]
    assert regulacja.rodzaj == "ObszarUzupelnieniaZabudowy"
    assert regulacja.nazwa == "Obszar uzupełnienia zabudowy"
    assert (regulacja.oznaczenie, regulacja.symbol) == ("1OUZ", "OUZ")
    assert regulacja.obowiazuje_od == date(2025, 9, 3)


def test_zone_profiles_are_read_with_codes_and_names():
    plan, _ = _read()
    su, sk = plan.strefy

    assert [(p.rodzaj, p.kod, p.nazwa) for p in su.profile] == [
        ("podstawowy", "KPT-MPZP-U", "teren zabudowy usługowej"),
        ("podstawowy", "KPT-MPZP-UHD", "teren usług handlu detalicznego"),
        ("dodatkowy", "KPT-MPZP-ZP", "teren zieleni urządzonej"),
    ]
    assert {p.strefa_lokalny_id for p in su.profile} == {"1POG-1SU"}
    assert [(p.rodzaj, p.kod) for p in sk.profile] == [("podstawowy", "KPT-MPZP-KDG")]
    assert len(plan.profile) == 4


def test_repeated_profile_is_kept_once():
    profile = (
        '<app:profilPodstawowy xlink:href="https://www.gov.pl/static/zagospodarowanieprzestrzenne/ontology/'
        'KPT#KPT-MPZP-KDG" xlink:title="teren drogi głównej"/>'
    )
    plan, _ = _read(SAMPLE.replace(profile, profile + profile))

    assert [p.kod for p in plan.strefy[1].profile] == ["KPT-MPZP-KDG"]


def test_report_counts_and_skips_formal_document():
    _, report = _read()

    assert report.read == 5
    assert report.skipped_by_type == {"DokumentFormalny": 1}
    assert not report.rejected
    assert report.geometry_valid + report.geometry_repaired == 4
    assert report.geometry_rejected == 0


def test_zone_of_another_act_is_rejected():
    # Podmiana całego elementu plan: sam odnośnik występuje też w gml:identifier aktu
    document = _replace_second(SAMPLE, PLAN_ELEMENT, PLAN_ELEMENT.replace("/1POG", "/2POG"))

    plan, report = _read(document)

    assert [s.oznaczenie for s in plan.strefy] == ["1SU"]
    assert report.rejected[0].id == "1POG-1SK"
    assert report.rejected[0].reason.startswith("Obiekt należy do innego aktu")


def test_reference_to_act_version_and_missing_reference_are_accepted():
    to_version = _replace_second(SAMPLE, f'{PLAN_REFERENCE}"', f'{PLAN_REFERENCE}/20260714T101200"')
    without_reference = _replace_second(SAMPLE, PLAN_ELEMENT, "")

    for document in (to_version, without_reference):
        plan, report = _read(document)
        assert [s.oznaczenie for s in plan.strefy] == ["1SU", "1SK"]
        assert not report.rejected


def test_repeated_zone_designation_is_rejected():
    document = SAMPLE.replace("<app:oznaczenie>1SK</app:oznaczenie>", "<app:oznaczenie>1SU</app:oznaczenie>")

    plan, report = _read(document)

    assert [s.lokalny_id for s in plan.strefy] == ["1POG-1SU"]
    assert report.rejected[0].reason == "Powtórzone oznaczenie: 1SU."


def test_unknown_zone_kind_is_rejected():
    document = SAMPLE.replace("/strefaKomunikacyjna", "/strefaNieznana")

    plan, report = _read(document)

    assert len(plan.strefy) == 1
    assert report.rejected[0].type_name == "StrefaPlanistyczna"
    assert report.rejected[0].reason == "Nieznany rodzaj strefy: strefaNieznana."


def test_file_without_act_is_an_error():
    with pytest.raises(PlanError, match="nie zawiera poprawnego aktu"):
        _read(SAMPLE.replace(_akt_member(), ""))


def test_invalid_act_is_an_error_with_reason():
    document = SAMPLE.replace("<app:tytul>Plan ogólny gminy – próbka syntetyczna</app:tytul>", "")

    with pytest.raises(PlanError, match="Brak pola tytul"):
        _read(document)


def test_file_with_two_acts_is_an_error():
    akt = _akt_member()

    with pytest.raises(PlanError, match="więcej niż jeden akt"):
        _read(SAMPLE.replace(akt, akt + akt))
