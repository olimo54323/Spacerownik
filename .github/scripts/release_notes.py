"""Notatki wydania z CHANGELOG.md dla tagu vX.Y.Z (workflow Wydanie, `.github/workflows/release.yml`).

Sprawdza, że tag odpowiada wersji z `pyproject.toml`, i wypisuje treść sekcji tej wersji z `CHANGELOG.md` (bez
nagłówka i bez odnośników na końcu pliku). Przy niezgodności kończy się kodem 1 z komunikatem, a wydanie się
nie zaczyna. Wywołanie: `python3 .github/scripts/release_notes.py v1.0.0 > release-notes.md`.
"""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Nagłówek sekcji wersji: "## [1.0.0] – 2026-11-30" (półpauza i data ISO)
SECTION = re.compile(r"^## \[(?P<version>[^\]]+)\] – (?P<date>\d{4}-\d{2}-\d{2})$", re.MULTILINE)
# Odnośnik wersji na końcu pliku, np. "[1.0.0]: https://github.com/..." – nie należy do treści sekcji
LINK = re.compile(r"^\[[^\]]+\]: ")


def project_version(root: Path = ROOT) -> str:
    """Wersja projektu z `pyproject.toml` – jedyne miejsce, w którym się ją zmienia."""
    return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def release_notes(changelog: str, version: str) -> str:
    """Treść sekcji wersji bez nagłówka; ValueError, gdy sekcji (z datą) nie ma albo jest pusta."""
    headers = list(SECTION.finditer(changelog))
    for index, header in enumerate(headers):
        if header["version"] != version:
            continue
        end = headers[index + 1].start() if index + 1 < len(headers) else len(changelog)
        lines = changelog[header.end() : end].splitlines()
        body = "\n".join(line for line in lines if not LINK.match(line)).strip()
        if body:
            return body + "\n"
        break
    raise ValueError(f"CHANGELOG.md nie ma sekcji wersji {version} z datą i treścią.")


def main(argv: list[str]) -> int:
    tag = argv[1] if len(argv) > 1 else ""
    version = project_version()
    if tag != f"v{version}":
        print(f"Tag {tag!r} nie odpowiada wersji {version} z pyproject.toml (oczekiwany v{version}).", file=sys.stderr)
        return 1
    try:
        notes = release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
