# repo-law

The shared law of a set of repositories: the checks every pull request passes, the configs of the
standard tools that run them, and a template for a new repository. It holds law and no data.

Status: being built; the package is published to PyPI from `v1.1.0`.

## What it holds

- **Four reusable workflows** in `.github/workflows/`, each `on: workflow_call` with no input.
  Each checks repo-law out at its own commit (`job.workflow_repository`, `job.workflow_sha`) into
  `law/`, and the caller's code into `code/`, so its config comes from repo-law and never from the
  pull request:
  - `scan.yml` — gitleaks over every commit of a pull request, with this repository's
    `src/repo_law/gitleaks.toml`; the `.gitleaksignore` that applies is the one of the pull
    request's base, never the one the pull request carries, and no `gitleaks:allow` of the code
    applies;
  - `body.yml` — the pull request's title and description, by `pr_rule.py`, and gitleaks for
    token shapes, with the same rules as the commits;
  - `docs.yml` — the files the pull request adds or modifies (under `docs/adr/`, only the added
    ones), through the `docs` target below, then `adr_guard.py` against the base;
  - `links.yml` — the external links of every tracked Markdown file, for a schedule: a broken
    link opens or updates one issue. It is never a check of a pull request.
- **A Python package**, `repo_law`, on PyPI: the two rules that are code and the scan
  config. Each module also runs as a script with the standard library alone,
  `python3 -I src/repo_law/<module>.py`:
  - `pr_rule` — the title a Conventional Commit that fits on `main` with the " (#N)" a squash
    appends, the body no line over 100 bytes, at most 4000 bytes, no home or temporary directory
    of a host, and no line of AI attribution;
  - `adr_guard` — against a base: the body of an accepted ADR does not change, only its status
    and an added `Amended by ADR NNNN:` header line, where NNNN is itself accepted, so a draft
    never amends a decision; one that records no supersede may also gain one, a front-matter
    `supersedes:` key or a `Supersedes:` line of its own, holding references alone to ADRs whose
    status is `superseded by` it; an accepted ADR is not removed; a supersede is recorded on both
    sides; a new or changed ADR has a known status.
- **The configs of the docs tools** — `.markdownlint-cli2.yaml`, `.ls-lint.yml`, `lychee.toml` —
  and the scan's `src/repo_law/gitleaks.toml`, which the package carries as package data: a
  consumer reads it through `importlib.resources.files("repo_law")`. None selects or ignores a
  path. The package's wheel also carries the docs tools under `repo_law/law/` — the `Makefile`,
  the three configs, `package.json` and `package-lock.json` — so a consumer runs
  `make -C <site-packages>/repo_law/law docs` at the version it pins.
- **The settings of a repository** under the law, `src/repo_law/settings.json`, also package data:
  for every repository, its fields (squash only, its subject and body from the pull request,
  auto-merge allowed, the branch deleted), Dependabot alerts on and its security updates off
  (Renovate is the one bot of updates), the Actions settings (actions pinned by sha, a token that
  reads, no workflow approving a pull request) and the ruleset of the default branch (pull requests
  only, squash only); under `public`, what a public repository alone is given on a free plan —
  secret scanning and its push protection, and the approval of an outside contributor's workflow.
  The ruleset names no required check: those are each repository's own, which its consumer adds. A
  consumer applies and compares them; nothing here calls GitHub.
- **The Renovate preset**, `default.json`, the one config of updates for every repository under the
  law, which its `renovate.json` extends by the template's tag: a pull request whose body is the
  table of its updates alone, package and change, so it passes the PR rule; a release three days
  old, a major only on approval in the Dependency Dashboard, a minor, a patch or a digest merged on
  green required checks unless the package is before 1.0.0, once a week. The law's pins, the
  package `repo-law` with them, move by `copier update` to the version a repository pins, in one
  pull request, and Renovate leaves them alone: its copier manager is off.
- **A copier template** in `template/`: the law's files of a repository, and its seeds.

## The `docs` target

Each docs tool runs in one place, the target `docs` of this repository's Makefile, for this
repository's gates and for `docs.yml` alike:

```sh
make -C <repo-law> docs TREE=<checked tree> FILES="<paths relative to it>"
make -C <repo-law> docs TREE=<checked tree> BASE=<rev> [HEAD=<rev>]
```

With `BASE` the target chooses the files itself: those `git diff BASE...HEAD` adds or modifies in
the tree (`HEAD` is the tree's unless given), a rename read as the file it adds, and under
`docs/adr/` only an added file. `BASE` with `FILES`, an empty `BASE`, or a selection git cannot
make, is refused.

It runs markdownlint-cli2 and ls-lint from this repository's `node_modules` (installed by
`npm ci --ignore-scripts` when absent) and lychee `--offline` (links inside the tree), each with
its config from this repository, over the files given, from outside the checked tree: a
`.markdownlint*`, `.ls-lint.yml`, `.lycheeignore` or `lychee.toml` in the checked tree does not
apply. A file not given is not read, so there is no list of exceptions: an old file is fixed when
a pull request modifies it, or carries an inline `<!-- markdownlint-disable … -->` the review
sees.

## How a repository uses it

Lay the template with copier, and raise it with `copier update`:

```sh
copier copy --vcs-ref v1.0.0 gh:zuwarskej/repo-law <repository>
```

The template asks for the repository's `name` and the path of its `map`. It lays
`.github/workflows/law.yml`, which calls the four workflows by repo-law's own commit with the
release as a comment, an issue form, a pull request template, `renovate.json`, which extends the
preset by the same release, and `docs/adr/0000-template.md`; and it seeds
`AGENTS.md`, `CLAUDE.md`, `README.md` and `docs/architecture/map.md`, which a later copy or update
leaves as they are. It has no tasks and no migrations. Renovate leaves the pin of repo-law to
copier and raises every other action:

```yaml
jobs:
  scan:
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
    uses: zuwarskej/repo-law/.github/workflows/scan.yml@<sha> # v1.0.0
```

`law.yml` runs on every action of a pull request, `edited` included, and on a weekly schedule,
which runs `links` alone.

## Releases

A pull request is the candidate of a release and the merge into `main` is the release: linear,
trunk-based, SemVer 2.0. The squash subject on `main` is the pull request's title, so the title
decides the bump, and git-cliff computes the version from it and the Conventional Commits before
it (`cliff.toml`, pinned in `uv.lock`):

- `feat` gives a minor, `fix` a patch, a `!` or a `BREAKING CHANGE` a major;
- `docs`, `chore`, `ci`, `test`, `style`, `build` and `refactor` give no release.

The job `candidate` of `ci.yml` writes to a pull request's summary either "this pull request
releases vX.Y.Z" or "this pull request releases nothing"; it is information and never fails a
pull request. When the merge lands, `release.yml` tags the commit `vX.Y.Z`, builds the sdist and
the wheel, uploads them to PyPI by trusted publishing (OIDC, no token) and creates the GitHub
Release of the tag with git-cliff's text. The version of the package is that tag (hatch-vcs): no
file holds it, no `CHANGELOG.md` is committed, and a tag is never moved or deleted. A tag is never
made by hand. When a tag's build or publication fails beyond "Re-run failed jobs", the tag stays
without a package and the next merge releases the next version; SemVer allows the gap.

## Working on it

- `make verify` — ruff, mypy (strict), zizmor, actionlint, and the `docs` target over the files
  git tracks.
- `make test` — `node_modules`, then pytest.

Python 3.12 or newer with uv, and Node 22 or newer with npm (CI sets up one version of Node in every
job that runs the npm tools). On the host lychee and actionlint are the binaries on PATH, and a
missing one fails the gate; in CI, `make tools` fetches them from their own releases, and uv as its
PyPI wheel, by version and sha256. Renovate raises the pins of repo-law itself — actions, runners,
`uv.lock`, `package-lock.json` — with the preset of its own `main`: a bump of an action in the
workflows, or of a docs tool, which `package.json` holds as a dependency since a consumer runs it,
is a `fix` and releases the law, and a bump of a Python tool of development is a `chore`; a binary
pinned by version and sha256 (the Makefile's `tools`, gitleaks in `scan.yml`) is raised by hand,
both at once from the publisher's checksums, since no datasource gives the sha256 with the version.
actionlint ignores one message, in `.github/actionlint.yaml`, until it knows
`job.workflow_repository` and `job.workflow_sha`.

## License

MIT — see [LICENSE](LICENSE).
