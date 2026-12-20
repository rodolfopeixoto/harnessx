# Glossário do HarnessX

Termos que mudam decisões neste repositório. Cada entrada traz a definição usada no código, um contraexemplo quando a confusão é provável e a fonte. Quando o termo também existe no kit de contexto (`.rogp-orca/`), a entrada separa os dois sentidos.

## Produto

**Harness** — a camada de software que envolve um LLM com ferramentas, sandbox, memória, validadores, permissões, laço de execução e canais de feedback. O HarnessX implementa essa camada como um binário único e local.
Contraexemplo: o HarnessX não é um wrapper de uma ferramenta de IA específica. Os agentes são substituíveis; os sensores são obrigatórios.
Fonte: `README.md` (seção "Why HarnessX"), `HARNESSX-MASTER-PLAN.md` §1.

**Agente (agent)** — uma CLI de programação externa (Claude Code, Codex, Gemini/Antigravity, Kimi, Ollama…) acionada pelo contrato `internal/agents.AgentAdapter`. O núcleo nunca importa código de fornecedor.
Fonte: `docs/agents.md` ("Adapter contract").

**Adaptador de agente (agent adapter)** — a implementação do contrato `AgentAdapter` para uma CLI, em geral um YAML em `internal/app/agentcmd/bundled/` com healthcheck, argumentos, JSONPath de saída e classificação de falha.
Contraexemplo: `internal/adapters/` é a camada *adapters* da Clean Architecture (HTTP, SQLite, LSP…), não a lista de agentes.
Fonte: `docs/agents.md`, `CONTRIBUTING.md` ("Adding a new agent adapter"), `ARCHITECTURE.md` ("Adapter pattern").

**Certificação de agente** — `harness agent certify <id>` roda a suíte de certificação e grava `passed | partial | failed` com nota de 0 a 100 em `agent_certifications`. Um adaptador novo só entra no binário com status `passed`.
Fonte: `docs/agents.md` ("Certification").

**Roteador (router)** — escolhe o agente por tipo de tarefa (`implementation`, `planning`, `security_review`…) a partir de uma rota com primário, fallback e orçamento. Falha recuperável avança na cadeia; falha de autenticação ou permanente aborta.
Fonte: `docs/agents.md` ("Router + fallback").

**Sensor** — verificação determinística que decide se o trabalho de um agente (ou de uma pessoa) é aceitável. Nenhum sensor chama LLM. O resultado vai para `sensor_results` e para `.harness/artifacts/sensors/<run_id>/<id>.log`.
Contraexemplo: o crítico (`internal/critic`) usa outro agente para revisar o diff; isso é revisão, não sensor.
Fonte: `docs/sensors.md` ("Sensors", "Lifecycle"), `ARCHITECTURE.md` ("Dataflow per command").

**Rule pack** — conjunto de sensores por stack (Go, Node/React, Ruby/Rails, Python, Rust, Docker) somado aos sensores universais pelo `sensors.Catalog(profile)`.
Fonte: `docs/sensors.md` ("Per-stack rule packs"), `HARNESSX-MASTER-PLAN.md` §10.

**Spec** — contrato escrito antes do código, em `.harness/artifacts/specs/<id-ou-slug>.md`, com problema, escopo, regras, plano de teste, critérios de aceite e rollback. Gerada por `harness feature` (ID ULID) ou `harness spec init --name <slug>`.
Contraexemplo: um brief do kit (`.rogp-orca/briefs/`) descreve uma entrega para a sessão; não substitui a spec que o projeto exige para mudar comportamento.
Fonte: `docs/spec-driven-development.md`, `CLAUDE.md` ("Never").

**Plano como contrato (plan contract)** — `harness plan write` materializa arquivos, invariantes, comandos de validação e risco de uma mudança; `harness plan check` e o sensor `plan_scope` aplicam o plano antes do commit.
Fonte: `README.md` ("What you get out of the box", "Quick start").

**Autonomia (autonomy)** — política que define o que um agente pode executar sem aprovação (`ask`, `strict`, `safe_execute`…). O padrão de `harness do` é `safe_execute`; sem `--apply` a execução fica em modo seco.
Fonte: `docs/COMMANDS.md` (`harness do`, `harness autonomy`).

**HITL** — aprovação humana obrigatória para mudança arriscada, registrada em log de auditoria (por exemplo `harness evolve promote --hitl`).
Fonte: `README.md` (tabela "Property the paper requires"), `HARNESSX-MASTER-PLAN.md` §2.

**Run** — uma execução registrada sob `.harness/runs/<run-id>/`, com artefatos e estado compartilhado. A memória do projeto só pode ser promovida com `evidence_run_id` e confiança ≥ 0,4.
Fonte: `ARCHITECTURE.md` ("Persistence layout"), `CLAUDE.md` ("Never").

## Termos que colidem com o kit de contexto

**Context pack (HarnessX)** — pacote mínimo de contexto que `internal/context.Build` monta para um agente (git, ripgrep, LSP, AST, grafo de dependências, memória), com cache por `sha256(tarefa + perfil + provedores + HEAD)`. Comando: `harness context build`.
Contraexemplo: `python3 .rogp-orca/tools/rogp_context.py pack <tarefa>` é o pacote do kit para a *sessão do agente que trabalha no repositório*. Não altera nem substitui `internal/context`.
Fonte: `docs/context-engineering.md`, `.rogp-orca/procedures/CONTEXT_ENGINE.md`.

**Memória (HarnessX)** — entradas de longo prazo em `.harness/memory/`, com taxonomia de cinco tipos e regra de promoção por evidência.
Contraexemplo: `rogp_context.py memory write` grava memória da sessão de trabalho no índice derivado do kit, fora do Git; não toca `.harness/`.
Fonte: `HARNESSX-MASTER-PLAN.md` §12, `ARCHITECTURE.md` ("Persistence layout").

**Checkpoint (HarnessX)** — estado de `harness loop` em `.harness/runs/_loop/<id>/state.json`, retomado com `harness loop resume <id>`.
Contraexemplo: o checkpoint do kit é um Markdown versionado em `.rogp-orca/state/<id>.md`, com o bloco "## Evidência" usado no handoff entre sessões.
Fonte: `ARCHITECTURE.md` ("harness loop"), `.rogp-orca/decisions/CONTEXT-005-checkpoint-evidencia.md`.

## Processo

**Fase (phase)** — bloco do plano mestre (Phase 0 a Phase 10, todas concluídas em 2026-06-14). Fronteira de fase é real: uma correção na fase 6 não traz trabalho da fase 8 junto.
Contraexemplo: os arquivos `scripts/e2e-phase11.sh` … `e2e-phase24.sh` continuam a numeração dos e2e depois da fase 10; não reabrem o checklist do §9.
Fonte: `HARNESSX-MASTER-PLAN.md` §9 e §17, `CONTRIBUTING.md` ("Phase boundaries").

**Wave e IDs F/P** — "Wave N" agrupa as correções de uma release no `CHANGELOG.md`; `F<n>` e `P<n>` identificam entregas, e as branches `feature/F<n>-…` e `feature/p<n>-…` seguem esse ID.
Fonte: `CHANGELOG.md` (ex.: "v0.154.0 — Wave 28 … (F120 + F121)"), branches remotas `feature/F81-chat-real` … `feature/F112-onboarding-wizard`.

**CI local** — `make ci` (lint, `make check`, gates de cobertura, testes de shell, todos os e2e de fase e o e2e do tutorial). Não existe pipeline no GitHub Actions; o hook `pre-push` instalado por `make install-hooks` roda `make ci`. O PR carrega a evidência da execução local.
Contraexemplo: `make check` sozinho (vet + testes com `-race` + build) não é o gate de merge.
Fonte: `Makefile` (alvo `ci`), `CONTRIBUTING.md` ("TL;DR", "Branch protection").

**Bypass auditado** — `HARNESS_SKIP_CI=1` ou `HARNESS_SKIP_SPEC_GATE=1` só passam com `HARNESS_BYPASS_REASON`, e cada uso entra em `.harness/logs/gate-bypass.jsonl`.
Fonte: `CONTRIBUTING.md` ("Bypass guardrail").
