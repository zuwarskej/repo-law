# repo-law

The shared law of a set of repositories: the checks every pull request passes, the configs of the
standard tools that run them, and a template for a new repository. It holds law and no data.

Status: being built; the first release is `v1.0.0`.

## What it holds

- **Reusable workflows** in `.github/workflows/`:
  - `scan.yml` — gitleaks over every commit of a pull request, with this repository's
    `gitleaks.toml`;
  - `body.yml` — the pull request's title and body, by the rule in `repo_law.pr_rule`;
  - `docs.yml` — markdownlint-cli2, ls-lint, lychee and `repo-law adr-guard`.

  Each brings its own config from this repository; a config in the pull request's tree does not
  apply.
- **A Python package**, `repo_law`: the two rules that are code — `pr_rule` and `adr_guard`.
- **A copier template** in `template/`: the law's files of a new repository.

## How a repository uses it

Call the workflows by a full commit sha, with the release as a comment, so a bot can raise it:

```yaml
jobs:
  scan:
    uses: zuwarskej/repo-law/.github/workflows/scan.yml@<sha> # v1.0.0
```

Releases are tags `vX.Y.Z`; a tag is never moved or deleted.

## License

MIT — see [LICENSE](LICENSE).
