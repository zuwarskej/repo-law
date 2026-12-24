"""The copier template, rendered from a clone of HEAD that the test tags: no tag exists before a
release, and copier reads a repository's commits, never its working tree."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from copier import run_copy

from repo_law import pr_rule
from support import ROOT, docs, git, hermetic

TAG = "v1.0.0"
LAW = "zuwarskej/repo-law"
SEEDS = ["AGENTS.md", "CLAUDE.md", "README.md", "docs/architecture/map.md"]
PULL_REQUEST = ("scan", "body", "docs")
# the Merge Confidence badges, which the hosted app adds to a repository's own `extends`: only a
# list on the top level of its config reaches them, and it replaces the one a preset brings
BADGES = ["mergeConfidence:age-confidence-badges", "mergeConfidence:all-badges"]


@pytest.fixture(scope="module")
def law(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, str]]:
    """A clone of HEAD tagged TAG, and the sha of that commit; the clone takes no tag of this
    repository, so a release tag that already exists neither clashes with TAG nor is rendered."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        hermetic(monkeypatch, tmp_path_factory.mktemp("git"))
        clone = tmp_path_factory.mktemp("law") / "repo-law"
        git(ROOT, "clone", "--quiet", "--no-local", "--no-tags", str(ROOT), str(clone))
        git(clone, "tag", TAG)
        yield clone, git(clone, "rev-parse", "HEAD").strip()


def render(law: tuple[Path, str], out: Path) -> Path:
    run_copy(
        str(law[0]),
        out,
        data={"name": "demo"},
        vcs_ref=TAG,
        defaults=True,
        overwrite=True,
        quiet=True,
    )
    return out


def workflow(out: Path) -> tuple[str, dict[Any, Any]]:
    text = (out / ".github" / "workflows" / "law.yml").read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def test_the_template_pins_its_own_commit(tmp_path, law, hermetic_git):
    out = render(law, tmp_path / "out")
    text, data = workflow(out)

    for name in ("scan", "body", "docs", "links"):
        line = f"uses: {LAW}/.github/workflows/{name}.yml@{law[1]} # {TAG}"
        assert line in text, text
    assert "{%" not in text and "${{" in text

    on = data["on"] if "on" in data else data[True]
    assert on["pull_request"] == {"types": ["opened", "edited", "reopened", "synchronize"]}
    assert on["schedule"] and all(entry["cron"] for entry in on["schedule"])

    # every pull-request job runs on every action, `edited` included; links only on schedule
    jobs = data["jobs"]
    for name in PULL_REQUEST:
        assert jobs[name]["if"] == "github.event_name == 'pull_request'", name
        assert "edited" not in json.dumps(jobs[name])
        assert jobs[name]["permissions"] == {"contents": "read"}
    assert jobs["links"]["if"] == "github.event_name == 'schedule'"
    assert jobs["links"]["permissions"] == {"contents": "read", "issues": "write"}
    assert data["permissions"] == {}


def preset() -> dict[str, Any]:
    config: dict[str, Any] = json.loads((ROOT / "default.json").read_text(encoding="utf-8"))
    return config


def test_renovate_keeps_the_pins_of_repo_law_itself():
    # repo-law's own renovate.json is the law's preset from its own main, and one rule: an action
    # of the workflows a consumer runs is a fix, so its bump releases the law, as AGENTS.md types
    # such a change; the docs tools, which a consumer runs through `make docs`, are dependencies,
    # a fix by config:recommended's convention, and the Python tools of development a chore
    own = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))

    assert own["extends"] == [f"local>{LAW}"]
    assert own["ignorePresets"] == BADGES
    assert [
        (rule["matchManagers"], rule["semanticCommitType"]) for rule in own["packageRules"]
    ] == [(["github-actions"], "fix")]
    assert set(package["dependencies"]) == {"@ls-lint/ls-lint", "markdownlint-cli2"}
    assert "devDependencies" not in package


def test_the_body_of_a_renovate_pull_request_is_its_table():
    # the PR rule refuses a body line wider than its WIDTH: the header, the release notes, the
    # controls and the footer go, and the table holds the package without a link and the change
    config = preset()

    assert config["prBodyTemplate"] == "{{{table}}}{{{warnings}}}"
    assert config["prBodyColumns"] == ["Package", "Change"]
    # a list here would not reach the badges, and a repository's own replaces it
    assert "ignorePresets" not in config
    assert "](" not in config["prBodyDefinitions"]["Package"]
    assert "Linked" not in config["prBodyDefinitions"]["Package"]


def test_an_update_waits_and_a_major_asks():
    config = preset()

    assert config["minimumReleaseAge"] == "3 days"
    assert config["major"] == {"dependencyDashboardApproval": True}
    assert "schedule:weekly" in config["extends"]
    automerge = [
        rule
        for rule in config["packageRules"]
        if rule.get("automerge") is True and "matchPackageNames" not in rule
    ]
    assert [rule["matchUpdateTypes"] for rule in automerge] == [["minor", "patch", "digest"]]
    # a package before 1.0.0 may break on any release: it never merges itself
    assert [rule["matchCurrentVersion"] for rule in automerge] == ["!/^0/"]


def test_renovate_leaves_the_law_pin_to_copier(tmp_path, law, hermetic_git):
    out = render(law, tmp_path / "out")
    renovate = json.loads((out / "renovate.json").read_text(encoding="utf-8"))

    # the repository extends the preset by the tag copier wrote, and holds of its own only the
    # badges it ignores
    assert {key: value for key, value in renovate.items() if key != "$schema"} == {
        "extends": [f"github>{LAW}#{TAG}"],
        "ignorePresets": BADGES,
    }
    config = preset()
    assert {"config:recommended", "helpers:pinGitHubActionDigests"} <= set(config["extends"])
    assert "enabledManagers" not in config
    off = [rule for rule in config["packageRules"] if rule.get("enabled") is False]
    assert off == [
        {
            "description": off[0]["description"],
            "matchManagers": ["github-actions", "renovate-config"],
            "matchPackageNames": [LAW],
            "enabled": False,
        }
    ]
    # the package and the template move in one pull request where a repository holds both, on
    # the day of the release; the owner merges a minor or a major, and a patch merges itself
    law = ["repo-law", "https://github.com/zuwarskej/repo-law.git"]
    patch = [rule for rule in config["packageRules"] if rule.get("matchPackageNames") == law]
    assert [(rule.get("matchUpdateTypes"), rule["automerge"]) for rule in patch] == [
        (None, False),
        (["patch"], True),
    ]
    group = [rule for rule in config["packageRules"] if "groupName" in rule]
    assert group == [
        {
            "description": group[0]["description"],
            "matchPackageNames": ["repo-law", "https://github.com/zuwarskej/repo-law.git"],
            "groupName": "repo-law",
            "minimumReleaseAge": "0 days",
            "automerge": False,
        }
    ]


def test_the_pull_request_template_is_a_body_the_rule_passes(tmp_path, law, hermetic_git):
    # the description a squash lands on main starts from the template: no HTML comment, which
    # GitHub hides on the page and the squash keeps, and nothing the PR rule refuses
    out = render(law, tmp_path / "out")
    text = (out / ".github" / "pull_request_template.md").read_bytes()

    assert b"<!--" not in text
    assert [line.split(b":")[0] for line in text.splitlines() if line] == [
        b"Problem",
        b"Change",
        b"Why",
    ]
    assert pr_rule.body_findings(text) == []
    # the law's docs pass it where a consumer holds it, at .github/ of its root
    done = docs(out, [".github/pull_request_template.md"])
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_template_has_no_tasks_and_skips_its_seeds(tmp_path, law, hermetic_git):
    conf = yaml.safe_load((ROOT / "copier.yml").read_text(encoding="utf-8"))
    assert "_tasks" not in conf
    assert "_migrations" not in conf
    assert sorted(conf["_skip_if_exists"]) == sorted(SEEDS)
    assert conf["_subdirectory"] == "template"

    out = render(law, tmp_path / "out")
    assert (out / "AGENTS.md").read_text().startswith("# demo\n")
    for seed in SEEDS:
        (out / seed).write_text("edited by the repository\n")
    laid = out / ".github" / "workflows" / "law.yml"
    original = laid.read_text()
    laid.write_text("edited by the repository\n")

    render(law, out)

    for seed in SEEDS:
        assert (out / seed).read_text() == "edited by the repository\n", seed
    assert laid.read_text() == original
