# repo-law

The shared law of a set of repositories: reusable workflows, the configs of the tools they run,
the package `repo_law` and a copier template. Public: it holds no data — no name of a consumer,
no path of a host, no address.

## Stack

Python 3.12 with uv; pytest, ruff, mypy. GitHub Actions workflows checked by actionlint and
zizmor; actions pinned by full commit sha with the version as a comment. npm tools pinned by
`package-lock.json`.

## Verify

`make verify`

## Test

`make test`

## Rules of this repository

- A workflow brings its config from this repository's checkout
  (`job.workflow_repository`, `job.workflow_sha`); nothing in the caller's tree softens it.
- The template has no copier tasks and no migrations.
- A release is a tag `vX.Y.Z`, never moved or deleted.
