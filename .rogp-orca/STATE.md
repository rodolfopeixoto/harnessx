# Estado do HarnessX

Levantamento de 2026-12-20, feito no GitHub (`gh pr list`, `gh issue list`, `gh release list`) e no Git (`git ls-remote`, `git log`). Atualize ao abrir ou fechar uma frente e registre a evidência no checkpoint.

## Checkpoint ativo

- [state/adocao-kit-contexto-r2.md](state/adocao-kit-contexto-r2.md): adoção do kit de contexto do rogp-templates em `.rogp-orca/`, branch `chore/rogp-context-kit`.

## Frentes abertas

| Frente | Situação verificada | Próxima ação | Fonte |
|---|---|---|---|
| Adoção do kit de contexto | Branch `chore/rogp-context-kit` sobre `develop` (64e5598), perfis `software` + catálogo `harnessx` | Revisão e merge pelo dono | checkpoint acima |
| PR #16 `fix/profile-empty-envelope` | Aberto desde 2026-06-14, um commit (4284808), sem revisão; corrige a issue #1 (404 em `/api/profile` sem índice). Base `develop`, que foi reescrita depois | Rebase sobre o `develop` atual e `make ci`, ou fechar | `gh pr view 16` |
| Issues #1–#13 | Abertas desde 2026-06-14, sem atividade depois disso; prioridade alta só na #7 (brew tap + install.sh) | Triagem pelo dono | `gh issue list` |

## Fatos que afetam qualquer frente

- **História do `develop` reescrita.** `develop` tem 3 commits e começa num commit raiz, o squash do PR #292 (2026-07-11). Não há ancestral comum com `main` (588 commits, tag `v0.171.0`). Uma branch criada antes de 2026-07-11 não faz rebase direto sobre o `develop` atual. Fonte: `git rev-list --count origin/develop`, `git merge-base origin/main origin/develop`.
- **Versões divergentes.** A release mais nova é `v0.171.0` (2026-06-28). O topo do `CHANGELOG.md` é `v0.154.0`, e `Formula/harness.rb` declara `0.104.0`. Fonte: `gh release list`, `CHANGELOG.md`, `Formula/harness.rb`.
- **Branches antigas.** 82 branches remotas (fora `release/*`) não são ancestrais do `develop`. 49 tiveram PR mergeado por squash. 32 nunca tiveram PR (`feature/p36`…`p60`, `p95`…`p134`, `chore/style-fixes`, todas de 2026-06-14 a 06-16), e o `CHANGELOG.md` cita entregas P45–P47 dessa faixa. Lacuna: não foi verificado se o conteúdo dessas 32 já está no `develop`.
- **Toolchain e ambiente.** `go.mod` fixa `toolchain go1.26.5`. Com Go 1.27.5 local, `internal/audit` falha (`EOF` em `FileSink.List`). Com umask 077, `TestInstallPrePushHook_FreshRepo` falha (`want 755 got 700`). Com `GOTOOLCHAIN=go1.26.5` e umask 022, os dois pacotes passam. Fonte: execução local de 2026-12-20, descrita no checkpoint.
- **CI.** Não há GitHub Actions: o projeto usa CI local por desenho (`CONTRIBUTING.md`), e o PR leva a evidência de `make ci`.

## Lacunas

- Sem perfil no hub rogp-profiles (`no_profile`): público, posicionamento e métricas de adoção não estão registrados.
- Sem roadmap posterior à fase 10 além das issues #1–#13 e da issue #10 (proposta de "Phase 11").
