"""Testy odczytu pól obiektów źródłowych (liczby, daty, kody, identyfikatory)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from spacerownik.importers.fields import (
    FeatureMappingError,
    code,
    date_value,
    decimal_value,
    integer_value,
    local_datetime,
    required,
    text,
    utc_datetime,
    uuid_value,
)
from spacerownik.importers.gml_features import FeatureProperty, FeatureRecord


def _record(**values: str) -> FeatureRecord:
    return FeatureRecord("obiekt", "obiekt.1", [FeatureProperty(name, value) for name, value in values.items()])


def test_required_returns_text_or_reports_missing_field():
    assert required(_record(ID_DZIALKI="246401_1.0095.58/4"), "id_dzialki") == "246401_1.0095.58/4"
    with pytest.raises(FeatureMappingError, match="Brak pola ID_DZIALKI"):
        required(_record(), "ID_DZIALKI")


def test_text_takes_first_present_alias():
    record = _record(POLE_EWIDENYJNE="0.0512")

    assert text(record, "POLE_EWIDENCYJNE", "POLE_EWIDENYJNE") == "0.0512"
    assert text(record, "NAZWA_GMINY") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.0512", Decimal("0.0512")),
        ("12", Decimal(12)),
        ("-1.5", Decimal("-1.5")),
    ],
)
def test_decimal_value_reads_dot_separator_exactly(value, expected):
    assert decimal_value(_record(POLE=value), "POLE") == expected


@pytest.mark.parametrize("value", ["0,0512", "abc", "NaN", "Infinity"])
def test_decimal_value_rejects_non_numbers(value):
    with pytest.raises(FeatureMappingError, match="Pole POLE nie jest liczbą"):
        decimal_value(_record(POLE=value), "POLE")


def test_decimal_value_of_missing_field_is_none():
    assert decimal_value(_record(), "POLE") is None


def test_integer_value_accepts_zero_fraction_and_rejects_real_fraction():
    assert integer_value(_record(KONDYGNACJE="2.0"), "KONDYGNACJE") == 2
    assert integer_value(_record(KONDYGNACJE="3"), "KONDYGNACJE") == 3
    with pytest.raises(FeatureMappingError, match="nie jest liczbą całkowitą"):
        integer_value(_record(KONDYGNACJE="2.5"), "KONDYGNACJE")


def test_date_value():
    assert date_value(_record(obowiazujeOd="2025-12-30"), "obowiazujeOd") == date(2025, 12, 30)
    with pytest.raises(FeatureMappingError, match="nie jest datą"):
        date_value(_record(obowiazujeOd="30.12.2025"), "obowiazujeOd")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-03-01T10:20:30", datetime(2024, 3, 1, 10, 20, 30)),
        ("2024-03-01 10:20:30", datetime(2024, 3, 1, 10, 20, 30)),
        ("2024-03-01T10:20:30.123", datetime(2024, 3, 1, 10, 20, 30, 123000)),
        ("2024-03-01", datetime(2024, 3, 1)),
        # Strefa jest pomijana bez przeliczania zegara (jak w GeoBench)
        ("2024-03-01T10:20:30+02:00", datetime(2024, 3, 1, 10, 20, 30)),
    ],
)
def test_local_datetime_has_no_time_zone(value, expected):
    result = local_datetime(_record(DATA=value), "DATA")

    assert result == expected
    assert result.tzinfo is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2025-12-30T12:00:00Z", datetime(2025, 12, 30, 12, tzinfo=UTC)),
        ("2025-12-30T13:00:00+01:00", datetime(2025, 12, 30, 12, tzinfo=UTC)),
        # Wartość bez strefy traktujemy jako UTC
        ("2025-12-30T12:00:00", datetime(2025, 12, 30, 12, tzinfo=UTC)),
    ],
)
def test_utc_datetime_is_converted_to_utc(value, expected):
    result = utc_datetime(_record(poczatekWersjiObiektu=value), "poczatekWersjiObiektu")

    assert result == expected
    assert result.utcoffset() == timedelta(0)


def test_invalid_datetime_is_reported():
    with pytest.raises(FeatureMappingError, match="Pole DATA nie jest datą i czasem"):
        local_datetime(_record(DATA="wczoraj"), "DATA")
    assert utc_datetime(_record(), "DATA") is None


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("https://example.invalid/RodzajStrefyPlanistycznejKod/strefaCmentarzy", "strefaCmentarzy"),
        ("https://example.invalid/StatusKod/prawnieWiazacy/", "prawnieWiazacy"),
        ("https://example.invalid/lista#wylozony", "wylozony"),
        ("", None),
    ],
)
def test_code_is_taken_from_href_end(href, expected):
    record = FeatureRecord("strefa", None, [FeatureProperty("nazwa", None, href or None, None)])

    assert code(record, "nazwa") == expected


def test_code_of_missing_field_is_none():
    assert code(_record(), "status") is None


def test_uuid_value_ignores_letter_case():
    expected = uuid.UUID("638a0241-a968-43eb-a58e-4f50bee853ce")

    assert uuid_value(_record(ID_IIP="638A0241-A968-43EB-A58E-4F50BEE853CE"), "ID_IIP") == expected
    with pytest.raises(FeatureMappingError, match="nie jest identyfikatorem UUID"):
        uuid_value(_record(ID_IIP="punkty_adresowe.638A0241"), "ID_IIP")
    with pytest.raises(FeatureMappingError, match="Brak pola ID_IIP"):
        uuid_value(_record(), "ID_IIP")
