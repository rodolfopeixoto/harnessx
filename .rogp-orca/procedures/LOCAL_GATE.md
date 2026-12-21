# Portão local

Regra dos projetos ROGP: nada roda no GitHub Actions. Testes automáticos, lint de tudo, checagem de tipos e análise de segurança rodam na máquina de quem trabalha, sempre, por um comando único e pelos hooks do Git. Projeto sem teste automático é pendência, nunca passa em silêncio.

Interface única: `python3 .rogp-orca/tools/verify.py` (na linha de comando, nos hooks e na ferramenta MCP `run_verification` do servidor `rogp-context`). As decisões estão em [GATE-001](../decisions/GATE-001-portao-local.md), [GATE-002](../decisions/GATE-002-ferramentas.md), [GATE-003](../decisions/GATE-003-ruby-gerenciado.md) e [GATE-004](../decisions/GATE-004-trivy-iac-e-imagem.md).

## Uso diário

| Preciso de | Comando |
|---|---|
| Verificar tudo antes de dizer que terminei | `python3 .rogp-orca/tools/verify.py` |
| Ver o que rodaria, sem executar | `python3 .rogp-orca/tools/verify.py plan` |
| Saber o que falta no projeto (sem alterar nada) | `python3 .rogp-orca/tools/verify.py check` |
| Instalar ferramentas, hooks e configs de lint | `python3 .rogp-orca/tools/verify.py setup` |
| Saber se o último resultado vale para a árvore atual | `python3 .rogp-orca/tools/verify.py status` |
| Ver a saída de todos os passos | `python3 .rogp-orca/tools/verify.py --verbose` |
| Parar no primeiro erro | `python3 .rogp-orca/tools/verify.py --fail-fast` |
| Escanear a imagem da release e gerar o SBOM (fora do portão) | `python3 .rogp-orca/tools/verify.py image <imagem>` |

A saída mostra cada passo como `ok` ou `FALHOU`, com o fim da saída da ferramenta. O log completo de cada passo fica em `<git-path>/rogp-context/gate/runs/<data>/`, fora do Git. O comando sai com 0 só quando todos os passos passam.

## O que roda e em que ordem

Ordem fixa: dependências (quando faltam), testes, lint, tipos, segurança. Uma falha não interrompe os passos seguintes, a menos que você use `--fail-fast`. Assim uma rodada mostra todos os problemas.

| Estágio | Quando roda | O que verifica |
|---|---|---|
| `pre-commit` | hook do Git, a cada commit | espaços e marcadores de conflito, lint dos arquivos preparados, Dockerfile preparado, segredos do que foi preparado |
| `pre-push` | hook do Git, a cada push | tudo do `full`, com segredos só nos commits enviados |
| `full` | `verify.py` sem argumentos, agentes, MCP | testes, lint de todas as linguagens, tipos, segredos no histórico da branch atual e na árvore, SAST, dependências, Dockerfile e IaC (`trivy config`) |

O gitleaks varre só o que vai ser publicado: no `pre-push`, os commits enviados em relação ao remoto; no `full`, o histórico da branch atual (`HEAD`). Refs internas como `refs/orca/*`, o stash e branches de outras sessões ficam de fora, para que um segredo fora do que será enviado nunca force `--no-verify`.

O `pre-push` valida a árvore atual. Ele recusa o push quando a revisão enviada não é o HEAD ou quando há alterações não commitadas em arquivos rastreados, porque o resultado não corresponderia ao que vai ser publicado.

| Linguagem | Testes | Lint | Tipos | Segurança específica |
|---|---|---|---|---|
| Python | pytest (se configurado) ou unittest | ruff | mypy ou pyright, se configurados | regras Python do opengrep; osv-scanner nos requirements e lockfiles |
| JavaScript e TypeScript | script `test` do package.json | ESLint do projeto ou Biome | script `typecheck`/`check`, ou `tsc --noEmit` | regras JS/TS do opengrep; osv-scanner no lockfile |
| Go | `go test ./...` em cada módulo | golangci-lint (inclui staticcheck, govet, errcheck e gofmt) | compilação dos testes | govulncheck; regras Go do opengrep; osv-scanner no go.mod |
| Rust | `cargo test` | `cargo clippy -D warnings` e `cargo fmt --check` | compilação | osv-scanner no Cargo.lock |
| Ruby | rspec ou `rake test` | RuboCop ou Standard do Gemfile, com `bundle`; senão `ruby -wc` e RuboCop do Ruby fixado pelo portão | — | regras Ruby do opengrep; osv-scanner no Gemfile.lock |
| Shell | — | shellcheck | — | regras Bash do opengrep |
| Docker | — | — | — | hadolint; `trivy config` só no que o hadolint não tem (imagem sem `USER` não root, DS-0017, DS-0030) |
| Terraform, Kubernetes, Helm, Compose | — | `fmt -check` do `terraform` ou `tofu` do PATH que atende ao `required_version`; senão o OpenTofu fixado | — | regras de IaC do opengrep; `trivy config` (checagens embutidas e, no Compose, as políticas `ROGP-COMPOSE-*` do kit), reprovando em HIGH e CRITICAL |
| YAML, JSON, TOML, Markdown | — | yamllint, JSON válido, TOML válido, rumdl | — | — |
| Todas | — | — | — | gitleaks (segredos) |

## Como o portão descobre o projeto

O portão olha só arquivos do Git, rastreados ou novos e não ignorados. Ele ignora só o código do kit (`.rogp-orca/tools/`), que é verificado no portão do próprio kit. O resto de `.rogp-orca/`, como estado, negócio, documentos e testes do projeto, passa pelo portão como qualquer arquivo do projeto. A precedência evita rodar a mesma coisa duas vezes.

1. `gate.json` do projeto manda na fase em que declara comandos.
2. Alvos do Makefile: `make test`, `make lint`, `make typecheck`.
3. Scripts do package.json: `test`, `lint`, `typecheck` (ou `check` quando chama `tsc`), `audit` e `security`.
4. O que a linguagem oferece: pytest ou unittest, `go test`, `cargo test`, rspec.

Um comando de lint do projeto só cobre uma linguagem quando chama um linter conhecido dela, como palavra inteira, inclusive pelos scripts do package.json que ele chama (`npm run lint:js`, `run-s lint:*`). Por exemplo, `eslint`, `biome lint`/`check`/`ci`, `oxlint`, `xo`, `standard` e `next lint` cobrem JS e TS, e `ruff` cobre Python. `tsc --noEmit` é checagem de tipos, não lint: um script `lint` que só roda `tsc` não cobre JS nem TS, e o portão completo roda o Biome do kit, o mesmo que o pre-commit roda nos arquivos preparados. As outras linguagens recebem o linter do kit. Ele usa a configuração do projeto quando existe e, senão, a padrão do kit. O `setup` grava essa configuração padrão na raiz (`ruff.toml`, `.yamllint.yaml`, `.rumdl.toml`, `biome.json`, `.golangci.yml`, `.rubocop.yml`) só quando a linguagem existe, o projeto não tem configuração equivalente e nenhum lint do projeto (gate.json, `make lint`, script `lint`) cobre a linguagem, pela mesma regra de cobertura do portão. Ele nunca sobrescreve.

Projeto Node sem `node_modules` instala as dependências pelo lockfile congelado (`pnpm install --frozen-lockfile`, `npm ci` etc.) antes dos testes. Sem lockfile, o setup acusa pendência.

## gate.json

Opcional, em `.rogp-orca/gate.json` ou na raiz. Todos os campos são opcionais.

```json
{
  "tests": {"commands": ["pnpm test", "python3 -m unittest discover -s pricing"]},
  "lint": {"commands": ["pnpm lint"], "covers": ["javascript", "typescript"]},
  "types": {"commands": ["pnpm check"]},
  "security": {"commands": ["pnpm audit --prod"]},
  "advisory": {"commands": ["python3 maintenance/check_sources.py"]},
  "exclude": ["vendor/**", "fixtures/**"],
  "skip": ["lint:markdown"]
}
```

- `commands` substitui a detecção daquela fase pelo comando do projeto (shell, na raiz).
- `covers` diz quais linguagens o lint do projeto já cobre. Sem esse campo, o portão deduz pelos nomes das ferramentas.
- `advisory` roda por último e informa sem reprovar. Serve para conferências que dependem de terceiros, como mudanças em referências externas.
- `exclude` tira caminhos de lint, SAST e detecção de linguagem. Os segredos continuam varrendo tudo.
- `skip` pula passos pelo ID mostrado em `plan`. Segurança e a falta de testes não podem ser puladas: o portão recusa.

## Ferramentas fixadas

As versões e os sha256 ficam em `tools/local_gate/tools-lock.json`. A instalação é por máquina, em `~/.cache/rogp-gate` (ou `ROGP_GATE_HOME`), e vale para todos os projetos e worktrees, na VPS Linux e no Mac (x86_64 e arm64).

- **Binários:** gitleaks, opengrep, osv-scanner, hadolint, shellcheck, golangci-lint, OpenTofu (`tofu`), Trivy e biome. Saem das releases fixadas e só ficam executáveis depois de conferido o sha256. O `tofu` só é instalado em projeto com `.tf`. O Trivy só é instalado em projeto com Dockerfile, Compose, manifests do Kubernetes, chart Helm ou Terraform, ou no primeiro `verify.py image`.
- **Trivy no portão (`security:iac`, no `full` e no `pre-push`):** analisa uma cópia só dos arquivos do Git e roda sem rede: as checagens vêm embutidas no binário fixado, e um módulo Terraform remoto nunca é baixado. As variáveis `TRIVY_*` e `GIT_*` do ambiente não passam para o processo, e a telemetria fica desligada. As checagens de Dockerfile que o hadolint já tem ficam de fora, para o mesmo achado não reprovar duas vezes (GATE-004).
- **Venv próprio:** ruff, yamllint e rumdl, instalados com `--require-hashes --no-deps --only-binary=:all:`.
- **Ruby e RuboCop:** Ruby portátil (jdx/ruby no Linux, rv-ruby no macOS), instalado em `ruby/` do cache. O RuboCop, os plugins `rubocop-rails`, `rubocop-rspec`, `rubocop-performance`, `rubocop-rake`, `rubocop-capybara`, `rubocop-factory_bot` e `rubocop-rspec_rails` e as dependências entram como `.gem` conferidos pelo sha256 do lock. Os plugins carregam por `require:` ou `plugins:`, inclusive de `.rubocop.yml` aninhada. Outro plugin reprova o `lint:ruby` com o nome dele: para usá-lo, ponha-o no Gemfile e use o RuboCop do projeto (`bundle`). Sem `.rubocop.yml` na raiz, o padrão do kit entra como config de usuário do RuboCop, e as configs aninhadas continuam valendo. Só é instalado quando o projeto tem arquivos Ruby e não tem RuboCop ou Standard no Gemfile com `bundle` no PATH. Sem rede e sem cache, o passo falha e pede `verify.py tools install`. Com cache, roda offline.
- **govulncheck:** `go install` da versão fixada, com o checksum conferido no sumdb do Go. É instalado só em projeto Go.
- **Regras do opengrep:** saem de um commit fixo do semgrep-rules conferido por sha256. Só entram as regras de segurança, sem as de auditoria (`metadata.subcategory: audit`, de baixa confiança, também fora das pastas `audit`). Quando o filtro muda, o cache de regras é refeito na próxima execução.
- **Base de vulnerabilidades do osv-scanner:** é dado, não ferramenta. É atualizada quando tem mais de 24 h e há rede. Sem rede, o portão usa o cache e avisa a idade. Sem rede e sem cache, o passo falha. A base de um ecossistema que aparece depois (por exemplo, um `Gemfile.lock` num projeto que só tinha npm) é baixada antes de valer o resultado, mesmo que os outros ecossistemas já tenham achados. Se algum lockfile ficar sem auditoria por falta da base, o passo reprova e diz qual ecossistema faltou, qualquer que seja o código de saída do osv-scanner.
- **Bases do Trivy (só no `verify.py image`):** são dado, como a do osv-scanner. A base de vulnerabilidades (1,9 GB) é atualizada quando tem mais de 24 h e há rede. Sem rede, o comando usa o cache e avisa a idade. Sem rede e sem cache, falha. A base Java (1,6 GB) só é baixada quando uma imagem com JAR a pede e depois segue a mesma regra.

Depois de instalado, tudo roda offline, exceto o govulncheck, que consulta vuln.go.dev. Sem rede, ele avisa, e as dependências Go seguem auditadas offline pelo osv-scanner.

Para atualizar as versões, rode `python3 maintenance/lock_gate_tools.py --check` no kit. O script aplica uma quarentena de 7 dias para releases novas, inclusive do Ruby, de cada gem e do OpenTofu. Depois rode `python3 maintenance/lock_gate_tools.py`, a suíte do kit pelo portão e o PR.

## Hooks e agentes

- **Git:** o `setup` instala `pre-commit` e `pre-push` com um bloco marcado logo depois do `#!`, antes de qualquer `exit` do projeto. O autosetup dos hooks post-merge, post-checkout e post-rewrite reinstala o bloco depois de cada atualização do kit. Com `core.hooksPath` versionado (Husky, lefthook, `.githooks`), o kit não altera os arquivos do projeto: `setup --check` acusa pendência e mostra o bloco a acrescentar.
- **Hook sem verify.py:** os hooks valem para o repositório inteiro. Cada worktree decide pelo seu manifesto rastreado (`.consumer-kit.json`). Se ele lista `tools/verify.py` ou `tools/local_gate/` (ou o Git rastreia esses arquivos) e o `verify.py` não existe, a instalação está quebrada e o hook reprova: reinstale com `setup_project.py` ou restaure o arquivo. Numa branch com o kit numa revisão anterior ao portão (manifesto sem ele) ou sem kit nenhum, o hook avisa (`portão NÃO executado`) e deixa seguir; para a branch passar pelo portão, atualize o kit nela com `setup_project.py <projeto> --upgrade-from <revision do manifesto>`. Dentro dos hooks, o `GIT_DIR` que o Git exporta é descartado depois de achar a raiz, para o portão e o autosetup enxergarem a worktree certa, inclusive em worktree ligada.
- **Agentes:** Claude Code, Codex, Gemini CLI e Antigravity recebem no início da sessão a regra de rodar o portão. No fim do turno, se há alterações ou commits não enviados que o portão ainda não aprovou, o hook pede ao agente que rode `verify.py` e corrija as falhas: Stop com `block` no Claude e no Codex, AfterAgent com `deny` no Gemini, Stop com `continue` no Antigravity. O pedido sai uma vez por estado da árvore e por sessão.
- **MCP:** `run_verification` roda o portão (`stage`, `fail_fast`, `plan`). `verification_status` diz se o último resultado vale para a árvore atual.
- **Evidência:** cada rodada grava uma entrada `gate` em `evidence.jsonl` do motor de contexto, com estágio, resultado, passos que falharam, HEAD e impressão digital da árvore. O próximo `checkpoint` traz essa entrada no bloco "## Evidência" e a usa como "Verificação" quando o agente não escreve uma.

`git commit --no-verify` e `git push --no-verify` desligam os hooks. Isso contraria a regra. Se precisar contornar uma falha, registre o motivo no checkpoint e corrija antes do próximo push.

## Falsos positivos

Justifique sempre, no próprio arquivo, por que o achado não se aplica.

| Ferramenta | Como dispensar um achado |
|---|---|
| opengrep | comentário `# nosemgrep: <id-da-regra>` na linha, com o motivo na linha anterior |
| gitleaks | impressão digital em `.gitleaksignore` (o relatório mostra), ou regra em `.gitleaks.toml` |
| osv-scanner | `[[IgnoredVulns]]` com `id`, `reason` e `ignoreUntil` em `osv-scanner.toml` |
| hadolint | `# hadolint ignore=DL3008` na linha anterior |
| Trivy (`security:iac` e `verify.py image`) | entrada em `.trivyignore` na raiz, com o motivo num comentário logo acima e o prazo em `exp:AAAA-MM-DD`, por exemplo `# Laboratório isolado até a migração para rootless` e, na linha seguinte, `ROGP-COMPOSE-001 exp:2027-03-31`. Entrada sem motivo ou sem prazo reprova o passo, e entrada vencida deixa o achado reprovar de novo. O `.trivyignore.yaml` não é lido. |
| ruff | `# noqa: <código>` |
| biome | `// biome-ignore lint/<grupo>/<regra>: <motivo>` |
| shellcheck | `# shellcheck disable=SC2086` |

## Pendências do setup --check

`setup_project.py --check` e `rogp_context.py setup --check` incluem as pendências do portão:

- ferramenta ausente ou com versão diferente do lock;
- hook pre-commit ou pre-push ausente;
- configuração de lint ausente para uma linguagem do projeto;
- `.github/workflows/` presente;
- projeto sem testes automáticos;
- linguagem sem lint;
- Node sem lockfile;
- configuração de lint idêntica a um padrão antigo do kit que a ferramenta fixada hoje rejeita.

## Configs padrão antigas

O setup nunca sobrescreve configuração do projeto, nem a que ele mesmo gravou. Quando o padrão do kit muda porque a versão fixada de uma ferramenta passou a rejeitá-lo, `setup --check` acusa o arquivo que ainda é idêntico ao padrão antigo. Para atualizar, edite o arquivo no projeto ou apague-o e rode `python3 .rogp-orca/tools/verify.py setup`, que grava o padrão atual.

- `biome.json` com `"linter": { "enabled": true, "rules": { "recommended": true } }`: o Biome 2.6 marca `recommended` como DEPRECATED e o `lint:js` roda com `--error-on-warnings`, então só esse aviso reprova o portão. Troque por `"rules": { "preset": "recommended" }` (o que `biome migrate --write` faz).

## Biome com decorators

Projetos com os decorators legados do TypeScript (NestJS, Vendure, TypeORM) ligam `experimentalDecorators` ou `emitDecoratorMetadata` em algum `tsconfig*.json`, na raiz ou num pacote do workspace. Para eles, o `biome.json` padrão (o que o `setup` grava e o que o portão usa do cache) traz dois ajustes:

- `"javascript": { "parser": { "unsafeParameterDecoratorsEnabled": true } }`: sem isso, `find(@Param("id") id: string)` é erro de parse ("Decorators are not valid here") e o parâmetro vira `noUnusedFunctionParameters`.
- `"style": { "useImportType": "off" }`: com `emitDecoratorMetadata`, a classe injetada no construtor precisa existir em tempo de execução. A troca por `import type` que a regra pede quebra a injeção de dependência.

Um projeto que já tem o `biome.json` padrão sem esses ajustes recebe a pendência no `setup --check`. Para atualizar, apague o arquivo e rode `python3 .rogp-orca/tools/verify.py setup`, ou acrescente os dois ajustes à mão.

## verificar-entrega

Quando usar: antes de declarar qualquer tarefa pronta, abrir PR ou passar a frente.

1. Rode `python3 .rogp-orca/tools/verify.py`. Em caso de dúvida sobre o que vai rodar, use antes `verify.py plan`.
2. Para cada `FALHOU`, leia o fim da saída e, se precisar, o log completo indicado. Corrija o código, não a regra. Dispensar um achado exige justificativa no arquivo (seção Falsos positivos).
3. Rode de novo até `Portão APROVADO`.
4. Registre o checkpoint. A entrada `gate` já está na evidência; cite o resumo em `--verification`.

Prova de aceite: `verify.py status` sai com 0, e o checkpoint mostra a entrada `gate` com `exit` 0 no HEAD atual.
Armadilhas: declarar pronto com o portão reprovado; usar `--no-verify`; criar workflow do GitHub Actions; silenciar uma regra sem justificativa.

## migrar-actions

Quando usar: `setup --check` acusou `.github/workflows/`, ou um projeto ainda depende de CI no GitHub.

1. Liste o que cada workflow faz: os passos `run:` e as actions usadas.

2. Para cada passo, ache o equivalente local:

   | No workflow | No portão local |
   |---|---|
   | `npm test`, `pytest`, `go test`, `cargo test` | detectado sozinho, ou `tests.commands` no gate.json |
   | `npm run lint`, `ruff`, `eslint`, `golangci-lint` | detectado sozinho (script `lint`, `make lint`), ou o linter do kit |
   | `tsc`, `mypy` | fase de tipos (script `typecheck` ou config do mypy) |
   | CodeQL, Semgrep, `npm audit`, Dependabot alerts, Trivy filesystem (`trivy fs`) | opengrep, osv-scanner, govulncheck e hadolint, já no portão |
   | Checkov, tfsec, KICS, `trivy config` | `security:iac` (`trivy config`), já no portão quando o projeto tem Dockerfile, Compose, Kubernetes, Helm ou Terraform |
   | Trivy de imagem (`trivy image`, `aquasecurity/trivy-action` com `scan-type: image`) | `python3 .rogp-orca/tools/verify.py image <imagem>` depois do build local, antes de publicar a imagem |
   | Geração de SBOM (`anchore/sbom-action`, `syft`, `trivy --format cyclonedx`) | o mesmo `verify.py image <imagem> --sbom <arquivo>`, que grava o SBOM CycloneDX |
   | gitleaks-action, secret scanning | gitleaks no pre-commit, no pre-push e no `full` |
   | verificação agendada de terceiros (cron) | `advisory.commands` no gate.json, ou automação local agendada |
   | build e deploy | fora do portão: comando documentado em `docs/MAP.md` e executado localmente |

3. Declare em `gate.json` o que não foi detectado sozinho e confirme com `verify.py plan`. O scan de imagem e o SBOM ficam fora do portão, no comando de release: construa a imagem localmente (`docker build -t app:1.0 .` ou `podman build`) e rode `python3 .rogp-orca/tools/verify.py image app:1.0 --sbom dist/app-1.0.cdx.json`. O comando só lê imagens locais, nunca baixa do registro. Sem Docker nem Podman, passe um tarball do `docker save` ou uma pasta ou tarball OCI. Ele sai com 0 quando a imagem é aprovada, 1 com achado HIGH ou CRITICAL e 2 quando não conseguiu escanear. Registre o comando no `docs/MAP.md`, junto do build e do deploy.

4. Rode `verify.py` até aprovar e remova `.github/workflows/` no mesmo PR.

5. Registre no PR a tabela workflow → passo do portão e a saída do `verify.py`.

Prova de aceite: `setup --check` sem a pendência de GitHub Actions e `verify.py` aprovado no PR que remove os workflows.
Armadilhas: remover o workflow sem levar a verificação para o portão; manter o workflow "desligado" no repositório.
