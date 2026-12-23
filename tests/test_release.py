"""The package and its release: the wheel carries the scan config, and `release.yml` publishes
by trusted publishing. The wheel is built with uv, as the workflow builds it; the workflow is
read as YAML, where a bare `on` key loads as True, and its tag check runs with bash."""

import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import yaml

from support import ROOT

RELEASE = ROOT / ".github" / "workflows" / "release.yml"
PINNED = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2"),
    "actions/download-artifact": ("9000827ccba6bdab643e8b6fd33ac0654aef8333", "v8.0.2"),
    "pypa/gh-action-pypi-publish": ("7245906fb61fa33a13554f9d5fb856fe61758086", "v1.14.3"),
}


def test_the_wheel_carries_the_scan_config(tmp_path: Path) -> None:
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


def load() -> tuple[str, dict[Any, Any]]:
    text = RELEASE.read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def test_the_release_publishes_by_trusted_publishing(tmp_path: Path) -> None:
    text, data = load()

    # one trigger: a release published; nothing granted but what each job holds
    assert (data["on"] if "on" in data else data[True]) == {"release": {"types": ["published"]}}
    assert data["permissions"] == {}
    assert set(data["jobs"]) == {"build", "publish"}
    build, publish = data["jobs"]["build"], data["jobs"]["publish"]

    # build reads the code and holds no more; publish holds the OIDC token and nothing else
    assert build["permissions"] == {"contents": "read"}
    assert publish["permissions"] == {"id-token": "write"}
    assert publish["needs"] == "build"
    assert "environment" not in build
    environment = publish["environment"]
    assert (environment if isinstance(environment, str) else environment["name"]) == "pypi"

    # publish checks nothing out; build does, without keeping the credentials
    assert not any("checkout" in step.get("uses", "") for step in publish["steps"])
    checkouts = [s for s in build["steps"] if s.get("uses", "").startswith("actions/checkout@")]
    assert len(checkouts) == 1
    assert checkouts[0]["with"] == {"persist-credentials": False}

    # the actions, by full sha with the version as a comment, and no others
    used: dict[str, set[tuple[str, str]]] = {}
    for line in text.splitlines():
        match = re.search(r"\buses: (\S+)@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)$", line)
        if "uses:" in line:
            assert match, line
            used.setdefault(match[1], set()).add((match[2], match[3]))
    assert used == {name: {pin} for name, pin in PINNED.items()}, used
    steps = [*build["steps"], *publish["steps"]]
    assert all(step["uses"].split("@")[0] in PINNED for step in steps if "uses" in step), (
        "an action outside the pinned four"
    )

    # build: the tag is v plus the project's version, before anything is built; uv by the
    # Makefile's own target for it alone; the artifact goes to publish by name
    scripts = [step.get("run", "") for step in build["steps"]]
    check = next(i for i, run in enumerate(scripts) if "tag_name" in str(build["steps"][i]))
    tool = next(i for i, run in enumerate(scripts) if "make .tools/uv" in run)
    built = next(i for i, run in enumerate(scripts) if re.search(r"\buv build\b", run))
    assert check < built and tool < built
    assert build["steps"][check]["env"] == {"TAG": "${{ github.event.release.tag_name }}"}
    assert "${{" not in "\n".join(scripts)
    assert "make tools" not in "\n".join(scripts)
    upload = next(s for s in build["steps"] if s.get("uses", "").startswith("actions/upload-"))
    download = next(s for s in publish["steps"] if s.get("uses", "").startswith("actions/down"))
    assert upload["with"]["name"] == download["with"]["name"]
    assert upload["with"]["path"] == download["with"]["path"]
    assert upload["with"]["if-no-files-found"] == "error"
    assert download["with"]["path"].rstrip("/") == "dist"

    # the tag check, run with bash: a tag that is not v plus the version fails
    version = re.search(r'(?m)^version = "([^"]+)"$', (ROOT / "pyproject.toml").read_text())
    assert version
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text((ROOT / "pyproject.toml").read_text())
    script = tmp_path / "check.sh"
    script.write_text(scripts[check])

    def run_check(tag: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-e", str(script)],
            cwd=project,
            env={"PATH": "/usr/bin:/bin", "TAG": tag},
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=60,
        )

    assert run_check(f"v{version[1]}").returncode == 0
    for tag in (version[1], f"v{version[1]}.1", "v0.0.0", ""):
        assert run_check(tag).returncode != 0, tag
