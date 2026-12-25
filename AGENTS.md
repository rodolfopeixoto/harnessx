# AGENTS.md — Guidance for AI agents working on HarnessX

Start with the [implementation plan](HARNESSX-MASTER-PLAN.md) for project context. Open workstreams, their latest evidence and next action live in [.rogp-orca/STATE.md](.rogp-orca/STATE.md).

This file is the operational version of `CLAUDE.md`. Read it once per
session and apply the rules below before touching code.

## Always

- **Phase boundaries are real.** `HARNESSX-MASTER-PLAN.md §9` lists every
  package's phase. A bug fix in Phase 6 must not silently add Phase 8
  dashboard work.
- **No hardcoded constants.** Shared values live in
  `internal/platform/constants`.
- **All user-facing strings via `i18n.T(key)`** — add the English copy to
  `internal/platform/i18n/locales/en.json` first.
- **No CGO.** `modernc.org/sqlite` only.
- **Clean Architecture.** `domain` imports nothing; `app` imports `domain` +
  ports it owns; `adapters` implement those ports.
- **Tests at the seam.** New behaviour ships with a test at the public
  surface, not behind a private helper.
- **Comments only when they explain *why*.** Non-obvious business rule,
  security constraint, performance tradeoff, external quirk, temporary
  workaround. Do not restate what the code says.
- **Conventional Commits enforced by `commit-msg` hook.** Subject ≤ 50
  chars; body wraps at 72.
- **GitFlow.** Branch from `develop`. `main` is releases only.
- **Local CI/CD only — no GitHub Actions.** The local gate
  (`python3 .rogp-orca/tools/verify.py`) runs tests, lint, types and
  security; the `pre-commit` and `pre-push` hooks run it too. See
  [Local gate](#local-gate). Never push without it green and never use
  `--no-verify`.

## Never

- Implement features without a spec entry (use `harness feature` to
  generate one).
- Skip tests "to keep the PR small". Tests are part of the change.
- Delete tests to make a sensor pass — blocked by `forbidden_files`.
- Send the entire repository to an LLM. Use `internal/context.Build`.
- Mutate project memory without an `evidence_run_id` + confidence ≥ 0.4.
- Add `..` in `//go:embed` paths.
- Commit `.env`, secrets, tokens.
- Force-push `main` or `develop`.
- Run heavy long-lived processes (Next.js dev server, Playwright, Docker
  compose) in parallel with unrelated work. Kill child processes and
  `t.Cleanup` tempdirs in tests.

## Workflow (per issue)

1. Read the issue. Wait for the `accepted` label before serious effort.
2. `git checkout -b feature/<short-name> develop` (or `fix/*`, `chore/*`).
3. `harness feature "<prompt>" --yes` produces
   `.harness/artifacts/specs/<id>.md`. Edit until it reflects the truth.
4. Implement the smallest scope that satisfies the spec.
5. `make ci` green locally. `make e2e-all` for any CLI surface change.
6. Open the PR against `develop`. Fill the template completely.
7. Address review comments before pushing more commits.

## Context kit (`.rogp-orca/`)

The repository versions the rogp-templates context kit under `.rogp-orca/`.
It indexes this repo locally (SQLite FTS + local embeddings, index kept
outside Git) and is registered for Claude Code, Codex, Gemini CLI and
Antigravity through `.mcp.json`, `.claude/settings.json`, `.codex/`,
`.gemini/settings.json` and `.agents/plugins/rogp-context/`.

- Search with the context engine before opening files; see
  [its manual](.rogp-orca/procedures/CONTEXT_ENGINE.md):
  `python3 .rogp-orca/tools/rogp_context.py search "<question>"`.
- Project tasks: `python3 .rogp-orca/tools/rogp_context.py tasks`, then
  `pack <task> --goal "..."` (e.g. `validar-ci-local`, `adicionar-sensor`).
- Glossary, scope and map: `.rogp-orca/GLOSSARY.md`,
  `.rogp-orca/docs/CONTEXT.md`, `.rogp-orca/docs/MAP.md`.
- Before switching sessions, record a checkpoint with evidence
  (`checkpoint --id <id> ...`) and run `handoff check <id>` when resuming.
- The kit's `pack`, `memory` and `checkpoint` serve the agent working on
  this repo. They are unrelated to HarnessX's own `internal/context`,
  `.harness/memory/` and `harness loop` checkpoints.
- First run on a machine: `python3 .rogp-orca/tools/rogp_context.py setup`
  (installs Git hooks, embeddings and the index; `setup --check` lists gaps).

## Local gate

Every check runs on this machine; `.github/workflows/` must not exist.
The procedure is [LOCAL_GATE.md](.rogp-orca/procedures/LOCAL_GATE.md).

- `python3 .rogp-orca/tools/verify.py` before declaring any work done;
  fix the code, not the rule. `verify.py plan` lists the steps.
- That file is only a launcher: the engine is installed once per machine
  and shared by every project, worktree and branch. `rogp-gate <args>` is
  the same command and also works on branches that still carry an old
  engine copy. Without an engine, the launcher installs the version pinned
  in `.rogp-orca/tools/engine.json` after checking its sha256. Never copy
  the engine back into the repo.
- Approved steps are reused while nothing they read has changed, so an
  interrupted gate resumes where it stopped; `--force` runs everything.
- `python3 .rogp-orca/tools/verify.py setup` installs the pinned tools
  and the `pre-commit`/`pre-push` hooks. `make install-hooks` copies
  `scripts/git-hooks/*`, which already carry the same gate block.
- The gate queues itself: one heavy load at a time per machine, and every
  step has a deadline. Run other heavy loads (builds, `make e2e-docker`,
  Playwright, Lighthouse) with `rogp-gate heavy -- <command>`, or
  `rogp-gate heavy --long -- <command>` for renders and other very long
  loads; `rogp-gate queue` shows who is running. Never wrap either in an
  external lock.
- A step that may exceed 1 h needs an explicit deadline in `limits.steps`
  of `gate.json`. Vitest and Playwright only honour the parallelism cap
  when the command passes `$ROGP_GATE_JOBS`.
- Project steps live in `.rogp-orca/gate.json`: `make coverage-gate`
  (race tests + coverage thresholds), `make build test-sh`,
  `make e2e-local`, `make dashboard-ci`; types run
  `make dashboard-typecheck`. `make e2e-docker` holds the e2e that need
  a Docker daemon and stays outside the gate.
- Dismissing a finding needs the reason in the file itself (see
  "Falsos positivos" in LOCAL_GATE.md). Security and missing tests
  cannot be skipped.

## Available subsystems

| Area | Package | Doc |
|---|---|---|
| Agents (CLI adapters + cert) | `internal/agents` | `docs/agents.md` |
| Sensors (deterministic gates) | `internal/sensors` | `docs/sensors.md` |
| Context engineering | `internal/context` + `internal/adapters/lsp` | `docs/context-engineering.md` |
| Project index | `internal/index` | spec §13 |
| Spec / plan / report | `internal/spec`, `internal/plan`, `internal/app/reportcmd` | `docs/spec-driven-development.md` |
| Workflow orchestrators | `internal/app/workflow` | spec §7 |
| Design-to-product | `internal/design` | `docs/design-to-product.md` |
| Resource optimisation | `internal/optimize` | `docs/resource-optimization.md` |
| Dashboard (HTTP + React) | `internal/adapters/http` + `web/dashboard` | `docs/dashboard.md` |
| Skills | `internal/skills` | `docs/skills.md` |
| Memory | `internal/memory` | spec §11 |
| Security posture | `internal/sensors` + `internal/memory` | `docs/security.md` |

## When in doubt

- `HARNESSX-MASTER-PLAN.md` end-to-end.
- `CLAUDE.md` if you are an LLM (same rules, faster to read).
- Open a `[question]` issue. The answer becomes a docs PR.

## Resource hygiene (inherited from operator's environment)

- Always use timeouts on subprocess calls. `execprobe.Probe` defaults to
  2 s.
- Kill processes started in tests with `t.Cleanup`. Don't leave dangling
  `next-server`, `playwright`, `cypress`, `node`, or `docker` instances.
- Always run `harness ci` before committing on the branch.
- If a task crosses 10 minutes, take a `harness perf-snapshot` mid-flight
  so the next snapshot has something to compare against.

## Drift control

`AGENTS.md` and `CLAUDE.md` must stay in sync with code reality. If you
add a subsystem, a sensor pack, or a constraint, update this file in the
same PR. Drift between docs and code is the #1 risk.

Para mudanças de software, aplique a [rubrica de arquitetura e segurança](.rogp-orca/procedures/SOFTWARE_REVIEW.md) e registre as provas.
