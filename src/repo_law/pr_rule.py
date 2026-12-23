"""pr-rule: hold a pull request's title and body to what lands on main.

Usage: python3 -I <repo-law>/src/repo_law/pr_rule.py [--title <title>] [--number <n>]
       [--body <file>]

At least one of --title and --body; --number only with --title. A squash merge takes the title as
the subject on main and appends " (#N)", and the body as the commit's body, so both are held to
what main must carry:

- the title: a Conventional Commit on one line, `<type>[(<scope>)][!]: <subject>` with <type> one of
  the nine of the contract (TYPES, lower case), and at most
  LIMIT bytes in UTF-8 with " (#<n>)" appended, four digits assumed when no number is given;
- the body: no line over 100 bytes, except one word after optional leading spaces and a list
  marker (- or * ), since a long URL cannot be wrapped, and a trailing carriage return (the web
  editor stores CRLF) not counted; at most 4000 bytes; no line that names a home or temporary
  directory of a host (/Users/, /home/, /private/var/, /var/folders/); no line that starts
  with a form of AI attribution — `Co-authored-by:` or `Claude-Session:`, compared without case,
  or `Generated with [Claude Code]` — since the contract allows no AI authorship. An empty body
  passes.

Token shapes are not read here: gitleaks reads the body, in CI's job `body` and wherever else a
pull request is held to this rule. Each finding is one line in the scan's form, never the text:

    title  [grammar]        not a Conventional Commit of the nine types on one line
    title  [length]         over LIMIT bytes with its suffix
    body.md:<line>  [width]
    body.md:<line>  [host-path]
    body.md:<line>  [attribution]
    body.md  [size]

Exit 0 nothing found, 1 findings, 2 the body could not be read, 64 usage. Standard library only:
CI's job `body` runs this one file from repo-law's checkout, and whatever else holds a pull
request to it imports this module or runs the file, so every place holds one rule.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LIMIT = 72  # the subject as it lands on main, " (#N)" included - the contract's number
WIDTH = 100  # a line of the body, in bytes: commitlint's body-max-line-length
SIZE = 4000  # the whole body, in bytes
FALLBACK_DIGITS = 4  # the width of a number nobody gave: strict, never lax
HOST_PATHS = (b"/Users/", b"/home/", b"/private/var/", b"/var/folders/")
ATTRIBUTION = (b"co-authored-by:", b"claude-session:")  # compared in lower case
GENERATED = (
    b"Generated with [Claude Code]",
    "\U0001f916 Generated with [Claude Code]".encode(),
)
TYPES = ("feat", "fix", "refactor", "chore", "docs", "test", "ci", "build", "style")
GRAMMAR = re.compile(r"(" + "|".join(TYPES) + r")(\([^()\s]+\))?!?: \S", re.ASCII)
USAGE = "usage: pr-rule.py [--title <title>] [--number <n>] [--body <file>]"


def conventional(subject: str) -> bool:
    """Is the subject a Conventional Commit on one line, of one of the nine TYPES."""
    if any(ord(c) < 32 or ord(c) == 127 for c in subject):
        return False
    return GRAMMAR.match(subject) is not None


def suffix(number: str | None) -> str:
    """What a squash appends to the title: " (#<n>)", four digits when the number is unknown."""
    return f" (#{number})" if number else f" (#{'0' * FALLBACK_DIGITS})"


def title_findings(title: str, number: str | None = None) -> list[str]:
    """The findings of a title: its grammar first, its length only when the grammar holds."""
    if not conventional(title):
        return ["title  [grammar]"]
    if len(title.encode()) + len(suffix(number).encode()) > LIMIT:
        return ["title  [length]"]
    return []


def _too_wide(line: bytes) -> bool:
    if line.endswith(b"\r"):
        line = line[:-1]
    if len(line) <= WIDTH:
        return False
    word = line.lstrip(b" ")
    if word.startswith((b"- ", b"* ")):
        word = word[2:]
    return b" " in word


def body_findings(body: bytes) -> list[str]:
    """The findings of a body, line by line, then its size; none for an empty one."""
    if not body.strip():
        return []
    lines = body.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    found: list[str] = []
    for number, line in enumerate(lines, start=1):
        if _too_wide(line):
            found.append(f"body.md:{number}  [width]")
        if any(path in line for path in HOST_PATHS):
            found.append(f"body.md:{number}  [host-path]")
        if line.lower().startswith(ATTRIBUTION) or line.startswith(GENERATED):
            found.append(f"body.md:{number}  [attribution]")
    if len(body) > SIZE:
        found.append("body.md  [size]")
    return found


def _arguments(argv: list[str]) -> dict[str, str] | None:
    """--title, --number and --body, each once, as `--flag value` or `--flag=value`."""
    given: dict[str, str] = {}
    rest = list(argv)
    while rest:
        word = rest.pop(0)
        name, equals, value = word.partition("=")
        if name not in ("--title", "--number", "--body") or name in given:
            return None
        if not equals:
            if not rest:
                return None
            value = rest.pop(0)
        given[name] = value
    if "--title" not in given and "--body" not in given:
        return None
    if "--number" in given and ("--title" not in given or not given["--number"].isdigit()):
        return None
    return given


def main(argv: list[str]) -> int:
    given = _arguments(argv[1:])
    if given is None:
        print(USAGE, file=sys.stderr)
        return 64
    found: list[str] = []
    if "--title" in given:
        found += title_findings(given["--title"], given.get("--number"))
    if "--body" in given:
        path = Path(given["--body"])
        if not path.is_file():
            print(f"pr-rule: {path} is not a file - {USAGE}", file=sys.stderr)
            return 64
        try:
            body = path.read_bytes()
        except OSError as error:
            print(f"pr-rule: the body could not be read ({error}) - not run", file=sys.stderr)
            return 2
        found += body_findings(body)
    for finding in found:
        print(finding)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
