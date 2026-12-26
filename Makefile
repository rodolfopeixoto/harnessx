SHELL := /usr/bin/env bash
GO    ?= go
BIN   ?= bin/harness
PKGS  := ./...

# gvm leaves a stale GOROOT in some shells; unset it so brew/system Go works.
export GOROOT :=

# Git hooks run with GIT_DIR, GIT_INDEX_FILE etc. pointing at the real
# repository (in a linked worktree too). Tests, e2e scripts and the
# harness binary create throwaway repos with `git init/commit/config`;
# inheriting those variables would make them act on this repository.
# List from `git rev-parse --local-env-vars`.
GIT_LOCAL_ENV_VARS := GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG GIT_CONFIG_PARAMETERS \
  GIT_CONFIG_COUNT GIT_OBJECT_DIRECTORY GIT_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE \
  GIT_GRAFT_FILE GIT_INDEX_FILE GIT_NO_REPLACE_OBJECTS GIT_REPLACE_REF_BASE GIT_PREFIX \
  GIT_SHALLOW_FILE GIT_COMMON_DIR
unexport $(GIT_LOCAL_ENV_VARS)

# git-env: prints the git-local variables recipes see (regression hook for
# scripts/tests/test-git-env-isolation.sh).
git-env:
	@env | grep -E '^($(subst $(eval) ,|,$(strip $(GIT_LOCAL_ENV_VARS))))=' || true

# Version stamping for `make release` (override via env: VERSION=v1.2.3 make release).
# Without a reachable tag (fresh clone, feature branch cut from develop)
# VERSION stays empty and the binary keeps internal/version.Version, so
# `harness version` always prints a semver instead of a bare commit hash.
VERSION ?= $(shell git describe --tags --dirty 2>/dev/null)
COMMIT  ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
DATE    ?= $(shell date -u +%Y-%m-%dT%H:%M:%SZ)
LDFLAGS := -s -w \
  $(if $(VERSION),-X github.com/ropeixoto/harnessx/internal/version.Version=$(VERSION)) \
  -X github.com/ropeixoto/harnessx/internal/version.Commit=$(COMMIT) \
  -X github.com/ropeixoto/harnessx/internal/version.Date=$(DATE)

# Local release matrix (no GitHub Actions). Override on the command line
# to slice down: `PLATFORMS="darwin/arm64" make release`.
PLATFORMS ?= darwin/amd64 darwin/arm64 linux/amd64 linux/arm64 windows/amd64 windows/arm64

.PHONY: git-env all build test test-short vet lint fmt tidy check ci cd release \
        e2e e2e-all e2e-local e2e-docker e2e-tutorial bench coverage coverage-gate security licenses sbom \
        profile-mem profile-cpu vulncheck \
        clean install-hooks uninstall-hooks \
        dashboard-install dashboard-dev dashboard-build dashboard-test \
        dashboard-deps dashboard-ci dashboard-typecheck \
        help

audit-solid:
	$(GO) run ./cmd/harness audit-solid --root .

profile-mem:
	@mkdir -p dist/profiles
	$(GO) test -run '^$$' -bench=. -benchmem -memprofile=dist/profiles/mem.pprof ./internal/profile/... 2>/dev/null || true
	$(GO) test -bench=. -benchmem -memprofile=dist/profiles/router-mem.pprof -run '^$$' ./internal/router/... 2>/dev/null || true
	@echo "heap profiles -> dist/profiles/"

profile-cpu:
	@mkdir -p dist/profiles
	$(GO) test -run '^$$' -bench=. -cpuprofile=dist/profiles/cpu.pprof ./internal/profile/... 2>/dev/null || true
	@echo "cpu profile -> dist/profiles/cpu.pprof"

all: check

help:
	@echo "HarnessX — local-only CI/CD (GitHub Actions is not used)."
	@echo
	@echo "Most common targets:"
	@echo "  make check           vet + race tests + build"
	@echo "  make e2e-local       e2e that run without Docker (part of the gate)"
	@echo "  make e2e-docker      e2e that need a Docker daemon (outside the gate)"
	@echo "  make ci              local gate: python3 .rogp-orca/tools/verify.py"
	@echo "  make cd              local CD: ci + dashboard build + security + licenses + sbom + release"
	@echo "  make release         multi-arch cross-build into dist/ + SHA-256 sums"
	@echo "  make bench           run benchmarks (./internal/...)"
	@echo "  make coverage        write coverage.out + per-pkg report"
	@echo "  make coverage-gate   enforce GLOBAL_MIN/CORE_MIN thresholds"
	@echo "  make security        govulncheck + harness security-audit"
	@echo "  make licenses        regen THIRD_PARTY_LICENSES.md + NOTICE"
	@echo "  make sbom            regen dist/sbom.cyclonedx.json"
	@echo "  make smoke           run cross-stack CLI smoke matrix"
	@echo "  make install-hooks   wire scripts/git-hooks/* into .git/hooks/"
	@echo

build:
	$(GO) build -trimpath -ldflags "$(LDFLAGS)" -o $(BIN) ./cmd/harness

test:
	$(GO) test -race -cover $(PKGS)

test-short:
	$(GO) test -short $(PKGS)

vet:
	$(GO) vet $(PKGS)

# golangci-lint from PATH, else the pinned copy installed by the local
# gate (`python3 .rogp-orca/tools/verify.py setup`). Missing linter fails
# instead of silently degrading to `go vet`. Several worktrees share this
# machine, so concurrent runs wait on golangci-lint's lock instead of failing.
GOLANGCI_LINT ?= $(or $(shell command -v golangci-lint 2>/dev/null),$(lastword $(wildcard $(or $(ROGP_GATE_HOME),$(HOME)/.cache/rogp-gate)/bin/golangci-lint-*/golangci-lint)))

lint:
	@if [ -z "$(GOLANGCI_LINT)" ]; then \
	  echo "golangci-lint not found: run 'python3 .rogp-orca/tools/verify.py setup' or put it on PATH"; \
	  exit 1; \
	fi
	$(GOLANGCI_LINT) run --allow-serial-runners

fmt:
	$(GO) fmt $(PKGS)

tidy:
	$(GO) mod tidy

check: vet test build

# smoke: exercise core CLI surface against a fresh project for every
# bundled scaffold. Catches regressions where dev-repo commands break
# for downstream users.
smoke: build
	$(BIN) smoke matrix --bin $(BIN) --step-timeout 180s

# tutorial-replay: deterministic walk of docs/TUTORIAL-ECOMMERCE.md
# cheat-sheet (LLM-free; dry-run on `harness ship`). Catches drift
# between documented cmds and actual binary surface.
tutorial-replay: build
	HARNESS_BIN=$(BIN) bash scripts/tutorial-replay.sh

# tutorial-smoke: chat-driven flow walk (no LLM). Exercises the
# /save /save-prompt /prompts + chat list + session show + ship
# precondition contract documented in TUTORIAL-ECOMMERCE.md.
tutorial-smoke: build
	HARNESS_BIN=$(BIN) bash scripts/tutorial-smoke.sh

# multi-stack-smoke: scaffolds every bundled stack into a temp dir
# and runs harness ci against each so a regression in any scaffold
# (go/python/python-ecommerce/react/ruby/rust/rails) fails this
# target. Also verifies drive --vcr / --features flags exist.
multi-stack-smoke: build
	HARNESS_BIN=$(BIN) bash scripts/multi-stack-smoke.sh

# scaffold-fmt: run ruff format against every bundled python scaffold so
# fresh `harness new python*` projects stay green under
# `harness ci` (which includes the py_ruff_format sensor with --check).
# Requires ruff on PATH; pulls it from the local .venv when available.
scaffold-fmt:
	@RUFF="$$(command -v ruff || true)"; \
	if [ -z "$$RUFF" ] && [ -x ./.venv/bin/ruff ]; then RUFF=./.venv/bin/ruff; fi; \
	if [ -z "$$RUFF" ]; then echo 'ruff not on PATH (install: pip install ruff)'; exit 1; fi; \
	for dir in internal/scaffoldpkg/templates/python internal/scaffoldpkg/templates/python-ecommerce; do \
		echo "→ $$dir"; \
		"$$RUFF" format $$dir/app $$dir/tests 2>/dev/null || true; \
	done

# ci: the local gate (tests, lint, types, security) — the same run the
# pre-push hook does. Project steps are declared in .rogp-orca/gate.json.
ci:
	python3 .rogp-orca/tools/verify.py

# vulncheck: govulncheck against all packages. Fails the gate on any
# module with a known GHSA/GO-YYYY-NNNN. Waivers live in SECURITY.md.
vulncheck:
	@if ! command -v govulncheck >/dev/null; then \
	  echo "✗ govulncheck missing — install via:"; \
	  echo "    go install golang.org/x/vuln/cmd/govulncheck@latest"; \
	  exit 1; \
	fi
	@echo "→ govulncheck"
	@govulncheck ./... > /tmp/govulncheck.log 2>&1 || { \
	  grep -E "^Vulnerability|GHSA|GO-" /tmp/govulncheck.log | head -20 || true; \
	  echo "✗ vulnerabilities detected — upgrade or document waiver in SECURITY.md"; \
	  exit 1; \
	}
	@echo "  (no vulnerabilities found)"

# audit-regression: replay the 26 audit findings from
# .harness/artifacts/HARNESS-AUDIT-COMPLETE.md and assert non-LLM scenarios
# pass. Use BASELINE=audit-baseline.json to enforce no-regression.
audit-regression:
	@bash scripts/audit-regression.sh

audit-baseline:
	@GENERATE_BASELINE=1 bash scripts/audit-regression.sh

# test-sh: shell test harness (scripts/tests/test-*.sh).
test-sh:
	@bash scripts/tests/run-all.sh

# cd: continuous delivery gate run before a push to main/develop. Layers
# dashboard build, security scan, license + SBOM generation, and the
# multi-arch release tarballs on top of ci.
cd: dashboard-install dashboard-build ci security licenses sbom release

bench:
	$(GO) test -run '^$$' -bench=. -benchtime=2x ./internal/...

coverage:
	$(GO) test -race -coverpkg=./... -coverprofile=coverage.out ./... > /dev/null
	$(GO) tool cover -func=coverage.out | tail -25
	@echo "→ html: go tool cover -html=coverage.out -o coverage.html"

coverage-gate:
	@bash scripts/coverage-gate.sh

coverage-web:
	@bash scripts/coverage-web.sh

coverage-shell:
	@bash scripts/coverage-shell.sh

security: build
	@bash scripts/security-gate.sh

licenses:
	@bash scripts/license-gate.sh

sbom:
	@mkdir -p dist
	@if command -v syft >/dev/null; then \
	  syft scan dir:. -o cyclonedx-json > dist/sbom.cyclonedx.json; \
	else \
	  python3 scripts/sbom-fallback.py > dist/sbom.cyclonedx.json; \
	fi
	@echo "→ dist/sbom.cyclonedx.json"

release: build
	@rm -rf dist && mkdir -p dist
	@SHA256_CMD=$$(if command -v sha256sum >/dev/null 2>&1; then echo "sha256sum"; elif command -v shasum >/dev/null 2>&1; then echo "shasum -a 256"; fi); \
	if [ -z "$$SHA256_CMD" ]; then \
	  echo "✗ neither sha256sum nor shasum found" >&2; exit 1; \
	fi; \
	for p in $(PLATFORMS); do \
	  os=$${p%/*}; arch=$${p#*/}; \
	  ext=""; [ "$$os" = "windows" ] && ext=".exe"; \
	  target="harness-$${os}-$${arch}"; \
	  echo "→ $$target"; \
	  GOOS="$$os" GOARCH="$$arch" CGO_ENABLED=0 \
	    $(GO) build -trimpath -ldflags "$(LDFLAGS)" -o "dist/$${target}$${ext}" ./cmd/harness; \
	  size=$$(stat -f %z "dist/$${target}$${ext}" 2>/dev/null || stat -c %s "dist/$${target}$${ext}"); \
	  printf "  %-30s %8d bytes\n" "$$target" "$$size"; \
	  if [ "$$size" -gt 41943040 ]; then \
	    echo "  ✗ $$target exceeds 40 MiB binary-size budget"; exit 1; \
	  fi; \
	  if [ "$$os" = "windows" ]; then \
	    (cd dist && zip -q "$${target}.zip" "$${target}$${ext}" && \
	      $$SHA256_CMD "$${target}.zip" > "$${target}.zip.sha256"); \
	  else \
	    (cd dist && tar -czf "$${target}.tar.gz" "$${target}" && \
	      $$SHA256_CMD "$${target}.tar.gz" > "$${target}.tar.gz.sha256"); \
	  fi; \
	done
	@echo
	@echo "dist/ contents:"
	@ls -la dist/
	@echo
	@echo "verify locally:"
	@if command -v sha256sum >/dev/null 2>&1; then \
	  echo "  (cd dist && sha256sum -c *.sha256)"; \
	else \
	  echo "  (cd dist && shasum -a 256 -c *.sha256)"; \
	fi

e2e: build
	bash scripts/e2e-phase1.sh

e2e-all: e2e-local e2e-docker

# E2E that talk to a Docker daemon (container detectors, runtime
# inventory). They stay out of the local gate because the gate must run on
# machines without Docker access; run them when a change touches containers.
E2E_DOCKER := scripts/e2e-phase13.sh
E2E_LOCAL  := $(filter-out $(E2E_DOCKER),$(sort $(wildcard scripts/e2e-phase*.sh)))

e2e-local: build
	@for s in $(E2E_LOCAL) scripts/e2e-tutorial.sh; do \
	  echo "=== $$s ==="; \
	  bash "$$s" || exit 1; \
	done

e2e-docker: build
	@for s in $(E2E_DOCKER); do \
	  echo "=== $$s ==="; \
	  bash "$$s" || exit 1; \
	done

e2e-tutorial: build
	bash scripts/e2e-tutorial.sh

clean:
	rm -rf bin dist coverage.* *.out

# Git hook wiring — keeps the pre-push gate honest without manual setup.
install-hooks:
	@mkdir -p .git/hooks
	@for h in scripts/git-hooks/*; do \
	  name=$$(basename "$$h"); \
	  cp "$$h" ".git/hooks/$$name"; \
	  chmod +x ".git/hooks/$$name"; \
	  echo "installed .git/hooks/$$name"; \
	done

uninstall-hooks:
	@for h in scripts/git-hooks/*; do \
	  name=$$(basename "$$h"); \
	  rm -f ".git/hooks/$$name"; \
	  echo "removed .git/hooks/$$name"; \
	done

dashboard-install:
	cd web/dashboard && npm ci --no-audit --no-fund

dashboard-dev:
	cd web/dashboard && npm run dev

dashboard-build:
	cd web/dashboard && npm run build

# The local gate exports ROGP_GATE_JOBS to cap parallelism; Vitest only honours
# it as a flag. Outside the gate Vitest keeps its own default.
dashboard-test:
	cd web/dashboard && npm test -- --run $(if $(ROGP_GATE_JOBS),--maxWorkers=$(ROGP_GATE_JOBS))

# dashboard-ci / dashboard-typecheck: gate entry points; install from the
# lockfile only when node_modules is missing.
dashboard-deps:
	@[ -d web/dashboard/node_modules ] || $(MAKE) dashboard-install

dashboard-ci: dashboard-deps dashboard-test

dashboard-typecheck: dashboard-deps
	cd web/dashboard && npx tsc -b --noEmit
