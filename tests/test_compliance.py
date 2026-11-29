"""Testy oceny wskaźników zgodności zabudowy ze strefą planu (bez bazy)."""

from decimal import Decimal

import pytest

from spacerownik.queries.compliance import ComplianceStatus, Indicator, Parameter, evaluate


@pytest.mark.parametrize(
    ("limit", "value", "status"),
    [
        (Decimal("24.00"), 6.5, ComplianceStatus.ZGODNY),
        (Decimal("12.00"), 12.4, ComplianceStatus.PRZEKROCZONY),
        # Wartość równa limitowi po zaokrągleniu do 2 miejsc jest zgodna
        (Decimal("40.00"), 40.004, ComplianceStatus.ZGODNY),
        (Decimal("40.00"), 40.006, ComplianceStatus.PRZEKROCZONY),
    ],
)
def test_value_is_compared_with_zone_limit(limit, value, status):
    indicator = evaluate(Parameter.WYSOKOSC, limit, value)

    assert indicator == Indicator(Parameter.WYSOKOSC, float(limit), value, status)


def test_zone_without_limit_reports_value_without_verdict():
    indicator = evaluate(Parameter.UDZIAL_ZABUDOWY, None, 25.0)

    assert (indicator.status, indicator.limit, indicator.wartosc) == (ComplianceStatus.BRAK_LIMITU, None, 25.0)


def test_missing_value_with_limit_is_lack_of_data():
    indicator = evaluate(Parameter.INTENSYWNOSC, Decimal("1.20"), None)

    assert indicator.status is ComplianceStatus.BRAK_DANYCH


def test_biologically_active_area_shows_requirement_without_assessment():
    with_limit = evaluate(Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA, Decimal("30.00"), 99.0, szacowana=True)
    without_limit = evaluate(Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA, None, None)

    assert (with_limit.limit, with_limit.wartosc, with_limit.szacowana) == (30.0, None, False)
    assert with_limit.status is ComplianceStatus.NIE_OCENIANY
    assert without_limit.status is ComplianceStatus.BRAK_LIMITU


def test_part_without_buildings_is_compliant_with_zero():
    assert evaluate(Parameter.UDZIAL_ZABUDOWY, Decimal("40.00"), 0.0).status is ComplianceStatus.ZGODNY


def test_estimated_flag_is_kept_for_assessed_and_unlimited_indicators():
    assert evaluate(Parameter.WYSOKOSC, Decimal("9.00"), 12.0, szacowana=True).szacowana is True
    assert evaluate(Parameter.INTENSYWNOSC, None, 0.5, szacowana=True).szacowana is True
    assert evaluate(Parameter.WYSOKOSC, Decimal("9.00"), 6.0).szacowana is False


def test_parameters_are_zone_table_columns():
    # Nazwy kolumn strefa_planistyczna (zapytanie odczytuje limity po tych nazwach)
    assert [parameter.value for parameter in Parameter] == [
        "maks_wysokosc_zabudowy",
        "maks_udzial_powierzchni_zabudowy",
        "maks_nadziemna_intensywnosc_zabudowy",
        "min_udzial_powierzchni_biologicznie_czynnej",
    ]
