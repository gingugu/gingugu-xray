"""Shared pytest fixtures.

The suite runs X-ray on its own: no gingugu is installed, so ``host`` answers for
itself. What needs a brain (the snapshot store, scar tissue, the MCP tool, the
proxy) is tested in gingugu, where the brain is.
"""

from __future__ import annotations

import pytest

from tests.xray_lang_fixtures import fake  # noqa: F401 - X-ray language suites


@pytest.fixture(autouse=True)
def own_state(monkeypatch: pytest.MonkeyPatch, tmp_path_factory):
    """State in a directory of the test's own, never the developer's."""
    monkeypatch.setenv("GINGUGU_XRAY_STATE", str(tmp_path_factory.mktemp("xray-home")))


@pytest.fixture(autouse=True)
def not_under_a_client(monkeypatch: pytest.MonkeyPatch):
    """Run as if no client launched the suite."""
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)


@pytest.fixture(autouse=True)
def no_scars_from_the_real_brain(monkeypatch: pytest.MonkeyPatch):
    """X3 scar tissue off: with a gingugu installed beside X-ray, every read and
    edit hook test would otherwise ask the developer's own brain about the file."""
    monkeypatch.setenv("MEMORY_XRAY_SCARS", "off")


@pytest.fixture(autouse=True)
def no_real_sibling_checkouts(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """No sibling search of the developer's own folders (docs map, cross-repo links)."""
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(tmp_path / "no-sibling-roots"))
