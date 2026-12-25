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

Tudo roda localmente; o repositório não tem `.github/workflows/`. O manual é `.rogp-orca/procedures/LOCAL_GATE.md`.

| Verificação | Comando | Definição |
|---|---|---|
| Portão local (testes, lint, tipos, segurança) | `python3 .rogp-orca/tools/verify.py` (o mesmo que `make ci`) | `.rogp-orca/gate.json`; `.rogp-orca/tools/verify.py` é o lançador do motor único da máquina (comando `rogp-gate`) |
| Ferramentas, hooks e configs de lint | `python3 .rogp-orca/tools/verify.py setup` (`setup --check` só confere) | motor da máquina; versão fixada em `.rogp-orca/tools/engine.json` |
| Testes Go com race e limites de cobertura | `make coverage-gate` (no portão) | `scripts/coverage-gate.sh` |
| Testes de shell | `make build test-sh` (no portão) | `scripts/tests/run-all.sh` |
| E2E sem Docker | `make e2e-local` (no portão) | `Makefile` alvo `e2e-local` |
| E2E que exigem o daemon Docker | `make e2e-docker` (fora do portão; rode quando tocar contêineres) | `Makefile` alvo `e2e-docker` |
| Dashboard: testes e tipos | `make dashboard-ci`, `make dashboard-typecheck` (no portão) | `web/dashboard/package.json` |
| Lint Go | `make lint` (golangci-lint do PATH ou o fixado pelo portão) | `.golangci.yml` |
| Rápida (vet, testes com race, build) | `make check` | `Makefile` alvo `check` |
| Licenças e SBOM | `make licenses`, `make sbom` | `scripts/license-gate.sh` |
| Hooks de Git do projeto | `make install-hooks` (pre-commit, commit-msg, pre-push, já com o bloco do portão) | `scripts/git-hooks/`, `CONTRIBUTING.md` |

Fora do lint e do SAST por decisão registrada no `gate.json`: `testdata/**` (fixtures de teste, inclusive código propositalmente ruim) e `Formula/harness.rb` (gerado por `scripts/gen-brew-formula.sh`; o que se verifica é o gerador). Os segredos continuam varrendo tudo.

## Release e distribuição sem Actions

O HarnessX é um binário de linha de comando, sem serviço implantado: não há deploy em servidor nem Dokploy. A release acontece na máquina do mantenedor:

1. `git checkout main && git pull --ff-only`, crie a tag `vX.Y.Z`.
2. `VERSION=vX.Y.Z make cd`: instala e compila o dashboard, roda o portão (`make ci`), gera licenças, SBOM e `dist/harness-<os>-<arch>.tar.gz` com `.sha256`.
3. Publique os arquivos de `dist/` como release do GitHub (`gh release create vX.Y.Z dist/*.tar.gz dist/*.zip dist/*.sha256`) e regenere a fórmula com `scripts/gen-brew-formula.sh vX.Y.Z > Formula/harness.rb`.
4. `scripts/install.sh` baixa a release mais recente; não há outro passo automático.

Sem tag alcançável, `make build` mantém a versão de `internal/version/version.go`; com tag, injeta a tag.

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
