"""Wydanie: wersja z pyproject.toml ma sekcję w CHANGELOG.md, a skrypt notatek sprawdza tag (workflow Wydanie)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "release_notes.py"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

CHANGELOG = (
    "# Zmiany\n\n"
    "## [1.1.0] – 2027-01-02\n\n- nowe\n\n"
    "## [1.0.0] – 2026-11-30\n\n- pierwsze\n\n"
    "## [0.9.0] – 2026-10-01\n\n"
    "[1.1.0]: https://example.org/v1.1.0\n"
    "[1.0.0]: https://example.org/v1.0.0\n"
)


@pytest.fixture(scope="module")
def release():
    """Skrypt workflowu wczytany jako moduł (nie należy do pakietu spacerownik)."""
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_changelog_has_dated_section_for_project_version(release):
    # Bez sekcji wersji wydanie po tagu się nie zaczyna – ten test zgłasza to już w CI na main
    version = release.project_version()
    notes = release.release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)

    assert notes.strip()
    assert f"[{version}]:" not in notes


def test_release_notes_take_only_own_section_without_links(release):
    assert release.release_notes(CHANGELOG, "1.1.0") == "- nowe\n"
    assert release.release_notes(CHANGELOG, "1.0.0") == "- pierwsze\n"
    # Brak sekcji i sekcja bez treści (same odnośniki) to błąd
    for version in ("2.0.0", "0.9.0"):
        with pytest.raises(ValueError):
            release.release_notes(CHANGELOG, version)


def test_tag_must_match_project_version(release, capsys):
    version = release.project_version()

    assert release.main(["release_notes.py", "v0.0.0"]) == 1
    assert "nie odpowiada wersji" in capsys.readouterr().err
    assert release.main(["release_notes.py", f"v{version}"]) == 0
    assert capsys.readouterr().out.strip()


def test_release_workflow_on_version_tags_checks_version_pushes_image_and_creates_release():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "tags: ['v*']" in workflow
    assert 'python3 .github/scripts/release_notes.py "$GITHUB_REF_NAME" > release-notes.md' in workflow
    # Obraz przed wydaniem, w rejestrze pod nazwą, którą pobiera docker-compose.yml
    assert workflow.index("docker push") < workflow.index("gh release create")
    assert 'IMAGE="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/spacerownik"' in workflow
    assert "image: ghcr.io/olimo54323/spacerownik:${SPACEROWNIK_VERSION:-latest}" in compose
    assert "--notes-file release-notes.md" in workflow
