# repo-law's commands. `docs` is the one place each docs tool runs, for this repository's gates
# and for the workflows of every repository that calls them. The package's wheel carries this file
# with the tools' configs and npm lock under repo_law/law/, so a consumer runs `docs` from there:
#
#   make docs TREE=<checked tree> FILES="<paths relative to it, one per line or space>"
#   make docs TREE=<checked tree> BASE=<rev> [HEAD=<rev>]
#   make links TREE=<checked tree> FILES="<Markdown files>" [REPORT=<file>]
#   make verify   ruff, mypy, zizmor, actionlint, and `docs` over the files git tracks
#   make test     node_modules, then pytest
#   make tools    CI's binaries, by version and sha256, into .tools/ (Linux x86-64 only)
#
# With BASE, `docs` chooses the files itself, here and nowhere else: those BASE...HEAD adds or
# modifies in TREE (HEAD is the tree's HEAD unless given), a rename read as the file it adds, and
# under docs/adr/ only an added file. BASE with FILES, an empty BASE, or a git that cannot select,
# is exit 2.
#
# Each docs tool runs with its config from this repository, its files given by path, from outside
# the checked tree, so no config of the checked tree applies: markdownlint-cli2 on a copy of the
# Markdown files, run from the copy's root (it reads every .markdownlint* beside a file it lints,
# whatever --config says); ls-lint with -config; lychee from an empty directory (it reads
# .lycheeignore from where it runs). On the host lychee and actionlint are the binaries on PATH,
# in CI those `make tools` fetched; none present is a failure, never a skip.

SHELL := /bin/bash
LAW := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
BIN := $(LAW)/node_modules/.bin
# make runs here (make -C <repo-law>), so .tools/ and node_modules/ are this repository's
TOOLS := .tools
tool = $(firstword $(abspath $(wildcard $(TOOLS)/$(1))) $(1))
UV ?= $(call tool,uv)
LYCHEE ?= $(call tool,lychee)
ACTIONLINT ?= $(call tool,actionlint)
TREE ?= .
FILES ?=
REPORT ?=
HEAD ?=
# BASE has no default and no export: given, on the command line or in the environment, it reaches
# the recipe as it is, empty included; not given, it stays unset
export TREE FILES REPORT HEAD

UV_VERSION := 0.13.13
UV_URL := https://files.pythonhosted.org/packages/98/42/8826fee580a06e9f8dff54ea832cd742f802f1d0e8e8472b3326b2b487ef/uv-0.13.13-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
UV_SHA256 := 282acd989aab172885143c209d8ecf3b5cce1d38a8756f243567853039f26dde
LYCHEE_VERSION := 0.24.2
LYCHEE_URL := https://github.com/lycheeverse/lychee/releases/download/lychee-v$(LYCHEE_VERSION)/lychee-x86_64-unknown-linux-gnu.tar.gz
LYCHEE_SHA256 := 1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a
ACTIONLINT_VERSION := 1.7.12
ACTIONLINT_URL := https://github.com/rhysd/actionlint/releases/download/v$(ACTIONLINT_VERSION)/actionlint_$(ACTIONLINT_VERSION)_linux_amd64.tar.gz
ACTIONLINT_SHA256 := 8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8

# The files given, checked to be files of the tree, as the array `files`; the shell stops when
# none is given, since ls-lint given no file reads the whole tree. One logical line: make joins
# a variable's continued lines, so a recipe holds it as one shell command.
given = tree="$$(cd "$$TREE" && pwd -P)"; \
  set -f; files=(); \
  for f in $$FILES; do \
    [ -f "$$tree/$$f" ] || { echo "$@: $$f is not a file of $$tree - nothing was checked" >&2; exit 2; }; \
    files+=("$$f"); \
  done; \
  set +f; \
  if [ "$${\#files[@]}" -eq 0 ]; then echo "$@: no file given, nothing to check"; exit 0; fi

# FILES chosen from BASE...HEAD of the tree, when BASE is given. A git command that fails stops
# the shell, so a failed selection is never an empty one.
selected = if [ -n "$${BASE+given}" ]; then \
    [ -n "$$BASE" ] || { echo "$@: BASE is given empty, so it chooses no file - nothing was checked" >&2; exit 2; }; \
    [ -z "$$FILES" ] || { echo "$@: BASE and FILES are both given, and one of them chooses the files - nothing was checked" >&2; exit 2; }; \
    range="$$BASE...$${HEAD:-HEAD}"; \
    diff=(git -C "$$TREE" diff --name-only --no-renames --relative); \
    FILES="$$("$${diff[@]}" --diff-filter=AM --end-of-options "$$range" -- . ':(exclude)docs/adr/' && \
      "$${diff[@]}" --diff-filter=A --end-of-options "$$range" -- docs/adr/)" || \
      { echo "$@: git could not select the files of $$range in $$TREE - nothing was checked" >&2; exit 2; }; \
  fi

.PHONY: docs links verify test tools

node_modules:
	cd "$(LAW)" && npm ci --ignore-scripts --no-audit --no-fund

docs: node_modules
	@set -eo pipefail; \
	command -v "$(LYCHEE)" > /dev/null || { echo "docs: lychee is not on PATH - nothing was checked" >&2; exit 2; }; \
	$(selected); \
	$(given); \
	work="$$(mktemp -d "$${TMPDIR:-/tmp}/repo-law-docs.XXXXXX")"; \
	trap 'rm -rf "$$work"' EXIT; \
	mkdir "$$work/md" "$$work/run"; \
	md=(); abs=(); \
	for f in "$${files[@]}"; do \
	  case "$$f" in *.md) \
	    md+=("$$f"); abs+=("$$tree/$$f"); \
	    mkdir -p "$$work/md/$$(dirname "$$f")"; cp "$$tree/$$f" "$$work/md/$$f";; \
	  esac; \
	done; \
	rc=0; \
	echo "docs: ls-lint over $${#files[@]} files of $$tree"; \
	(cd "$$work/run" && "$(BIN)/ls-lint" -workdir "$$tree" -config "$(LAW)/.ls-lint.yml" "$${files[@]}") || rc=1; \
	if [ "$${#md[@]}" -gt 0 ]; then \
	  (cd "$$work/md" && "$(BIN)/markdownlint-cli2" --no-modules --no-globs \
	    --config "$(LAW)/.markdownlint-cli2.yaml" -- "$${md[@]}") || rc=1; \
	  (cd "$$work/run" && "$(LYCHEE)" --config "$(LAW)/lychee.toml" --no-progress --offline \
	    --root-dir "$$tree" -- "$${abs[@]}") || rc=1; \
	fi; \
	[ "$$rc" -eq 0 ] || echo "docs: the files given break the law's form - see above" >&2; \
	exit $$rc

links:
	@set -eo pipefail; \
	command -v "$(LYCHEE)" > /dev/null || { echo "links: lychee is not on PATH - nothing was checked" >&2; exit 2; }; \
	$(given); \
	work="$$(mktemp -d "$${TMPDIR:-/tmp}/repo-law-links.XXXXXX")"; \
	trap 'rm -rf "$$work"' EXIT; \
	abs=(); for f in "$${files[@]}"; do abs+=("$$tree/$$f"); done; \
	cd "$$work" && "$(LYCHEE)" --config "$(LAW)/lychee.toml" --no-progress \
	  --scheme https --scheme http --format markdown $${REPORT:+--output "$$REPORT"} -- "$${abs[@]}"

verify: node_modules
	$(UV) run --locked ruff check
	$(UV) run --locked ruff format --check
	$(UV) run --locked mypy
	$(UV) run --locked zizmor --offline .github/workflows
	$(ACTIONLINT) -config-file .github/actionlint.yaml
	@TREE="$(LAW)" FILES="$$(git -C "$(LAW)" ls-files)" $(MAKE) --no-print-directory docs

test: node_modules
	$(UV) run --locked pytest

tools: $(TOOLS)/uv $(TOOLS)/lychee $(TOOLS)/actionlint

$(TOOLS)/.linux:
	@[ "$$(uname -s)-$$(uname -m)" = Linux-x86_64 ] || { echo "tools: CI's binaries are Linux x86-64; on the host use the binaries on PATH" >&2; exit 2; }
	mkdir -p "$(TOOLS)" && touch "$@"

# uv: its wheel from PyPI, by version and sha256, holds the binary under uv-<version>.data/scripts/.
$(TOOLS)/uv: $(TOOLS)/.linux
	curl -fsSL -o "$@.whl" "$(UV_URL)"
	echo "$(UV_SHA256)  $@.whl" | sha256sum -c -
	unzip -p "$@.whl" "uv-$(UV_VERSION).data/scripts/uv" > "$@.part"
	chmod +x "$@.part" && mv "$@.part" "$@" && rm "$@.whl"

# lychee and actionlint: the archive of their own release, by version and sha256, as scan.yml
# fetches gitleaks; the binary is the member of that name, and an archive without it fails.
$(TOOLS)/lychee: $(TOOLS)/.linux
	curl -fsSL -o "$@.tar.gz" "$(LYCHEE_URL)"
	echo "$(LYCHEE_SHA256)  $@.tar.gz" | sha256sum -c -
	tar -xzOf "$@.tar.gz" lychee-x86_64-unknown-linux-gnu/lychee > "$@.part"
	chmod +x "$@.part" && mv "$@.part" "$@" && rm "$@.tar.gz"

$(TOOLS)/actionlint: $(TOOLS)/.linux
	curl -fsSL -o "$@.tar.gz" "$(ACTIONLINT_URL)"
	echo "$(ACTIONLINT_SHA256)  $@.tar.gz" | sha256sum -c -
	tar -xzOf "$@.tar.gz" actionlint > "$@.part"
	chmod +x "$@.part" && mv "$@.part" "$@" && rm "$@.tar.gz"
