"""What the suites share: the repository's root, git that reads one global file made here and
never the host's, and repo-law's `docs` target run as CI runs it, through `make`."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def hermetic(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """git reads `home/gitconfig` alone: no host identity, hook, signing or system file."""
    gitconfig = home / "gitconfig"
    gitconfig.write_text(
        "[init]\n\tdefaultBranch = main\n[user]\n\tname = t\n\temail = t@example.invalid\n"
        "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        check=True,
        text=True,
        stdin=subprocess.DEVNULL,
    ).stdout


def write(tree: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def docs(tree: Path, files: list[str]) -> subprocess.CompletedProcess[str]:
    """repo-law's `docs` target over these files of the tree, as `docs.yml` runs it: through
    make, from outside the tree, the files in FILES one per line."""
    # make's own variables from an outer `make test` would reach the inner make
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS")}
    return subprocess.run(
        ["make", "-C", str(ROOT), "--no-print-directory", "docs", f"TREE={tree}"],
        env={**env, "FILES": "\n".join(files)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )
