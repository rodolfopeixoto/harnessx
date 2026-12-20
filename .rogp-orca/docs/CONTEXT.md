# Contexto do projeto HarnessX

Levantado em 2026-12-20 a partir do código, da documentação e do histórico do repositório. Onde não houve evidência, a seção diz isso.

## Objetivo

Runtime local, em binário único, para engenharia de software agêntica. Transforma um pedido num laço determinístico de planejar, executar e verificar sobre as CLIs de programação que a pessoa já usa (Claude Code, Codex, Gemini/Antigravity, Kimi, Ollama…). Cada passo passa por sensores determinísticos, e a trajetória inteira fica registrada em `.harness/`. A implementação segue o artigo "Code as Agent Harness" (arXiv 2605.18747).
Fonte: `README.md` (introdução e "Why HarnessX"), `HARNESSX-MASTER-PLAN.md` §1.

## Público

- Pessoas desenvolvedoras que usam CLIs de agentes e querem gates determinísticos, spec antes do código e trajetória auditável. Fonte: `README.md` ("Quick start", "The 8 commands you actually need").
- Contribuidores do projeto open source (licença MIT, repositório público `rodolfopeixoto/harnessx`). Fonte: `LICENSE`, `CONTRIBUTING.md`.
- Lacuna: não há registro de usuários, métricas de adoção nem posicionamento comercial. O hub rogp-profiles classifica o projeto como `no_profile` (consulta de 2026-12-20); um perfil comercial depende de entrevista com o dono.

## Limites do domínio

Dentro:

- CLI `harness` (Go, `cmd/harness`), núcleo em `internal/` com Clean Architecture: `domain` não importa nada; `app` importa `domain` e as portas; `adapters` implementam as portas. Fonte: `CLAUDE.md`, `HARNESSX-MASTER-PLAN.md` §5.
- Dashboard local React + Vite em `web/dashboard`, servido pelo binário (`internal/adapters/http`). Fonte: `docs/dashboard.md`, `web/dashboard/embed.go`.
- Persistência local: SQLite em `.harness/db/harness.sqlite` (`modernc.org/sqlite`, sem CGO) e YAML em `.harness/config/`. Fonte: `HARNESSX-MASTER-PLAN.md` §3.
- Distribuição: binários multiplataforma por `make release`, fórmula Homebrew em `Formula/harness.rb`, instalador `scripts/install.sh`. Fonte: `CONTRIBUTING.md` ("Releases (local-only)").

Fora:

- Código específico de fornecedor no núcleo: todo agente passa pelo contrato de adaptador. Fonte: `docs/agents.md`.
- CGO, `mattn/go-sqlite3` e `viper`. Fonte: `HARNESSX-MASTER-PLAN.md` §3.
- Material pessoal ou de marketing do dono: o hook `pre-commit-privatecheck.sh` bloqueia esses caminhos e termos. Fonte: `CONTRIBUTING.md` ("Open-source boundary").
- CI hospedado: não há GitHub Actions; o CI é local. Fonte: `CONTRIBUTING.md` ("TL;DR").

## Responsáveis

- Rodolfo Peixoto: dono e mantenedor único, revisor padrão de todos os caminhos em `.github/CODEOWNERS`, e quem faz merge e release.
- Lacuna: não há outros responsáveis por módulo registrados; o `CODEOWNERS` aponta o mesmo mantenedor para todos os subsistemas.

## Fontes canônicas

| Assunto | Fonte |
|---|---|
| Regras de trabalho para agentes | `AGENTS.md`, `CLAUDE.md` (mesmas regras; `CLAUDE.md` importa `AGENTS.md`) |
| Visão, stack travada, fases e log de fases | `HARNESSX-MASTER-PLAN.md` |
| Arquitetura em camadas e fluxo por comando | `ARCHITECTURE.md` (resumo) e `docs/ARCHITECTURE.md` (detalhe) |
| Comandos da CLI | `docs/COMMANDS.md` |
| Contribuição, GitFlow, commits, releases | `CONTRIBUTING.md` |
| Histórico de releases | `CHANGELOG.md` e GitHub Releases |
| Specs de mudança | `.harness/artifacts/specs/` e `docs/specs/` |
| Mapa para o artigo | `docs/PAPER-MAPPING.md` |
| Segurança | `SECURITY.md`, `docs/security.md`, `docs/security-audit.md` |

Divergências conhecidas entre fontes (registradas, não corrigidas neste PR):

- `HARNESSX-MASTER-PLAN.md` cita o caminho de uma máquina macOS específica e o módulo `github.com/ropeixoto/harnessx`; o remoto é `github.com/rodolfopeixoto/harnessx`. O `go.mod` mantém `github.com/ropeixoto/harnessx`.
- A release mais nova no GitHub é `v0.171.0` (2026-06-28), mas o topo do `CHANGELOG.md` é `v0.154.0` e `Formula/harness.rb` declara `0.104.0`.
- `docs/install.md` pede Go 1.23+, e o `go.mod` declara `go 1.25.0`.

## Comandos de verificação

Da raiz do repositório:

```bash
make dashboard-install && make dashboard-build   # obrigatório num clone limpo: web/dashboard/embed.go embute dist/
make check        # go vet + go test -race -cover ./... + build
make ci           # gate completo: lint, check, cobertura, testes de shell, e2e de fase e do tutorial
make e2e-all      # todos os scripts/e2e-phase*.sh (mudança de superfície da CLI)
make dashboard-test
```

Contexto do kit:

```bash
python3 .rogp-orca/tools/rogp_context.py setup --check
python3 .rogp-orca/tools/rogp_context.py catalog check
python3 .rogp-orca/tools/rogp_context.py search "<pergunta>"
```

Fonte: `Makefile` (alvos `check`, `ci`, `e2e-all`, `dashboard-*`), `CONTRIBUTING.md` ("Local setup"), `.rogp-orca/procedures/CONTEXT_ENGINE.md`.

## Critérios de aceite locais

Uma mudança está pronta para PR quando:

1. Há spec em `.harness/artifacts/specs/` para comportamento novo (`harness feature "<pedido>" --yes`). Fonte: `CLAUDE.md` ("Never").
2. `make ci` passou localmente, com a saída resumida no PR (não há check remoto). Fonte: `CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md`.
3. O comportamento novo tem teste na interface pública, strings novas passam por `i18n.T` com a cópia em `internal/platform/i18n/locales/en.json`, e valores compartilhados ficam em `internal/platform/constants`. Fonte: `CLAUDE.md` ("Always").
4. Commits seguem Conventional Commits (assunto ≤ 50 caracteres) e não têm atribuição de IA. Fonte: `CONTRIBUTING.md` ("Commit messages", "Comments policy").
5. A mudança respeita a fronteira de fase e o PR declara qualquer mudança entre fases. Fonte: `HARNESSX-MASTER-PLAN.md` §9, template de PR.
6. O PR vai para `develop` a partir de `feature/*`, `fix/*` ou `chore/*`. Fonte: `CONTRIBUTING.md` ("Branching — GitFlow").
