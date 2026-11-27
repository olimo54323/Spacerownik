"""Testy raportu importu."""

from spacerownik.importers.geometry import GeometryStatus
from spacerownik.importers.report import ImportReport, MappedFeature


def test_accept_counts_geometry_statuses_and_arcs():
    report = ImportReport()

    report.accept("dzialki", "1", MappedFeature("d1", GeometryStatus.VALID, arc_count=2))
    report.accept("dzialki", "2", MappedFeature("d2", GeometryStatus.REPAIRED, "Self-intersection[5 5]"))
    report.accept("dzialki", "3", MappedFeature("d3", GeometryStatus.REJECTED, "Brak geometrii."))

    assert (report.geometry_valid, report.geometry_repaired, report.geometry_rejected) == (1, 1, 1)
    assert report.arcs == 2
    assert [(w.id, w.message) for w in report.warnings] == [
        ("2", "Geometria naprawiona: Self-intersection[5 5]"),
        ("3", "Zapisano bez geometrii: Brak geometrii."),
    ]


def test_rejected_and_skipped_are_listed_by_type():
    report = ImportReport()

    report.reject("StrefaPlanistyczna", "1SPU", "Brak pola symbol.")
    report.skip("DokumentFormalny")
    report.skip("DokumentFormalny")
    report.skip("Inny")

    assert report.rejected[0].reason == "Brak pola symbol."
    assert report.skipped_by_type == {"DokumentFormalny": 2, "Inny": 1}
    assert report.skipped == 3


def test_summary_text():
    report = ImportReport(read=10, saved=7, duplicates=1, duration_s=2.34)
    report.reject("dzialki", "x", "Brak pola ID_DZIALKI.")
    report.skip("inne")
    report.accept("dzialki", "1", MappedFeature("d", GeometryStatus.VALID, arc_count=3))

    assert str(report) == (
        "odczytane 10, zapisane 7, odrzucone 1, pominięte 1, duplikaty 1; "
        "geometrie: poprawne 1, naprawione 0, odrzucone 0, łuki 3; czas 2.3 s"
    )


def test_summary_without_duplicates_omits_them():
    assert "duplikaty" not in str(ImportReport())
