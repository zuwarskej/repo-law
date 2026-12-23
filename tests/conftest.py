"""Fixtures the suites share."""

from collections.abc import Iterator

import pytest

from support import hermetic


@pytest.fixture
def hermetic_git(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """git reads a global file made here, never the host's."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        hermetic(monkeypatch, tmp_path_factory.mktemp("git"))
        yield
