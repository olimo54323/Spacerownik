"""Wynik mapowania obiektu i podsumowanie importu (przeniesienie MappedFeature i ImportReport z GeoBench)."""

from collections import Counter
from dataclasses import dataclass, field

from spacerownik.importers.geometry import GeometryStatus


@dataclass(frozen=True)
class MappedFeature[T]:
    """Wiersz tabeli zbudowany z obiektu źródłowego oraz los jego geometrii."""

    entity: T
    geometry_status: GeometryStatus
    geometry_reason: str | None = None
    arc_count: int = 0


@dataclass(frozen=True)
class RejectedFeature:
    """Obiekt, którego nie zapisano, z powodem (log odrzuconych)."""

    type_name: str
    id: str | None
    reason: str


@dataclass(frozen=True)
class ImportWarning:
    """Uwaga do obiektu zapisanego z ograniczeniem, np. bez geometrii albo z geometrią naprawioną."""

    type_name: str
    id: str | None
    message: str


@dataclass
class ImportReport:
    """Podsumowanie importu jednego źródła.

    Liczniki geometrii dotyczą obiektów przyjętych do zapisu: geometria odrzucona oznacza zapis obiektu
    bez geometrii (z ostrzeżeniem).
    """

    # Wszystkie obiekty odczytane ze źródła
    read: int = 0
    saved: int = 0
    # Obiekty o identyfikatorze już przyjętym w tym imporcie (np. na styku stron WFS); pomijane
    duplicates: int = 0
    geometry_valid: int = 0
    geometry_repaired: int = 0
    geometry_rejected: int = 0
    # Łuki zamienione na odcinki
    arcs: int = 0
    duration_s: float = 0.0
    rejected: list[RejectedFeature] = field(default_factory=list)
    warnings: list[ImportWarning] = field(default_factory=list)
    # Obiekty typów, których import nie obsługuje (np. DokumentFormalny), według typu
    skipped_by_type: Counter[str] = field(default_factory=Counter)

    @property
    def skipped(self) -> int:
        return self.skipped_by_type.total()

    def reject(self, type_name: str, id_: str | None, reason: str) -> None:
        self.rejected.append(RejectedFeature(type_name, id_, reason))

    def warn(self, type_name: str, id_: str | None, message: str) -> None:
        self.warnings.append(ImportWarning(type_name, id_, message))

    def skip(self, type_name: str) -> None:
        self.skipped_by_type[type_name] += 1

    def accept(self, type_name: str, id_: str | None, mapped: MappedFeature) -> None:
        """Liczy geometrię przyjętego obiektu; naprawa i brak geometrii trafiają do ostrzeżeń."""
        match mapped.geometry_status:
            case GeometryStatus.VALID:
                self.geometry_valid += 1
            case GeometryStatus.REPAIRED:
                self.geometry_repaired += 1
                self.warn(type_name, id_, f"Geometria naprawiona: {mapped.geometry_reason}")
            case GeometryStatus.REJECTED:
                self.geometry_rejected += 1
                self.warn(type_name, id_, f"Zapisano bez geometrii: {mapped.geometry_reason}")
        self.arcs += mapped.arc_count

    def __str__(self) -> str:
        duplicates = f", duplikaty {self.duplicates}" if self.duplicates else ""
        return (
            f"odczytane {self.read}, zapisane {self.saved}, odrzucone {len(self.rejected)}, "
            f"pominięte {self.skipped}{duplicates}; "
            f"geometrie: poprawne {self.geometry_valid}, naprawione {self.geometry_repaired}, "
            f"odrzucone {self.geometry_rejected}, łuki {self.arcs}; czas {self.duration_s:.1f} s"
        )
