"""`repo_law.adr_guard`, run as CI runs it, `python3` on the file, on real git repositories against
a base.

Hermetic: git reads one global file made here. The guard compares the working tree with the
base, so each test commits a base, tags it, then edits the tree.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from repo_law import adr_guard

GUARD = Path(adr_guard.__file__)

DATE_FORM = "# ADR 0001 — One\n\nDate: 2026-12-01 · Status: {status}\n\n## Context\n\nWe do X.\n"
PLAIN_FORM = "# One\n\nStatus: {status}\n\n## Context\n\nWe do X.\n"
BOLD_FORM = "# One\n\n**Status:** {status}\n\n## Context\n\nWe do X.\n"
FRONT_FORM = (
    "---\nstatus: {status}\ndate: 2026-12-01\n---\n\n# One\n\n"
    "## Context and Problem Statement\n\nWe do X.\n"
)
FORMS = {"date": DATE_FORM, "plain": PLAIN_FORM, "bold": BOLD_FORM, "front": FRONT_FORM}

OLD = "docs/adr/0001-one.md"
NEW = "docs/adr/0002-two.md"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        check=True,
        text=True,
        stdin=subprocess.DEVNULL,
    ).stdout


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, rel: str, text: str) -> None:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def read(self, rel: str) -> str:
        return (self.path / rel).read_text(encoding="utf-8")

    def base(self) -> None:
        git(self.path, "add", "-A")
        git(self.path, "commit", "--quiet", "--allow-empty", "-m", "base")
        git(self.path, "tag", "base")

    def guard(self, base: str = "base") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(GUARD), base],
            cwd=self.path,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Repo:
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[init]\n\tdefaultBranch = main\n[user]\n\tname = t\n\temail = t@example.invalid\n"
        "[commit]\n\tgpgsign = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "--quiet")
    return Repo(path)


def assert_clean(result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == ""


def assert_reported(result: subprocess.CompletedProcess[str], *needles: str) -> None:
    assert result.returncode == 1, result.stdout + result.stderr
    for needle in needles:
        assert needle in result.stdout, result.stdout


# ── the body of an accepted ADR ──


@pytest.mark.parametrize("form", sorted(FORMS))
def test_a_body_edit_of_an_accepted_adr_is_reported(repo, form):
    repo.write(OLD, FORMS[form].format(status="accepted"))
    repo.base()
    repo.write(OLD, repo.read(OLD).replace("We do X.", "We do Y."))

    assert_reported(repo.guard(), OLD, "accepted")


@pytest.mark.parametrize("form", sorted(FORMS))
def test_a_status_change_is_not_reported(repo, form):
    repo.write(OLD, FORMS[form].format(status="accepted"))
    repo.base()
    repo.write(OLD, FORMS[form].format(status="withdrawn"))

    assert_clean(repo.guard())


def test_a_body_edit_of_an_adr_that_is_not_accepted_is_not_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="withdrawn"))
    repo.base()
    repo.write(OLD, repo.read(OLD).replace("We do X.", "We do Y."))

    assert_clean(repo.guard())


def test_removing_an_accepted_adr_is_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    (repo.path / OLD).unlink()

    assert_reported(repo.guard(), OLD)


def test_a_new_adr_is_not_a_body_edit(repo):
    repo.base()
    repo.write(OLD, DATE_FORM.format(status="accepted"))

    assert_clean(repo.guard())


# ── Amended by ──


def amended(line: str) -> str:
    return DATE_FORM.format(status="accepted").replace(
        "Status: accepted\n\n", f"Status: accepted\n\n{line}\n\n"
    )


def test_an_amended_by_line_naming_an_existing_adr_is_not_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.write(OLD, amended("Amended by ADR 0002: the queue's address."))

    assert_clean(repo.guard())


def test_a_wrapped_amended_by_line_is_not_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.base()
    repo.write(
        OLD, amended("Amended by ADR 0002: the queue's address is the registry's\nbacklog field.")
    )

    assert_clean(repo.guard())


def test_an_amendment_names_an_accepted_adr(repo):
    two = DATE_FORM.replace("0001 — One", "0002 — Two")
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(NEW, two.format(status="proposed"))
    repo.base()

    # a draft does not amend an accepted decision
    repo.write(OLD, amended("Amended by ADR 0002: the queue's address."))
    result = repo.guard()
    assert_reported(result, OLD, "0002", "proposed")
    assert result.stdout.count("\n") == 2, result.stdout

    # the pull request that accepts 0002 may add the line
    repo.write(NEW, two.format(status="accepted"))
    assert_clean(repo.guard())

    # an ADR that does not exist is still a finding
    repo.write(OLD, amended("Amended by ADR 0009: something."))
    assert_reported(repo.guard(), OLD, "0009")


def test_an_amended_by_line_naming_a_missing_adr_is_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, amended("Amended by ADR 0009: something."))

    assert_reported(repo.guard(), OLD, "0009")


def test_an_amended_by_line_below_the_header_is_a_body_edit(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.base()
    repo.write(OLD, repo.read(OLD) + "\nAmended by ADR 0002: late.\n")

    assert_reported(repo.guard(), OLD)


def test_editing_an_existing_amended_by_line_is_reported(repo):
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.write(OLD, amended("Amended by ADR 0002: the queue."))
    repo.base()
    repo.write(OLD, amended("Amended by ADR 0002: the queue and more."))

    assert_reported(repo.guard(), OLD)


# ── supersedes, both sides ──


def two(status: str = "accepted", supersedes: str = "", front: str = "") -> str:
    """ADR 0002: the supersede on the new side as a line, inside the Date line, or in front
    matter."""
    if front:
        return (
            f"---\nstatus: {status}\n{front}\n---\n\n# Two\n\n"
            "## Context and Problem Statement\n\nWe do Y.\n"
        )
    tail = f" · Supersedes: {supersedes}" if supersedes else ""
    return f"# ADR 0002 — Two\n\nDate: 2026-12-02 · Status: {status}{tail}\n\n## Context\n\nY.\n"


def test_a_supersede_missing_on_the_old_side_is_reported_line_form(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(NEW, two(supersedes="0001"))

    assert_reported(repo.guard(), OLD, NEW)


def test_a_supersede_missing_on_the_old_side_is_reported_front_matter_form(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(NEW, two(front="supersedes: ADR-0001"))

    assert_reported(repo.guard(), OLD, NEW)


def test_a_supersede_missing_on_the_new_side_is_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(NEW, two())
    repo.base()
    repo.write(OLD, DATE_FORM.format(status="superseded by 0002"))

    assert_reported(repo.guard(), OLD, NEW)


def test_a_supersede_naming_a_missing_adr_is_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, DATE_FORM.format(status="superseded by 0007"))

    assert_reported(repo.guard(), OLD, "0007")


@pytest.mark.parametrize(
    "new",
    [
        two(supersedes="0001"),
        "# ADR 0002 — Two\n\nDate: 2026-12-02 · Status: accepted\n\nSupersedes: 0001\n\n"
        "## Context\n\nY.\n",
        two(front="supersedes: ADR-0001"),
        two(front="supersedes:\n  - ADR 0001"),
    ],
    ids=["date-line", "own-line", "front-matter", "front-matter-list"],
)
def test_a_supersede_recorded_on_both_sides_is_not_reported(repo, new):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, DATE_FORM.format(status="superseded by 0002"))
    repo.write(NEW, new)

    assert_clean(repo.guard())


@pytest.mark.parametrize("ref", ["ADR-0002", "ADR 0002", "0002"])
def test_each_reference_form_is_read(repo, ref):
    repo.write(OLD, FRONT_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, FRONT_FORM.format(status=f'"superseded by {ref}"'))
    repo.write(NEW, two(supersedes=ref.replace("0002", "0001")))

    assert_clean(repo.guard())


@pytest.mark.parametrize("ref", ["ADR-0003", "ADR 0003", "0003"])
def test_each_reference_form_names_its_number(repo, ref):
    repo.write(OLD, FRONT_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, FRONT_FORM.format(status=f'"superseded by {ref}"'))
    repo.write(NEW, two(supersedes="0001"))

    assert_reported(repo.guard(), OLD, "0003")


@pytest.mark.parametrize(
    ("old_ref", "new_ref"),
    [
        ("ADR-002", "ADR-001"),
        ("ADR 002", "ADR 001"),
        ("002", "001"),
        ("ADR-0002", "ADR-001"),
        ("ADR-002", "ADR 0001"),
    ],
    ids=["dash-three", "space-three", "bare-three", "four-and-three", "three-and-four"],
)
def test_a_supersede_written_with_three_digits_resolves_by_value(repo, old_ref, new_ref):
    repo.write(OLD, FRONT_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, FRONT_FORM.format(status=f'"superseded by {old_ref}"'))
    repo.write(NEW, two(supersedes=new_ref))

    assert_clean(repo.guard())


def test_a_supersede_written_with_three_digits_names_its_number(repo):
    repo.write(OLD, FRONT_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, FRONT_FORM.format(status='"superseded by ADR-003"'))
    repo.write(NEW, two(supersedes="ADR-001"))

    assert_reported(repo.guard(), OLD, "0003")


def test_a_supersede_key_with_three_digits_on_the_new_side_is_read(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(NEW, two(front="supersedes: ADR-001"))

    assert_reported(repo.guard(), OLD, NEW)


@pytest.mark.parametrize(
    "line",
    [
        "Amended by ADR-002: the queue.",
        "Amended by ADR 002: the queue.",
        "Amended by 002: the queue.",
        "Amended by ADR-0002: the queue.",
    ],
    ids=["dash-three", "space-three", "bare-three", "dash-four"],
)
def test_an_amended_by_line_with_three_or_four_digits_names_the_adr(repo, line):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.base()
    repo.write(OLD, amended(line))

    assert_clean(repo.guard())


def test_an_amended_by_line_with_three_digits_naming_a_missing_adr_is_reported(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, amended("Amended by ADR-009: something."))

    assert_reported(repo.guard(), OLD, "0009")


def test_an_amended_by_line_rewritten_from_three_to_four_digits_is_reported(repo):
    repo.write(NEW, DATE_FORM.format(status="accepted").replace("0001 — One", "0002 — Two"))
    repo.write(OLD, amended("Amended by ADR-002: the queue."))
    repo.base()
    repo.write(OLD, amended("Amended by ADR 0002: the queue."))

    assert_reported(repo.guard(), OLD)


# ── statuses ──


@pytest.mark.parametrize(
    "status",
    ["proposed", "rejected", "accepted", "deprecated", "withdrawn"],
)
def test_each_status_is_accepted_on_a_new_adr(repo, status):
    repo.base()
    repo.write(OLD, FRONT_FORM.format(status=status))

    assert_clean(repo.guard())


def test_a_status_outside_the_set_is_reported_on_a_new_adr(repo):
    repo.base()
    repo.write(OLD, DATE_FORM.format(status="maybe"))

    assert_reported(repo.guard(), OLD, "maybe")


def test_a_new_adr_with_no_status_is_reported(repo):
    repo.base()
    repo.write(OLD, "# One\n\n## Context\n\nX.\n")

    assert_reported(repo.guard(), OLD, "no status")


# ── the rest ──


def test_the_template_is_skipped(repo):
    repo.write("docs/adr/0000-template.md", FRONT_FORM.format(status="accepted"))
    repo.base()
    repo.write("docs/adr/0000-template.md", FRONT_FORM.format(status="{whatever}") + "More.\n")

    assert_clean(repo.guard())


def test_a_base_that_is_not_a_commit_could_not_run(repo):
    repo.base()

    result = repo.guard("no-such-ref")

    assert result.returncode == 2
    assert "no-such-ref" in result.stdout + result.stderr


def test_a_committed_edit_is_read_like_an_uncommitted_one(repo):
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.base()
    repo.write(OLD, repo.read(OLD).replace("We do X.", "We do Y."))
    git(repo.path, "commit", "--quiet", "-am", "edit")

    assert_reported(repo.guard(), OLD)


# ── a supersede recorded after the newer ADR was accepted ──

THREE = "docs/adr/0003-three.md"
DATE_LINE = "Date: 2026-12-02 · Status: accepted"


def newer(front: str | None = "", line: str = "", date_line: str = DATE_LINE) -> str:
    """ADR 0002, accepted: with these front-matter lines, and these lines of its header."""
    top = f"---\nstatus: accepted\n{front}---\n\n" if front is not None else ""
    tail = f"{line}\n\n" if line else ""
    return f"{top}# ADR 0002 — Two\n\n{date_line}\n\n{tail}## Context\n\nWe do Y.\n"


def late(repo: Repo, before: str, after: str, superseded: tuple[str, ...] = (OLD,)) -> None:
    """A base that holds 0001, 0003 and `before` as 0002; the change writes `after` and sets
    each of `superseded` to "superseded by 0002"."""
    repo.write(OLD, DATE_FORM.format(status="accepted"))
    repo.write(THREE, DATE_FORM.format(status="accepted").replace("0001 — One", "0003 — Three"))
    repo.write(NEW, before)
    repo.base()
    repo.write(NEW, after)
    for path in superseded:
        repo.write(path, repo.read(path).replace("Status: accepted", "Status: superseded by 0002"))


@pytest.mark.parametrize(
    "front",
    ["supersedes: ADR-0001\n", "supersedes: 0001, ADR 0003\n"],
    ids=["one", "two"],
)
def test_a_late_supersede_key_in_front_matter_is_not_reported(repo, front):
    superseded = (OLD, THREE) if "0003" in front else (OLD,)
    late(repo, newer(), newer(front=front), superseded)

    assert_clean(repo.guard())


@pytest.mark.parametrize(
    "after",
    [
        newer(front=None, line="Supersedes: 0001"),
        newer(front=None, date_line=f"{DATE_LINE}\nSupersedes: ADR-001"),
        newer(front=None, line="**Supersedes:** ADR 0001 0003"),
        newer(line="Supersedes: 0001"),
    ],
    ids=["own-paragraph", "under-the-date", "bold-two", "beside-front-matter"],
)
def test_a_late_supersede_line_in_the_header_is_not_reported(repo, after):
    superseded = (OLD, THREE) if "0003" in after else (OLD,)
    before = newer() if after.startswith("---") else newer(front=None)
    late(repo, before, after, superseded)

    assert_clean(repo.guard())


@pytest.mark.parametrize(
    "after",
    [newer(front="supersedes: 0001\n"), newer(line="Supersedes: 0001")],
    ids=["front-matter", "own-line"],
)
def test_a_late_supersede_of_an_adr_not_superseded_by_it_is_reported(repo, after):
    late(repo, newer(), after, superseded=())

    assert_reported(repo.guard(), NEW, "body of an accepted ADR changed")


@pytest.mark.parametrize(
    "after",
    [
        newer(line="Supersedes:"),
        newer(line="Supersedes: the queue"),
        newer(line="Supersedes: 0001 (the queue)"),
        newer(line="Supersedes: 0001."),
        newer(line="Supersedes: 0001\nand its queue."),
        newer(line="Supersedes: 0001\n\nSupersedes: 0001"),
        newer(front="supersedes: 0001\n", line="Supersedes: 0001"),
        newer(front="supersedes: the queue of 0001\n"),
        newer(front="supersedes:\n  - 0001\n"),
        newer(front="supersedes: 0001\n  and its queue\n"),
        newer(front="supersedes: 0001\nsupersedes: 0001\n"),
        newer(date_line=f"{DATE_LINE} · Supersedes: 0001"),
        newer(line="Supersedes: 0001").replace("We do Y.", "We do Z."),
    ],
    ids=[
        "names-none",
        "words",
        "text-beside",
        "full-stop",
        "continuation",
        "two-lines",
        "key-and-line",
        "key-words",
        "key-list",
        "key-continuation",
        "two-keys",
        "date-segment",
        "another-edit",
    ],
)
def test_what_is_no_late_supersede_is_reported(repo, after):
    late(repo, newer(), after)

    assert_reported(repo.guard(), NEW, "body of an accepted ADR changed")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            newer(date_line=f"{DATE_LINE} · Supersedes: 0001"),
            newer(date_line=f"{DATE_LINE} · Supersedes: 0001", line="Supersedes: 0003"),
        ),
        (newer(front="supersedes: 0001\n"), newer(front="supersedes: 0001\nsupersedes: 0003\n")),
        (newer(front="supersedes: 0001\n"), newer(front="supersedes: 0003\n")),
        (newer(front="supersedes: 0001\n"), newer()),
        (newer(line="Supersedes: 0001"), newer(line="Supersedes: 0001, 0003")),
        (newer(line="Supersedes: 0001"), newer()),
        (
            newer(line="Supersedes: 0001"),
            newer(line="Supersedes: 0001\n\nAmended by ADR 0002: the queue.\nSupersedes: 0003"),
        ),
    ],
    ids=[
        "line-beside-a-segment",
        "second-key",
        "key-changed",
        "key-removed",
        "line-changed",
        "line-removed",
        "inside-an-amendment",
    ],
)
def test_a_late_supersede_never_touches_one_the_base_held(repo, before, after):
    late(repo, before, after, superseded=(OLD, THREE))

    assert_reported(repo.guard(), NEW, "body of an accepted ADR changed")


def test_a_status_beside_a_held_supersede_segment_is_no_late_supersede(repo):
    before = newer(date_line=f"{DATE_LINE} · Supersedes: 0001")
    late(repo, before, before.replace("Status: accepted ·", "Status: deprecated ·"))

    assert_clean(repo.guard())
