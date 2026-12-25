"""The package and its release: the wheel carries the scan config and the version of its tag,
and a pull request is the candidate of a release that the merge into `main` makes. The wheel is
built with uv, as the workflow builds it; the workflows are read as YAML, where a bare `on` key
loads as True, and the scripts of their steps run with bash, as the runner runs them, over
repositories made here and the git-cliff the lock holds."""

import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from support import ROOT, git, hermetic, write

WORKFLOWS = ROOT / ".github" / "workflows"
PINNED = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2"),
    "actions/download-artifact": ("9000827ccba6bdab643e8b6fd33ac0654aef8333", "v8.0.2"),
    "pypa/gh-action-pypi-publish": ("7245906fb61fa33a13554f9d5fb856fe61758086", "v1.14.3"),
}


def run_script(
    script: str, tmp_path: Path, cwd: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """A step's `run`, with bash as the runner runs it, with the environment given."""
    path = tmp_path / f"step-{abs(hash(script))}.sh"
    path.write_text(script, encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", "-o", "pipefail", str(path)],
        cwd=cwd,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )


def load(name: str) -> tuple[str, dict[Any, Any]]:
    text = (WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def step_script(data: dict[Any, Any], job: str, step_id: str) -> str:
    step = next(s for s in data["jobs"][job]["steps"] if s.get("id") == step_id)
    return str(step["run"])


def as_list(needs: Any) -> list[str]:
    return [needs] if isinstance(needs, str) else list(needs)


# ---- the package -----------------------------------------------------------------------------


def test_the_wheel_carries_its_data_and_says_it_is_typed(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    done = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out), str(ROOT)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr

    wheels = sorted(out.glob("repo_law-*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as wheel:
        assert (
            wheel.read("repo_law/gitleaks.toml")
            == (ROOT / "src" / "repo_law" / "gitleaks.toml").read_bytes()
        )
        # PEP 561: a consumer's strict mypy reads the package's own types, with no stub and no
        # ignore of its imports
        assert "repo_law/py.typed" in wheel.namelist()
        # the settings of a repository under the law: package data a consumer reads
        assert json.loads(wheel.read("repo_law/settings.json")) == json.loads(
            (ROOT / "src" / "repo_law" / "settings.json").read_text(encoding="utf-8")
        )


# the law's docs tools, carried under repo_law/law/ as they stand in the repository's root
DOCS_TOOLS = (
    "Makefile",
    "package.json",
    "package-lock.json",
    ".markdownlint-cli2.yaml",
    ".ls-lint.yml",
    "lychee.toml",
)


def test_the_wheel_runs_the_docs(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    done = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out), str(ROOT)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr

    site = tmp_path / "site"
    (wheel_path,) = out.glob("repo_law-*.whl")
    with zipfile.ZipFile(wheel_path) as wheel:
        for name in DOCS_TOOLS:
            assert f"repo_law/law/{name}" in wheel.namelist(), name
            assert wheel.read(f"repo_law/law/{name}") == (ROOT / name).read_bytes(), name
        wheel.extractall(site)
    law = site / "repo_law" / "law"

    # what a consumer does with the installed package: the tools from its lock, then its `docs`;
    # make's own variables from an outer `make test` would reach the inner make
    unset = ("MAKEFLAGS", "MAKELEVEL", "MFLAGS", "FILES", "BASE", "HEAD")
    env = {k: v for k, v in os.environ.items() if k not in unset}

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=law,
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=300,
        )

    done = run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    assert done.returncode == 0, done.stdout + done.stderr

    tree = tmp_path / "tree"
    tree.mkdir()
    long_line = " ".join(["word"] * 30)
    write(tree, {"long.md": f"# Long\n\n{long_line}\n", "clean.md": "# Clean\n\nShort.\n"})
    docs = ("make", "--no-print-directory", "docs", f"TREE={tree}")
    done = run(*docs, "FILES=long.md")
    assert done.returncode != 0 and "long.md:3" in done.stdout + done.stderr, done.stderr
    done = run(*docs, "FILES=clean.md")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ls-lint over 1 files" in done.stdout


def test_the_wheel_carries_the_version_of_its_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a clone that takes no tag of this repository, with the files as they stand, tagged v9.8.7
    hermetic(monkeypatch, tmp_path)
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "--quiet", "--no-tags", str(ROOT), str(clone))
    assert git(clone, "tag", "--list").strip() == ""
    files = git(ROOT, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    for name in filter(None, files):
        source = ROOT / name
        if source.is_file():
            (clone / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, clone / name)
    git(clone, "add", "-A")
    git(clone, "commit", "--quiet", "--allow-empty", "-m", "chore: the files as they stand")
    git(clone, "tag", "v9.8.7")

    out = tmp_path / "dist"
    done = subprocess.run(
        ["uv", "build", "--out-dir", str(out), str(clone)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert [p.name for p in sorted(out.glob("*.tar.gz"))] == ["repo_law-9.8.7.tar.gz"]
    wheels = sorted(out.glob("*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as wheel:
        metadata = next(n for n in wheel.namelist() if n.endswith(".dist-info/METADATA"))
        assert re.search(r"(?m)^Version: 9\.8\.7$", wheel.read(metadata).decode()), metadata
    assert wheels[0].name.startswith("repo_law-9.8.7-")


def test_the_project_holds_no_static_version() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert not re.search(r"(?m)^version = ", text)
    assert 'dynamic = ["version"]' in text
    assert not (ROOT / "CHANGELOG.md").exists()


# ---- the candidate and the version: git-cliff over a repository ------------------------------


def repository(tmp_path: Path, name: str, commits: list[str], tag_after: int) -> Path:
    """A repository of these commits, its subjects in order, tagged v1.0.0 after the
    `tag_after`-th (1-based); the tag is on the HEAD when it is the last."""
    repo = tmp_path / name
    repo.mkdir()
    git(repo, "init", "--quiet")
    for i, subject in enumerate(commits, 1):
        write(repo, {"file": f"{i}\n"})
        git(repo, "add", "-A")
        git(repo, "commit", "--quiet", "-m", subject)
        if i == tag_after:
            git(repo, "tag", "v1.0.0")
    return repo


def cliff_env(repo: Path, tmp_path: Path, **extra: str) -> dict[str, str]:
    return {
        "BASE": str(repo),
        "CONFIG": str(ROOT / "cliff.toml"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        **extra,
    }


def test_the_candidate_follows_the_title(tmp_path: Path, hermetic_git: None) -> None:
    script = step_script(load("ci")[1], "candidate", "cliff")
    # a base with a tag and a later commit that gives no release
    repo = repository(tmp_path, "base", ["chore: init", "chore: later"], tag_after=1)
    cases = {
        "feat: a thing": "this pull request releases v1.1.0",
        "feat(scope): a thing": "this pull request releases v1.1.0",
        "fix: a thing": "this pull request releases v1.0.1",
        "feat!: a thing": "this pull request releases v2.0.0",
        "refactor!: a thing": "this pull request releases v2.0.0",
        "chore(scope)!: a thing": "this pull request releases v2.0.0",
        "docs: a thing": "this pull request releases nothing",
        "ci: a thing": "this pull request releases nothing",
        "refactor: a thing": "this pull request releases nothing",
    }
    for title, message in cases.items():
        summary = tmp_path / "summary"
        summary.unlink(missing_ok=True)
        done = run_script(script, tmp_path, ROOT, cliff_env(repo, tmp_path, TITLE=title))
        assert done.returncode == 0, (title, done.stdout, done.stderr)
        assert summary.read_text().strip() == message, title

    # it is information: it fails only when git-cliff cannot run
    done = run_script(
        script, tmp_path, ROOT, cliff_env(tmp_path / "missing", tmp_path, TITLE="feat: a")
    )
    assert done.returncode != 0


def test_nothing_to_release_makes_no_tag(tmp_path: Path, hermetic_git: None) -> None:
    script = step_script(load("release")[1], "version", "cliff")

    def outputs(repo: Path) -> dict[str, str]:
        output = tmp_path / "output"
        output.unlink(missing_ok=True)
        done = run_script(script, tmp_path, ROOT, cliff_env(repo, tmp_path))
        assert done.returncode == 0, (done.stdout, done.stderr)
        return dict(line.split("=", 1) for line in output.read_text().splitlines())

    # the HEAD is already tagged, and a commit that gives no release after a tag: no tag to make
    tagged = repository(tmp_path, "tagged", ["feat: a", "fix: b"], tag_after=2)
    assert outputs(tagged) == {"release": "false"}
    quiet = repository(tmp_path, "quiet", ["feat: a", "docs: b"], tag_after=1)
    assert outputs(quiet) == {"release": "false"}

    # an unreleased fix: the next patch; an unreleased feat: the next minor
    fixed = repository(tmp_path, "fixed", ["feat: a", "fix: b"], tag_after=1)
    assert outputs(fixed) == {"release": "true", "version": "v1.0.1"}
    featured = repository(tmp_path, "featured", ["feat: a", "fix: b", "feat: c"], tag_after=1)
    assert outputs(featured) == {"release": "true", "version": "v1.1.0"}

    # only a release makes a tag
    jobs = load("release")[1]["jobs"]
    assert jobs["tag"]["if"] == "needs.version.outputs.release == 'true'"


# ---- the build refuses a version that is not the tag -----------------------------------------


def test_the_build_refuses_a_version_that_is_not_the_tag(tmp_path: Path) -> None:
    script = step_script(load("release")[1], "build", "names")

    def run(tag: str, names: list[str]) -> subprocess.CompletedProcess[str]:
        work = tmp_path / f"w{abs(hash((tag, tuple(names))))}"
        (work / "dist").mkdir(parents=True)
        for name in names:
            (work / "dist" / name).write_bytes(b"")
        return run_script(script, tmp_path, work, {"TAG": tag})

    def named(version: str) -> list[str]:
        return [f"repo_law-{version}.tar.gz", f"repo_law-{version}-py3-none-any.whl"]

    assert run("v1.2.3", named("1.2.3")).returncode == 0
    for version in ("0.0.0", "1.2.4.dev3+gabc1234", "1.2.3.post1", "1.2", "1.2.30", "11.2.3"):
        assert run("v1.2.3", named(version)).returncode != 0, version
    # one name of the two off, or one missing, or an extra file
    assert run("v1.2.3", [named("1.2.3")[0], named("0.0.0")[1]]).returncode != 0
    assert run("v1.2.3", [named("0.0.0")[0], named("1.2.3")[1]]).returncode != 0
    assert run("v1.2.3", named("1.2.3")[:1]).returncode != 0
    assert run("v1.2.3", [*named("1.2.3"), "other.txt"]).returncode != 0
    # a tag that is not vX.Y.Z
    for tag in ("", "1.2.3", "v1.2", "v1.2.3.4", "v1.2.3-rc1", "main"):
        assert run(tag, named("1.2.3")).returncode != 0, tag


# ---- the shape of the workflows --------------------------------------------------------------


def test_the_release_workflow_holds_its_shape() -> None:
    text, data = load("release")

    # the one trigger: a push to main; nothing granted but what each job holds; one run at a
    # time, none cancelled, so a release in flight is never cut
    assert (data["on"] if "on" in data else data[True]) == {"push": {"branches": ["main"]}}
    assert data["permissions"] == {}
    assert data["concurrency"] == {"group": "release", "cancel-in-progress": False}

    # five jobs, in this order, each with the permission it needs and no more
    jobs = data["jobs"]
    assert list(jobs) == ["version", "tag", "build", "publish", "announce"]
    version, tag, build, publish, announce = (jobs[name] for name in jobs)
    assert version["permissions"] == {"contents": "read"}
    assert tag["permissions"] == {"contents": "write"}
    assert build["permissions"] == {"contents": "read"}
    assert publish["permissions"] == {"id-token": "write"}
    assert announce["permissions"] == {"contents": "write"}
    assert [n for n, j in jobs.items() if j["permissions"].get("contents") == "write"] == [
        "tag",
        "announce",
    ]
    assert "needs" not in version
    assert as_list(tag["needs"]) == ["version"]
    assert sorted(as_list(build["needs"])) == ["tag", "version"]
    assert as_list(publish["needs"]) == ["build"]
    assert "version" in as_list(announce["needs"])
    assert "publish" in as_list(announce["needs"])

    # nothing to release: version ends green, tag is skipped and so is everything after it
    assert tag["if"] == "needs.version.outputs.release == 'true'"
    assert version["outputs"]["release"] and version["outputs"]["version"]
    assert not any("if" in jobs[name] for name in ("build", "publish", "announce"))

    # publish as before: the environment pypi, no checkout, the artifact, the action at its sha
    environment = publish["environment"]
    assert (environment if isinstance(environment, str) else environment["name"]) == "pypi"
    assert "environment" not in build
    assert not any("checkout" in step.get("uses", "") for step in publish["steps"])
    assert [s.get("uses", "").split("@")[0] for s in publish["steps"]] == [
        "actions/download-artifact",
        "pypa/gh-action-pypi-publish",
    ]
    assert "with" not in publish["steps"][1]

    # the actions, by full sha with the version as a comment, and no others
    used: dict[str, set[tuple[str, str]]] = {}
    for line in text.splitlines():
        match = re.search(r"\buses: (\S+)@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)$", line)
        if "uses:" in line:
            assert match, line
            used.setdefault(match[1], set()).add((match[2], match[3]))
    assert used == {name: {pin} for name, pin in PINNED.items()}, used

    # every checkout keeps no credentials and takes the history and tags that git-cliff and
    # hatch-vcs read
    for name in ("version", "build", "announce"):
        checkouts = [
            s for s in jobs[name]["steps"] if s.get("uses", "").startswith("actions/checkout@")
        ]
        assert len(checkouts) == 1, name
        assert checkouts[0]["with"]["persist-credentials"] is False, name
        assert checkouts[0]["with"]["fetch-depth"] == 0, name
    assert not any("checkout" in s.get("uses", "") for s in tag["steps"])
    for name in ("build", "announce"):  # the tag, which hatch-vcs reads the version from
        checkout = next(s for s in jobs[name]["steps"] if "checkout" in s.get("uses", ""))
        assert checkout["with"]["ref"] == "refs/tags/${{ needs.version.outputs.version }}"

    # the version is git-cliff's, from the locked group alone; the scripts take their input
    # through env, never interpolated
    for job in jobs.values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step
    cliff = step_script(data, "version", "cliff")
    assert "uv run --locked --only-group release git-cliff" in cliff
    assert next(s for s in version["steps"] if s.get("id") == "cliff")["env"] == {
        "BASE": ".",
        "CONFIG": "cliff.toml",
    }
    assert "make tools" not in text

    # build: uv by the Makefile's own target for it alone, then the sdist and the wheel, then
    # their names against the tag, then the artifact, which goes to publish by name
    each = build["steps"]
    scripts = [step.get("run", "") for step in each]
    tool = next(i for i, run in enumerate(scripts) if "make .tools/uv" in run)
    built = next(i for i, run in enumerate(scripts) if re.search(r"\buv build\b", run))
    names = next(i for i, step in enumerate(each) if step.get("id") == "names")
    uploaded = next(i for i, s in enumerate(each) if s.get("uses", "").startswith("actions/upload"))
    assert tool < built < names < uploaded
    assert each[names]["env"] == {"TAG": "${{ needs.version.outputs.version }}"}
    upload = each[uploaded]
    download = next(s for s in publish["steps"] if s.get("uses", "").startswith("actions/down"))
    assert upload["with"]["name"] == download["with"]["name"]
    assert upload["with"]["path"] == download["with"]["path"]
    assert upload["with"]["if-no-files-found"] == "error"
    assert download["with"]["path"].rstrip("/") == "dist"

    # tag: the tag on the pushed commit, through the API
    tag_step = tag["steps"][0]
    assert tag_step["env"]["SHA"] == "${{ github.sha }}"
    assert "git/refs" in tag_step["run"]

    # announce: the GitHub Release of the tag, with git-cliff's text, after publish
    notes = "\n".join(step.get("run", "") for step in announce["steps"])
    assert "gh release create" in notes and "git-cliff" in notes

    # the pull request's candidate is among the jobs `ci` waits for
    ci = load("ci")[1]["jobs"]
    assert "candidate" in ci
    assert "candidate" in as_list(ci["ci"]["needs"])
    candidate = ci["candidate"]
    assert candidate["permissions"] == {"contents": "read"}
    assert next(s for s in candidate["steps"] if s.get("id") == "cliff")["env"] == {
        "BASE": "${{ github.workspace }}/base",
        "CONFIG": "cliff.toml",
        "TITLE": "${{ github.event.pull_request.title }}",
    }
