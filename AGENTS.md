# repo-law

The shared law of a set of repositories: reusable workflows, the configs of the tools they run,
the package `repo_law`, whose wheel also carries the docs tools, and a copier template. Public: it
holds no data — no name of a consumer, no path of a host, no address.

## Stack

Python 3.12 with uv; pytest, ruff, mypy (strict). GitHub Actions workflows checked by actionlint and
zizmor; actions pinned by full commit sha with the version as a comment. npm tools
(markdownlint-cli2, ls-lint) pinned by `package-lock.json`, on Node 22 or newer, one version that CI
sets up in every job that runs them. On the host lychee and actionlint are the binaries on PATH, and
a missing one fails the gate; `make tools` fetches CI's from their own releases, and uv as its PyPI
wheel, by version and sha256.

## Verify

`make verify`

## Test

`make test`

## Rules of this repository

- A workflow brings its config from this repository's checkout
  (`job.workflow_repository`, `job.workflow_sha`); nothing in the caller's tree softens it.
- Each docs tool runs in one place, the Makefile's target `docs`
  (`make -C <repo-law> docs TREE=<tree> FILES=<files>`, or `BASE=<rev> [HEAD=<rev>]` in place of
  `FILES`): its config from this repository, its files by path, from outside the checked tree. A
  workflow, `make verify` and the tests run that target; no action runs a docs tool, and no
  config selects or ignores a path. Which files of a change are read is written in that target
  alone, under `BASE`.
- `adr_guard` holds the rules of ADRs alone: an accepted ADR changes only its status and gains
  only an `Amended by ADR NNNN:` line naming an accepted ADR and, where it records no supersede,
  one `supersedes:` key or `Supersedes:` line of its own naming only ADRs superseded by it. There
  is no list of exceptions.
- `.github/actionlint.yaml` holds one ignore, for `job.workflow_repository` and
  `job.workflow_sha`, until actionlint knows them.
- The template has no copier tasks and no migrations; it renders only its `*.jinja` files.
- A release is the merge into `main` of a pull request whose title gives one, never a tag by
  hand: git-cliff, pinned in `uv.lock`, computes the version from the Conventional Commits
  (`cliff.toml`), `release.yml` tags the pushed commit and publishes to PyPI by trusted
  publishing, and the version of the package is that tag (hatch-vcs), written in no file. A tag
  `vX.Y.Z` is never moved or deleted.
- A title's type is chosen by what a consumer receives: `docs:` is only for this repository's own
  README and top-level AGENTS.md; a change under `template/`, `src/`,
  `.github/workflows/{scan,body,docs,links}.yml` or a config of the law is a `feat` or a `fix`,
  even when it is Markdown.
