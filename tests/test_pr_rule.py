"""`repo_law.pr_rule`, the rule of a pull request's title and body, and the job `body` of the
reusable workflow `body.yml` that runs it and gitleaks in CI. The cases of the old bash suite of
the PR body are kept word for word as docstrings; the token shapes are gitleaks'.

The rule runs as CI runs it, `python3 -I` on the file, and the job's steps are read from the
workflow without a YAML library: a step by its `name:` line, its script by the indentation of its
`run: |` block, run with bash and the event's values in its environment, from a directory where
`law` is this repository, as the job checks repo-law out.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from repo_law import pr_rule

RULE = Path(pr_rule.__file__)
ROOT = RULE.parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "body.yml"
RULE_STEP = "the title and the description follow the PR rule"
LEAK_STEP = "the description holds no token shape (gitleaks)"
GITLEAKS_SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
CLEAN = "".join(f"line {n} of a short and wrapped description\n" for n in range(10))


def rule(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(RULE), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env=env,
    )


def body(tmp_path: Path, data: str | bytes, name: str = "body.md") -> str:
    path = tmp_path / name
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return str(path)


def wide(n: int) -> str:
    """One line of n bytes with a space in it."""
    return "a " + "b" * (n - 2)


# ---- the body ------------------------------------------------------------------------------


def test_a_clean_body_passes(tmp_path):
    """a clean body of ten lines passes"""
    done = rule("--body", body(tmp_path, CLEAN))

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_in_a_run_a_clean_body_still_passes(tmp_path):
    """under DELEGATE_RUN=1 a clean body still passes: the throwaway scan is no gate of a run

    The scan is gone from the rule: nothing in it reads DELEGATE_RUN, and the body passes there
    as anywhere."""
    env = {**os.environ, "DELEGATE_RUN": "1"}

    assert rule("--body", body(tmp_path, CLEAN), env=env).returncode == 0


def test_a_line_is_measured_in_bytes(tmp_path):
    """a line is measured in bytes, at 100"""
    done = rule("--body", body(tmp_path, f"first\n{wide(101)}\nlast\n"))
    assert (done.returncode, done.stdout) == (1, "body.md:2  [width]\n")

    assert rule("--body", body(tmp_path, f"first\n{wide(100)}\nlast\n")).returncode == 0

    # 99 characters holding an em dash are 101 bytes
    done = rule("--body", body(tmp_path, "a \u2014" + "w" * 96 + "\n"))
    assert (done.returncode, done.stdout) == (1, "body.md:1  [width]\n")

    # a carriage return, as the web editor stores it, is not counted
    assert rule("--body", body(tmp_path, wide(100) + "\r\n")).returncode == 0


def test_ai_attribution_is_a_finding(tmp_path):
    """a line that starts with a form of AI attribution is a finding, in any case"""
    for line in (
        "Co-authored-by: someone <someone@example.com>",
        "co-AUTHORED-by: someone",
        "Claude-Session: abc",
        "Generated with [Claude Code]",
        "\U0001f916 Generated with [Claude Code](https://example.com)",
    ):
        done = rule("--body", body(tmp_path, f"first\n\n{line}\n"))
        assert (done.returncode, done.stdout) == (1, "body.md:3  [attribution]\n"), line

    # the words inside a sentence are not attribution
    sentence = "a line that names co-authored-by: in it\n"
    assert rule("--body", body(tmp_path, sentence)).returncode == 0


def test_one_word_cannot_be_wrapped(tmp_path):
    """one word cannot be wrapped, with or without a list marker"""
    for text in ("w" * 120, "- " + "w" * 120, "* " + "w" * 120, "   " + "w" * 120):
        assert rule("--body", body(tmp_path, text + "\n")).returncode == 0, text

    done = rule("--body", body(tmp_path, "- " + wide(120) + "\n"))
    assert (done.returncode, done.stdout) == (1, "body.md:1  [width]\n")


def test_a_body_over_the_size_is_a_finding(tmp_path):
    """a body over 4000 bytes is a size finding"""
    done = rule("--body", body(tmp_path, f"{wide(70)}\n" * 60))

    assert (done.returncode, done.stdout) == (1, "body.md  [size]\n")


def test_a_host_path_is_a_finding_by_address(tmp_path):
    text = "one\nthe log is under /Users/someone/x\nthree /var/folders/ab\n"

    done = rule("--body", body(tmp_path, text))

    assert (done.returncode, done.stdout) == (1, "body.md:2  [host-path]\nbody.md:3  [host-path]\n")
    assert "someone" not in done.stdout + done.stderr


def test_an_empty_body_passes(tmp_path):
    """an empty body passes"""
    for text in ("", "  \n\n"):
        assert rule("--body", body(tmp_path, text)).returncode == 0


def test_no_argument_is_a_usage_error():
    """no argument is a usage error"""
    done = rule()

    assert done.returncode == 64
    assert "usage: pr-rule.py" in done.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["--number", "7"],
        ["--title", "fix: x", "--number", "seven"],
        ["--title", "fix: x", "--title", "fix: y"],
        ["--title"],
        ["--colour", "x"],
        ["--body", "/nonexistent/body.md"],
    ],
)
def test_a_usage_error_is_exit_64(args):
    assert rule(*args).returncode == 64


# ---- the title -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "number", "found"),
    [
        ("feat(ws): the hooks move", "270", ""),
        ("fix!: a breaking fix", None, ""),
        ("refactor(a-b.c): x", "1", ""),
        ("the hooks move", "270", "title  [grammar]\n"),
        ("feat:no space", None, "title  [grammar]\n"),
        ("feat(): empty scope", None, "title  [grammar]\n"),
        ("feat: two\nlines", None, "title  [grammar]\n"),
        ("", None, "title  [grammar]\n"),
        # 66 bytes: with " (#7)" 71 fit, with four digits assumed 74 do not
        ("feat: " + "x" * 60, "7", ""),
        ("feat: " + "x" * 60, None, "title  [length]\n"),
        ("feat: " + "x" * 59 + "\u2014", "7", "title  [length]\n"),
    ],
)
def test_a_title_is_a_conventional_commit_that_fits_on_main(title, number, found):
    args = ["--title", title, *(("--number", number) if number else ())]

    done = rule(*args)

    assert done.stdout == found
    assert done.returncode == (1 if found else 0)


def test_the_equals_spelling_is_read():
    assert rule("--title=fix: ok", "--number=12").returncode == 0
    assert rule("--title=no grammar").stdout == "title  [grammar]\n"


# ---- the job `body` ------------------------------------------------------------------------


def steps(text: str) -> dict[str, str]:
    """The `run: |` script of each step of the workflow, by the step's name: the lines after
    `run: |` indented deeper than the key, their common indentation removed."""
    found: dict[str, str] = {}
    name = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        named = re.match(r"\s*- name: (.+)$", line)
        if named:
            name = named.group(1).strip()
            continue
        block = re.match(r"(\s*)run: \|$", line)
        if block and name is not None:
            key = len(block.group(1))
            script = []
            for after in lines[i + 1 :]:
                if after.strip() and len(after) - len(after.lstrip()) <= key:
                    break
                script.append(after)
            indent = min(len(s) - len(s.lstrip()) for s in script if s.strip())
            found[name] = "\n".join(s[indent:] for s in script).strip("\n") + "\n"
    return found


def literal_env(text: str, name: str) -> dict[str, str]:
    """The values of the step's `env:` that are written out, not taken from the event."""
    found: dict[str, str] = {}
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    for line in lines[start + 1 :]:
        if line.lstrip().startswith(("- name:", "run:")):
            break
        pair = re.match(r"\s+([A-Z0-9_]+): (.+)$", line)
        if pair and "${{" not in pair.group(2):
            found[pair.group(1)] = pair.group(2).strip()
    return found


def run_step(name: str, tmp_path: Path, path: str | None = None, **env: str):
    """The step's script as the runner runs it, `bash -e`, in a workspace where `law` is this
    repository, with its written-out env and the event's values in its environment; `path`
    replaces PATH."""
    text = WORKFLOW.read_text()
    script = tmp_path / "step.sh"
    script.write_text(steps(text)[name])
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    if not (workspace / "law").exists():
        (workspace / "law").symlink_to(ROOT)
    given = {"PATH": path or os.environ["PATH"], "RUNNER_TEMP": str(tmp_path)}
    given.update({**literal_env(text, name), **env})
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=workspace,
        env=given,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("title", "number", "ok"),
    [
        ("refactor(ws): the hooks and the PR rule move into Python", "270", True),
        ("the hooks and the PR rule move into Python", "270", False),
        # 14 bytes and 51, with " (#270)", are 72; one more is 73
        ("refactor(ws): " + "x" * 51, "270", True),
        ("refactor(ws): " + "x" * 52, "270", False),
    ],
)
def test_the_workflow_refuses_a_bad_title(tmp_path, title, number, ok):
    done = run_step(RULE_STEP, tmp_path, TITLE=title, NUMBER=number, BODY=CLEAN)

    assert (done.returncode == 0) is ok, done.stdout + done.stderr

    text = WORKFLOW.read_text()
    assert "v8.30.1" in steps(text)[LEAK_STEP] or "v8.30.1" in text
    assert "/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz" in text
    assert f"GITLEAKS_SHA256: {GITLEAKS_SHA256}" in text
    assert 'gitleaks" stdin --no-banner --redact' in steps(text)[LEAK_STEP]
    for name, script in steps(text).items():
        assert "${{" not in script, name
    assert "python3 -I law/src/repo_law/pr_rule.py " in steps(text)[RULE_STEP]
    assert "pull_request_target" not in text
    assert "on:\n  workflow_call:" in text
    assert "persist-credentials: false" in text
    assert re.search(r"(?m)^permissions:\n  contents: read$", text)
    assert re.search(r"(?m)^jobs:\n  body:$", text)


def leak_tools(tmp_path: Path, code: int, sha_ok: bool = True) -> str:
    """A PATH where curl writes the archive, sha256sum checks it as `sha_ok` says, tar unpacks a
    stub gitleaks that keeps its arguments and its stdin and exits `code`; then the system's."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    seen = tmp_path / "seen"
    stubs = {
        "curl": 'while [ "$#" -gt 1 ]; do [ "$1" = -o ] && : > "$2"; shift; done\n',
        "sha256sum": f'cat > "{tmp_path}/sums"\nexit {0 if sha_ok else 1}\n',
        "tar": (
            'while [ "$#" -gt 0 ]; do [ "$1" = -C ] && d="$2"; shift; done\n'
            f'printf \'#!/bin/sh\\necho "$*" > "{seen}.argv"\\ncat > "{seen}"\\nexit {code}\\n\''
            ' > "$d/gitleaks"\nchmod +x "$d/gitleaks"\n'
        ),
    }
    for name, text in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{text}")
        (bin_dir / name).chmod(0o755)
    return f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"


def test_the_gitleaks_step_reads_the_body_and_checks_the_archive(tmp_path):
    token = "ghp_" + "Ab3" * 12  # built at run time: written out whole, this file would be one

    done = run_step(LEAK_STEP, tmp_path, leak_tools(tmp_path, 0), BODY=f"x {token}")

    assert done.returncode == 0, done.stderr
    assert (tmp_path / "seen").read_text() == f"x {token}"
    assert (tmp_path / "seen.argv").read_text().split() == [
        "stdin",
        "--no-banner",
        "--redact",
        "--config",
        "law/src/repo_law/gitleaks.toml",
    ]
    assert (tmp_path / "sums").read_text().startswith(f"{GITLEAKS_SHA256}  ")


def test_a_token_shape_is_reported_by_address(tmp_path):
    """a token shape is reported by address, with the scan rule, never by content

    The scanner is gitleaks now, and its rule's name is the finding: `body.md  [gitleaks]`, never
    what gitleaks printed."""
    token = "ghp_" + "Ab3" * 12

    done = run_step(LEAK_STEP, tmp_path, leak_tools(tmp_path, 1), BODY=f"one\nthe token {token}\n")

    assert done.returncode == 1
    assert done.stdout == "body.md  [gitleaks]\n"
    assert token not in done.stdout + done.stderr


def test_a_scan_that_cannot_run_is_no_pass(tmp_path):
    """a scan that cannot run is exit 2, not a pass"""
    done = run_step(LEAK_STEP, tmp_path, leak_tools(tmp_path, 3), BODY=CLEAN)
    assert done.returncode == 2
    assert "gitleaks did not run (exit 3)" in done.stderr

    # an archive whose checksum is not the pinned one is never run
    (tmp_path / "seen").unlink(missing_ok=True)
    done = run_step(LEAK_STEP, tmp_path, leak_tools(tmp_path, 0, sha_ok=False), BODY=CLEAN)
    assert done.returncode != 0
    assert not (tmp_path / "seen").exists()


def test_a_type_outside_the_contract_is_refused():
    for title in ("fet: x", "revert: x", "perf: x", "Feat: x", "wip: x"):
        assert rule("--title", title).stdout == "title  [grammar]\n", title
    for kind in pr_rule.TYPES:
        for title in (f"{kind}: x", f"{kind}(s): x", f"{kind}!: x", f"{kind}(s)!: x"):
            assert pr_rule.conventional(title), title


def test_each_type_of_the_rule_has_its_parser_in_cliff():
    import tomllib

    parsers = tomllib.loads((ROOT / "cliff.toml").read_text())["git"]["commit_parsers"]
    for kind in pr_rule.TYPES:
        hits = [p for p in parsers if re.search(p["message"], f"{kind}: x")]
        assert len(hits) == 1, kind
    for parser in parsers:
        assert any(re.search(parser["message"], f"{k}: x") for k in pr_rule.TYPES), parser
