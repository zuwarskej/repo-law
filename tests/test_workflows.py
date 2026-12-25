"""The four reusable workflows, the `docs` target and actionlint's one ignore.

A workflow is read as YAML, where a bare `on` key loads as True. The `docs` target runs through
make, in a git repository built here when it selects by `BASE`, as CI runs it.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from support import ROOT, docs, git, write

WORKFLOWS = ROOT / ".github" / "workflows"
REUSABLE = ("scan", "body", "docs", "links")
CHECKOUT = re.compile(r"actions/checkout@[0-9a-f]{40}")
SETUP_NODE = "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce"
IGNORE = 'property "workflow_(repository|sha)" is not defined'


def load(name: str) -> tuple[str, dict[Any, Any]]:
    text = (WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def triggers(data: dict[Any, Any]) -> Any:
    return data["on"] if "on" in data else data[True]


def steps(data: dict[Any, Any]) -> Iterator[dict[str, Any]]:
    for job in data["jobs"].values():
        yield from job.get("steps", [])


def grants(data: dict[Any, Any]) -> Iterator[Any]:
    yield data.get("permissions")
    for job in data["jobs"].values():
        yield job.get("permissions")


# ---- what each workflow brings ---------------------------------------------------------------


@pytest.mark.parametrize("name", REUSABLE)
def test_each_workflow_brings_its_config(name):
    text, data = load(name)

    # called, never triggered; no input
    assert triggers(data) == {"workflow_call": None}

    # only actions/checkout and actions/setup-node, pinned by full sha with its version: no
    # action runs a docs tool
    uses = [step["uses"] for step in steps(data) if "uses" in step]
    assert uses and all(CHECKOUT.fullmatch(each) or each == SETUP_NODE for each in uses), uses
    for line in text.splitlines():
        if "uses:" in line:
            assert re.search(r"@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), line

    # repo-law at the commit of this workflow, in a directory of its own
    checkouts = [step for step in steps(data) if CHECKOUT.fullmatch(step.get("uses", ""))]
    law = [s for s in checkouts if s["with"].get("repository") == "${{ job.workflow_repository }}"]
    assert len(law) == 1, law
    assert law[0]["with"]["ref"] == "${{ job.workflow_sha }}"
    assert law[0]["with"]["path"] == "law"
    for step in checkouts:
        assert step["with"]["persist-credentials"] is False
        if step is not law[0]:
            assert "repository" not in step["with"] and step["with"]["path"] == "code"

    # links.yml alone may write: it opens or updates an issue
    granted = [each for each in grants(data) if each is not None]
    writes = [each for each in granted if "write" in str(each)]
    assert writes == ([{"contents": "read", "issues": "write"}] if name == "links" else [])
    if name != "links":
        assert data["permissions"] == {"contents": "read"}

    scripts = "\n".join(step.get("run", "") for step in steps(data))
    if name == "scan":
        # the rules come from repo-law's checkout, never written here or read from the code
        assert re.search(
            r"gitleaks\" git .*\\\n\s+--config law/src/repo_law/gitleaks\.toml ", scripts
        )
        assert not re.search(r"(?<!\w)law/gitleaks\.toml", scripts)
        assert "useDefault" not in text
        assert "--ignore-gitleaks-allow" in scripts and "code/.git" in scripts
    if name == "body":
        assert "python3 -I law/src/repo_law/pr_rule.py " in scripts
        # the description is held to the rules of the commits
        assert re.search(
            r"gitleaks\" stdin --no-banner --redact \\\n\s+"
            r"--config law/src/repo_law/gitleaks\.toml ",
            scripts,
        )
        assert not re.search(r"(?<!\w)law/gitleaks\.toml", scripts)
    if name == "docs":
        assert 'make -C law docs TREE="$GITHUB_WORKSPACE/code" BASE="$BASE" HEAD="$HEAD"' in scripts
        assert 'python3 -I "$GITHUB_WORKSPACE/law/src/repo_law/adr_guard.py" "$BASE"' in scripts
    if name == "links":
        assert 'make -C law links TREE="$GITHUB_WORKSPACE/code"' in scripts


# ---- Node for the npm tools ------------------------------------------------------------------

# markdownlint-cli2 0.25 needs Node 22 or newer, set up by SETUP_NODE, one version in every job
# so Renovate raises it in one pull request; the runner's default Node is never assumed
NPM_TARGETS = ("docs", "verify", "test", "node_modules")
MAKE = re.compile(r"\bmake\b([^\n]*)")


def needs_node(script: str) -> bool:
    """A script runs `npm ci`, or a make target of repo-law that installs `node_modules`."""
    if re.search(r"\bnpm ci\b", script):
        return True
    for args in MAKE.findall(script):
        words = re.split(r"\s+", args.strip())
        if any(word in NPM_TARGETS for word in words):
            return True
    return False


def test_every_npm_job_sets_up_one_node_of_22_or_newer():
    jobs = []
    versions = set()
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            each = job.get("steps", [])
            first = next(
                (i for i, step in enumerate(each) if needs_node(step.get("run", ""))), None
            )
            if first is None:
                continue
            jobs.append(f"{path.name}:{name}")
            node = [(i, step) for i, step in enumerate(each) if step.get("uses") == SETUP_NODE]
            assert len(node) == 1, f"{path.name}:{name} does not set up Node with {SETUP_NODE}"
            i, step = node[0]
            assert i < first, f"{path.name}:{name} sets up Node after it needs it"
            assert set(step["with"]) == {"node-version", "package-manager-cache"}, step
            assert step["with"]["package-manager-cache"] is False, step
            versions.add(step["with"]["node-version"])
    # the jobs that need Node are found, so the check cannot pass on none
    assert {"ci.yml:verify", "ci.yml:test", "docs.yml:docs"} <= set(jobs), jobs
    assert len(versions) == 1 and all(isinstance(v, int) and v >= 22 for v in versions), versions


# ---- the docs check what a pull request adds -------------------------------------------------

LONG = " ".join(["word"] * 30)  # 149 characters: over MD013's 100
OLD_ADR = "# ADR 0001 — One\n\nDate: 2026-12-01 · Status: {status}\n\n## Context\n\nWe do X.\n"
BASE_TREE = {
    "README.md": "# Demo\n\nA clean page.\n",
    "guide.md": f"# Guide\n\n{LONG}\n",
    "docs/adr/0001-one.md": OLD_ADR.format(status="accepted"),
    "docs/architecture/map.md": "# Map\n\nThe parts.\n",
}


def pull_request(tmp_path: Path, change: dict[str, str]) -> tuple[Path, str, str]:
    """A repository whose base holds BASE_TREE and whose pull request writes `change`; the
    working tree is the pull request's head. Returns the tree, the base and the head."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet")
    write(repo, BASE_TREE)
    git(repo, "add", "-A")
    git(repo, "commit", "--quiet", "-m", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "switch", "--quiet", "-c", "change")
    write(repo, change)
    git(repo, "add", "-A")
    git(repo, "commit", "--quiet", "-m", "change")
    return repo, base, git(repo, "rev-parse", "HEAD").strip()


def docs_from(
    tree: Path, *variables: str, environment: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """repo-law's `docs` target over the tree, through make as `docs.yml` runs it, the files
    chosen by these variables."""
    unset = ("MAKEFLAGS", "MAKELEVEL", "MFLAGS", "FILES", "BASE", "HEAD")
    return subprocess.run(
        ["make", "-C", str(ROOT), "--no-print-directory", "docs", f"TREE={tree}", *variables],
        env={**{k: v for k, v in os.environ.items() if k not in unset}, **(environment or {})},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )


def test_the_docs_check_what_a_pull_request_adds(tmp_path, hermetic_git):
    # a pull request that modifies an old file with a form violation is red
    case = tmp_path / "modified"
    case.mkdir()
    repo, base, _ = pull_request(case, {"guide.md": BASE_TREE["guide.md"] + "\nMore.\n"})
    done = docs_from(repo, f"BASE={base}")
    assert done.returncode != 0 and "guide.md:3" in done.stdout + done.stderr, done.stderr
    assert "MD013" in done.stdout + done.stderr
    assert "ls-lint over 1 files" in done.stdout

    # one that changes only the status of an accepted ADR selects nothing under docs/adr/, and
    # is green, though the ADR, read whole, breaks the heading rule
    case = tmp_path / "status"
    case.mkdir()
    repo, base, _ = pull_request(
        case, {"docs/adr/0001-one.md": OLD_ADR.format(status="deprecated")}
    )
    done = docs_from(repo, f"BASE={base}")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "no file given, nothing to check" in done.stdout
    assert docs(repo, ["docs/adr/0001-one.md"]).returncode != 0

    # an unchanged old file with a violation is never selected
    case = tmp_path / "added"
    case.mkdir()
    repo, base, head = pull_request(case, {"notes.md": "# Notes\n\nShort.\n"})
    done = docs_from(repo, f"BASE={base}", f"HEAD={head}")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ls-lint over 1 files" in done.stdout

    # an added ADR that breaks the heading rule of the docs/adr/*.md override is red
    case = tmp_path / "adr"
    case.mkdir()
    repo, base, _ = pull_request(
        case, {"docs/adr/0002-two.md": "---\nstatus: proposed\n---\n\n# Two\n\n## Why\n\nY.\n"}
    )
    done = docs_from(repo, f"BASE={base}")
    assert done.returncode != 0
    assert "docs/adr/0002-two.md" in done.stdout + done.stderr
    assert "MD043" in done.stdout + done.stderr
    assert "ls-lint over 1 files" in done.stdout


def test_the_docs_check_reads_a_rename_as_the_file_it_adds(tmp_path, hermetic_git):
    repo, base, _ = pull_request(tmp_path, {"notes.md": "# Notes\n\nShort.\n"})
    git(repo, "mv", "guide.md", "manual.md")
    git(repo, "commit", "--quiet", "-m", "rename")

    done = docs_from(repo, f"BASE={base}")

    assert done.returncode != 0 and "manual.md:3" in done.stdout + done.stderr, done.stderr
    assert "ls-lint over 2 files" in done.stdout


def test_the_docs_check_refuses_what_it_cannot_select(tmp_path, hermetic_git):
    repo, base, _ = pull_request(tmp_path, {"notes.md": "# Notes\n\nShort.\n"})
    tree = git(repo, "rev-parse", "HEAD^{tree}").strip()
    unrelated = git(repo, "commit-tree", tree, "-m", "unrelated").strip()

    def refused(needle: str, *variables: str) -> None:
        done = docs_from(repo, *variables)
        assert done.returncode == 2, done.stdout + done.stderr
        assert needle in done.stderr, done.stderr
        assert "ls-lint over" not in done.stdout and "nothing to check" not in done.stdout

    refused("docs: BASE and FILES are both given", f"BASE={base}", "FILES=notes.md")
    could_not = "docs: git could not select the files"
    refused(could_not, "BASE=no-such-base")
    refused(could_not, f"BASE={base}", "HEAD=no-such-head")
    refused(could_not, f"BASE={unrelated}")


def test_the_docs_check_refuses_an_empty_base(tmp_path, hermetic_git):
    repo, _, _ = pull_request(tmp_path, {"notes.md": "# Notes\n\nShort.\n"})
    # given empty on the command line, or in the environment: never read as not given
    for done in (docs_from(repo, "BASE="), docs_from(repo, environment={"BASE": ""})):
        assert done.returncode == 2, done.stdout + done.stderr
        assert "docs: BASE is given empty" in done.stderr, done.stderr
        assert "ls-lint over" not in done.stdout and "nothing to check" not in done.stdout


# ---- a planted config hides nothing ----------------------------------------------------------

PLANTED = {
    # a line over 100 characters, under a nested config and a root one that turn MD013 off
    "markdownlint-cli2": (
        {
            "sub/page.md": f"# Page\n\n{LONG}\n",
            "sub/.markdownlint.yaml": "MD013: false\n",
            ".markdownlint-cli2.yaml": "config:\n  MD013: false\n",
        },
        {"sub/page.md": "# Page\n\nShort.\n"},
        "MD013",
    ),
    # a broken relative link, listed in a .lycheeignore at the tree's root
    "lychee": (
        {
            "page.md": "# Page\n\nSee [the guide](missing.md).\n",
            ".lycheeignore": "missing.md\n",
            "lychee.toml": 'exclude = ["missing"]\n',
        },
        {"missing.md": "# Missing\n\nFound.\n"},
        "missing.md",
    ),
    # a file badly named, under a .ls-lint.yml allowing its name
    "ls-lint": (
        {
            "docs/architecture/Map_Of_It.md": "# Map\n\nThe parts.\n",
            ".ls-lint.yml": "ls:\n  docs:\n    architecture:\n      .md: regex:.+\n",
        },
        {},
        "Map_Of_It.md",
    ),
}


@pytest.mark.parametrize("tool", sorted(PLANTED))
def test_a_planted_config_hides_nothing(tmp_path, tool):
    planted, fixed, needle = PLANTED[tool]
    tree = tmp_path / "tree"
    write(tree, planted)

    done = docs(tree, sorted(planted))

    assert done.returncode != 0, done.stdout + done.stderr
    assert needle in done.stdout + done.stderr

    # the same tree with the fault fixed is green: the fault, not the tree, made it red
    if tool == "ls-lint":
        (tree / "docs/architecture/Map_Of_It.md").rename(tree / "docs/architecture/map.md")
        files = ["docs/architecture/map.md", ".ls-lint.yml"]
    else:
        write(tree, fixed)
        files = sorted({*planted, *fixed})
    done = docs(tree, files)
    assert done.returncode == 0, done.stdout + done.stderr


# ---- actionlint, one narrow ignore -----------------------------------------------------------

CALLED = """\
on:
  workflow_call:
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          repository: ${{{{ job.workflow_repository }}}}
          ref: ${{{{ job.{sha} }}}}
          persist-credentials: false
"""


def test_actionlint_ignores_two_properties_only(tmp_path):
    config = ROOT / ".github" / "actionlint.yaml"
    ignores = [
        pattern
        for entry in yaml.safe_load(config.read_text())["paths"].values()
        for pattern in entry["ignore"]
    ]
    assert ignores == [IGNORE]
    actionlint = shutil.which("actionlint")
    assert actionlint, "actionlint is not on PATH"

    def lint(sha: str) -> subprocess.CompletedProcess[str]:
        workflow = tmp_path / f"{sha}.yml"
        workflow.write_text(CALLED.format(sha=sha))
        return subprocess.run(
            [actionlint, "-config-file", str(config), "-no-color", workflow.name],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    done = lint("workflow_sha")
    assert done.returncode == 0, done.stdout + done.stderr

    done = lint("workflow_shaa")
    assert done.returncode == 1
    assert 'property "workflow_shaa" is not defined' in done.stdout


# ---- the scan applies the ignore file of the base --------------------------------------------

SCAN_STEP = "the commits of the pull request hold no secret (gitleaks)"
IGNORE_AT_BASE = "# settled before the content\nbase-commit:base.txt:generic-api-key:1\n"
IGNORE_AT_HEAD = "head-commit:head.txt:generic-api-key:1\n"


def entries(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]


def commit(repo: Path, files: dict[str, str | None], message: str) -> str:
    """A commit that adds these files, or removes those given as None, through git's own
    plumbing: the objects and the index, never a file of the working tree. Returns its sha."""
    for rel, text in files.items():
        if text is None:
            git(repo, "update-index", "--force-remove", rel)
            continue
        blob = subprocess.run(
            ["git", "hash-object", "-w", "--stdin"],
            cwd=repo,
            input=text,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
    git(repo, "commit", "--quiet", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def scan_run(
    tmp_path: Path, base: dict[str, str | None], head: dict[str, str | None]
) -> tuple[Path, Path]:
    """The scan step's script, read from scan.yml, run with bash as the runner runs it in a
    workspace whose `code` holds a base and a head commit, with a stub gitleaks that keeps its
    arguments and the content of the ignore file it is handed. Returns the runner's temporary
    directory and the workspace."""
    workspace = tmp_path / "workspace"
    code = workspace / "code"
    code.mkdir(parents=True)
    git(code, "init", "--quiet")
    base_sha = commit(code, base, "base")
    head_sha = commit(code, head, "head")

    runner = tmp_path / "runner"
    (runner / "gitleaks").mkdir(parents=True)
    stub = runner / "gitleaks" / "gitleaks"
    stub.write_text(
        "#!/bin/sh\n"
        f'echo "$*" > "{runner}/seen.argv"\n'
        'while [ "$#" -gt 0 ]; do\n'
        '  if [ "$1" = --gitleaks-ignore-path ]; then\n'
        f'    echo "$2" > "{runner}/seen.path"; cat "$2" > "{runner}/seen.ignore"\n'
        "  fi\n"
        "  shift\n"
        "done\n"
    )
    stub.chmod(0o755)

    script = tmp_path / "scan.sh"
    script.write_text(next(s for s in steps(load("scan")[1]) if s.get("name") == SCAN_STEP)["run"])
    done = subprocess.run(
        ["bash", "-e", str(script)],
        cwd=workspace,
        env={**os.environ, "BASE": base_sha, "HEAD": head_sha, "RUNNER_TEMP": str(runner)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return runner, workspace


def test_the_scan_reads_the_ignore_file_of_the_base(tmp_path, hermetic_git):
    # base and head carry different .gitleaksignore: gitleaks is handed the base's content
    case = tmp_path / "both"
    case.mkdir()
    runner, workspace = scan_run(
        case, {".gitleaksignore": IGNORE_AT_BASE}, {".gitleaksignore": IGNORE_AT_HEAD}
    )
    seen = (runner / "seen.ignore").read_text()
    assert seen == IGNORE_AT_BASE
    assert IGNORE_AT_HEAD.strip() not in seen
    # a file outside both checkouts, the other options kept
    path = Path((runner / "seen.path").read_text().strip())
    assert path.is_file() and not path.is_relative_to(workspace)
    argv = (runner / "seen.argv").read_text()
    assert "--ignore-gitleaks-allow" in argv and "--config law/src/repo_law/gitleaks.toml" in argv

    # none at the base, one at the head: an ignore file with no entry
    case = tmp_path / "none-at-base"
    case.mkdir()
    runner, workspace = scan_run(case, {"a.txt": "a\n"}, {".gitleaksignore": IGNORE_AT_HEAD})
    assert entries((runner / "seen.ignore").read_text()) == []
    path = Path((runner / "seen.path").read_text().strip())
    assert path.is_file() and not path.is_relative_to(workspace)

    # one at the base, removed by the head: the base's still applies
    case = tmp_path / "removed-at-head"
    case.mkdir()
    runner, _ = scan_run(case, {".gitleaksignore": IGNORE_AT_BASE}, {".gitleaksignore": None})
    assert (runner / "seen.ignore").read_text() == IGNORE_AT_BASE
