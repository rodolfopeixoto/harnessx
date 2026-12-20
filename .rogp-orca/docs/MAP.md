# Mapa do projeto HarnessX

Onde está cada coisa. Os caminhos são relativos à raiz do repositório. A documentação do projeto continua canônica; este mapa só aponta para ela.

## Entrada e regras

| Preciso de | Onde |
|---|---|
| Regras para agentes (sempre, nunca, fluxo por issue) | `AGENTS.md`; `CLAUDE.md` importa o mesmo arquivo; `GEMINI.md` aponta para ele |
| Plano mestre: visão, stack travada, fases, comandos de verificação, log | `HARNESSX-MASTER-PLAN.md` (§3 stack, §5 arquitetura limpa, §9 fases, §15 verificação, §17 log) |
| Contribuição, GitFlow, Conventional Commits, releases locais | `CONTRIBUTING.md` |
| Template de PR (checklist de merge) | `.github/PULL_REQUEST_TEMPLATE.md` |
| Donos por caminho | `.github/CODEOWNERS` |
| Segurança e divulgação | `SECURITY.md`, `docs/security.md`, `docs/security-audit.md` |
| Compliance e licenças de terceiros | `COMPLIANCE.md`, `THIRD_PARTY_LICENSES.md`, `NOTICE` |

## Arquitetura e código

| Área | Código | Documento |
|---|---|---|
| Camadas e fluxo por comando | `cmd/harness/` (115 arquivos `cmd_*.go`), `internal/` | `ARCHITECTURE.md`, `docs/ARCHITECTURE.md` |
| Domínio | `internal/domain` | `HARNESSX-MASTER-PLAN.md` §5 |
| Casos de uso por comando | `internal/app/*cmd`, `internal/app/workflow` | `docs/COMMANDS.md` |
| Adaptadores de infraestrutura | `internal/adapters/{http,sqlite,lsp,execprobe,logger}` | `docs/dashboard.md`, `docs/context-engineering.md` |
| Esquema SQLite | `internal/adapters/sqlite/migrations/0001_init.sql` | `HARNESSX-MASTER-PLAN.md` §7 |
| Agentes e certificação | `internal/agents`, `internal/app/agentcmd/bundled/`, `templates/agents/*.yaml` | `docs/agents.md` |
| Roteador e fallback | `internal/router` | `docs/agents.md` ("Router + fallback") |
| Sensores e rule packs | `internal/sensors` | `docs/sensors.md` |
| Context pack do produto | `internal/context`, `internal/adapters/lsp` | `docs/context-engineering.md` |
| Spec, plano e relatório | `internal/spec`, `internal/plan`, `internal/plancontract`, `internal/app/reportcmd` | `docs/spec-driven-development.md` |
| Memória do produto e recall | `internal/memory`, `internal/recall` | `HARNESSX-MASTER-PLAN.md` §12 |
| Skills | `internal/skills`, `internal/skillpkg` | `docs/skills.md` |
| Design para produto | `internal/design` | `docs/design-to-product.md` |
| Otimização de recursos | `internal/optimize` | `docs/resource-optimization.md` |
| REPL e chat | `internal/repl`, `internal/ui` | `docs/COMMANDS.md`, `CHANGELOG.md` |
| Constantes compartilhadas | `internal/platform/constants/constants.go` | `CLAUDE.md` ("No hardcoded constants") |
| Strings de interface | `internal/platform/i18n/locales/en.json` (e `pt.json`) | `CLAUDE.md` ("All user-facing strings") |
| Dashboard React | `web/dashboard/` (embutido via `web/dashboard/embed.go`) | `docs/dashboard.md`, `docs/dashboard-scope.md` |
| Scaffolds e templates embutidos | `internal/scaffoldpkg/templates`, `internal/flowpkg/templates`, `internal/hookpkg/templates`, `internal/mcppkg/templates` | `ARCHITECTURE.md` ("embed.FS template inventory") |

## Verificação

| Verificação | Comando | Definição |
|---|---|---|
| Rápida (vet, testes com race, build) | `make check` | `Makefile` alvo `check` |
| Gate de merge (CI local) | `make ci` | `Makefile` alvo `ci` |
| E2E de fase | `make e2e-all`, `scripts/e2e-phase*.sh` | `Makefile` alvo `e2e-all` |
| Testes de shell | `make test-sh` → `scripts/tests/run-all.sh` | `Makefile` alvo `test-sh` |
| Cobertura | `make coverage-gate`, `make coverage-shell`, `make coverage-web` | `scripts/coverage-*.sh` |
| Segurança e licenças | `make security`, `make licenses`, `make vulncheck` | `scripts/security-gate.sh`, `scripts/license-gate.sh` |
| Dashboard | `make dashboard-install dashboard-build dashboard-test` | `Makefile` |
| Hooks de Git do projeto | `make install-hooks` (pre-commit, commit-msg, pre-push) | `scripts/git-hooks/`, `CONTRIBUTING.md` |
| Release | `VERSION=vX.Y.Z make cd` | `CONTRIBUTING.md` ("Releases (local-only)") |

## Histórico e trabalho em curso

| O quê | Onde |
|---|---|
| Releases | `CHANGELOG.md`; GitHub Releases (`gh release list`) |
| Specs de mudança | `.harness/artifacts/specs/`, `docs/specs/` |
| Issues e PRs abertos | `gh issue list`, `gh pr list` |
| Estado das frentes deste repositório | `.rogp-orca/STATE.md` e checkpoints em `.rogp-orca/state/` |

## Kit de contexto (`.rogp-orca/`)

| Preciso de | Onde |
|---|---|
| Manual do motor de contexto | `.rogp-orca/procedures/CONTEXT_ENGINE.md` |
| Glossário (inclui termos que colidem com o produto) | `.rogp-orca/GLOSSARY.md` |
| Objetivo, público, limites e aceite | `.rogp-orca/docs/CONTEXT.md` |
| Catálogo de tarefas | `.rogp-orca/state/contexts.json`, `.rogp-orca/state/catalog/*.json` |
| Procedimentos específicos do HarnessX | `.rogp-orca/procedures/TASKS_HARNESSX.md` |
| Decisões do motor de contexto | `.rogp-orca/decisions/CONTEXT-*.md` |
| Registro de MCP e hooks por cliente | `.mcp.json`, `.claude/settings.json`, `.codex/`, `.gemini/settings.json`, `.agents/plugins/rogp-context/` |

O índice derivado do kit fica em `$(git rev-parse --git-path rogp-context)`, fora do Git.
