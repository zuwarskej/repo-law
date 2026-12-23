# repo-law's commands. `docs` is the one place each docs tool runs, for this repository's gates
# and for the workflows of every repository that calls them:
#
#   make docs TREE=<checked tree> FILES="<paths relative to it, one per line or space>"
#   make links TREE=<checked tree> FILES="<Markdown files>" [REPORT=<file>]
#   make verify   ruff, mypy, zizmor, actionlint, and `docs` over the files git tracks
#   make test     node_modules, then pytest
#   make tools    CI's binaries, by version and sha256, into .tools/ (Linux x86-64 only)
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
export TREE FILES REPORT

UV_VERSION := 0.13.13
UV_URL := https://files.pythonhosted.org/packages/98/42/8826fee580a06e9f8dff54ea832cd742f802f1d0e8e8472b3326b2b487ef/uv-0.13.13-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
UV_SHA256 := 282acd989aab172885143c209d8ecf3b5cce1d38a8756f243567853039f26dde
LYCHEE_VERSION := 0.24.2
LYCHEE_URL := https://files.pythonhosted.org/packages/c3/68/d5dc9c0029c2ebf72012d19a2698534e70032d2fe9cb76db84bd35e533a3/lychee_bin-0.24.2-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
LYCHEE_SHA256 := 5a7f41c25e25135a24c5ebfb49b8293c6513a0475d42ba860898754888c996f4
ACTIONLINT_VERSION := 1.7.12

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

.PHONY: docs links verify test tools

node_modules:
	cd "$(LAW)" && npm ci --ignore-scripts --no-audit --no-fund

docs: node_modules
	@set -eo pipefail; \
	command -v "$(LYCHEE)" > /dev/null || { echo "docs: lychee is not on PATH - nothing was checked" >&2; exit 2; }; \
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

# A wheel from PyPI, by version and sha256, holds the binary under <name>-<version>.data/scripts/.
$(TOOLS)/uv: $(TOOLS)/.linux
	curl -fsSL -o "$@.whl" "$(UV_URL)"
	echo "$(UV_SHA256)  $@.whl" | sha256sum -c -
	unzip -p "$@.whl" "uv-$(UV_VERSION).data/scripts/uv" > "$@.part"
	chmod +x "$@.part" && mv "$@.part" "$@" && rm "$@.whl"

$(TOOLS)/lychee: $(TOOLS)/.linux
	curl -fsSL -o "$@.whl" "$(LYCHEE_URL)"
	echo "$(LYCHEE_SHA256)  $@.whl" | sha256sum -c -
	unzip -p "$@.whl" "lychee_bin-$(LYCHEE_VERSION).data/scripts/lychee" > "$@.part"
	chmod +x "$@.part" && mv "$@.part" "$@" && rm "$@.whl"

# Built from its module by version; go checks the module against Go's checksum database.
$(TOOLS)/actionlint: $(TOOLS)/.linux
	GOBIN="$(TOOLS)" go install "github.com/rhysd/actionlint/cmd/actionlint@v$(ACTIONLINT_VERSION)"
