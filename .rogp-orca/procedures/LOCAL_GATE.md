# Portão local

Regra dos projetos ROGP: nada roda no GitHub Actions. Testes automáticos, lint de tudo, checagem de tipos e análise de segurança rodam na máquina de quem trabalha, sempre, por um comando único e pelos hooks do Git. Projeto sem teste automático é pendência, nunca passa em silêncio.

Interface única: `python3 .rogp-orca/tools/verify.py` (na linha de comando, nos hooks e na ferramenta MCP `run_verification` do servidor `rogp-context`). As decisões estão em [GATE-001](../decisions/GATE-001-portao-local.md), [GATE-002](../decisions/GATE-002-ferramentas.md), [GATE-003](../decisions/GATE-003-ruby-gerenciado.md), [GATE-004](../decisions/GATE-004-trivy-iac-e-imagem.md), [GATE-005](../decisions/GATE-005-dependencias-hooks-e-caminhos.md) e [GATE-006](../decisions/GATE-006-vez-prazos-e-orfaos.md).

## Uso diário

| Preciso de | Comando |
|---|---|
| Verificar tudo antes de dizer que terminei | `python3 .rogp-orca/tools/verify.py` |
| Ver o que rodaria, sem executar | `python3 .rogp-orca/tools/verify.py plan` |
| Saber o que falta no projeto (sem alterar nada) | `python3 .rogp-orca/tools/verify.py check` |
| Instalar ferramentas, hooks e configs de lint | `python3 .rogp-orca/tools/verify.py setup` |
| Instalar também as dependências do projeto que faltam | `python3 .rogp-orca/tools/verify.py setup --deps` |
| Saber se o último resultado vale para a árvore atual | `python3 .rogp-orca/tools/verify.py status` |
| Ver a saída de todos os passos | `python3 .rogp-orca/tools/verify.py --verbose` |
| Parar no primeiro erro | `python3 .rogp-orca/tools/verify.py --fail-fast` |
| Rodar outra carga pesada (build, E2E, Lighthouse) | `python3 .rogp-orca/tools/verify.py heavy -- <comando>` |
| Ver quem roda e quem espera na máquina | `python3 .rogp-orca/tools/verify.py queue` |
| Escanear a imagem da release e gerar o SBOM (fora do portão) | `python3 .rogp-orca/tools/verify.py image <imagem>` |

A saída mostra cada passo como `ok` ou `FALHOU`, com o fim da saída da ferramenta. O log completo de cada passo fica em `<git-path>/rogp-context/gate/runs/<data>/`, fora do Git. O comando sai com 0 só quando todos os passos passam.

## O que roda e em que ordem

Ordem fixa: dependências (quando faltam), testes, lint, tipos, segurança. Uma falha não interrompe os passos seguintes, a menos que você use `--fail-fast`. Assim uma rodada mostra todos os problemas. A exceção são as [dependências do projeto](#dependências-do-projeto): sem elas, o portão para antes das etapas.

| Estágio | Quando roda | O que verifica |
|---|---|---|
| `pre-commit` | hook do Git, a cada commit | espaços e marcadores de conflito, lint dos arquivos preparados, Dockerfile preparado, segredos e caminhos da máquina no que foi preparado |
| `pre-push` | hook do Git, a cada push | tudo do `full`, com segredos só nos commits enviados |
| `full` | `verify.py` sem argumentos, agentes, MCP | testes, lint de todas as linguagens, tipos, segredos no histórico da branch atual e na árvore, SAST, dependências, Dockerfile e IaC (`trivy config`) |

O gitleaks varre só o que vai ser publicado: no `pre-push`, os commits enviados em relação ao remoto; no `full`, o histórico da branch atual (`HEAD`). Refs internas como `refs/orca/*`, o stash e branches de outras sessões ficam de fora, para que um segredo fora do que será enviado nunca force `--no-verify`. Em repositório raso, o `full` reprova o histórico: veja [Repositório raso](#repositório-raso).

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
| Todas | — | — | — | gitleaks (segredos); caminhos absolutos da máquina |

## Vez na máquina

O portão carrega a máquina inteira. Por isso `full` e `pre-push` entram sozinhos numa fila, única por usuário e comum a todos os projetos e worktrees. O padrão é uma carga por vez, na ordem de chegada. `verify.py image`, `verify.py setup --deps` e `verify.py heavy` usam a mesma fila.

- **Carga fora do portão:** `python3 .rogp-orca/tools/verify.py heavy -- pnpm build` espera a vez, roda o comando na pasta atual e sai com o código dele. O comando não tem terminal interativo, mas lê a entrada que vier por pipe. `--timeout SEGUNDOS`, antes do `--`, troca o prazo. Prazo vencido sai com 124.
- **Durante a espera:** o portão mostra a posição e quem está rodando, ao entrar na fila e a cada 30 s. `verify.py queue` mostra projeto, PID, comando e tempo de cada um; `--json` dá o mesmo para programas.
- **`pre-commit` não espera:** ele só olha os arquivos preparados e termina em segundos. Roda na hora, com prioridade baixa e o mesmo limite de paralelismo.
- **Chamada aninhada:** um hook ou `verify.py` chamado por um comando que já tem a vez usa a mesma vez, sem esperar.
- **Push com fila longa:** o Git abre a conexão antes do hook, e o servidor pode derrubá-la durante a espera. `python3 .rogp-orca/tools/verify.py heavy -- git push` espera primeiro e só depois conecta.
- **Se o dono morre:** a vez é solta pelo sistema, inclusive com SIGKILL. Um guardião encerra antes os processos que ficaram, para a próxima carga não rodar junto com eles. Não há trava velha a apagar.
- **Depois da espera:** o `pre-push` confere de novo se a árvore é a que vai ser enviada.

A fila fica em `~/.local/state/rogp-gate`, na pasta pessoal do cadastro do sistema, mesmo que `HOME` ou `XDG_STATE_HOME` apontem para outro lugar. Se a pasta não puder ser usada, o portão reprova e diz o que fazer; ele nunca segue sem a fila. Não aponte projetos para pastas diferentes, porque cada pasta é uma fila separada.

| Variável | gate.json | Padrão |
|---|---|---|
| `ROGP_GATE_LOCK_DIR` | `queue.dir` | `~/.local/state/rogp-gate` |
| `ROGP_GATE_SLOTS` | `queue.slots` | 1 carga por vez |
| `ROGP_GATE_JOBS` | `limits.jobs` | metade dos núcleos, dividida por `slots` |

A variável vale mais que o gate.json e é o lugar da política da máquina. O limite de cargas é o de quem quer entrar: um projeto com 1 só entra com a máquina livre, mas outro com 2 pode entrar ao lado dele.

**Prioridade e paralelismo.** Tudo roda com `nice` 10 e, no Linux com `ionice`, com a menor prioridade de disco do best-effort. O limite de paralelismo chega às ferramentas do kit (opengrep, golangci-lint) e às que leem o ambiente: Go, Cargo, testes do Rust, ruff, Biome, rumdl e `pytest -n auto`. Uma variável que você já definiu não é trocada. Vitest, Jest, Playwright e os testes do Rails ficam de fora: a variável deles vale mais que a configuração do projeto e religaria o paralelismo de uma suíte serial. Nesses casos, use `$ROGP_GATE_JOBS` no comando do projeto, como `vitest run --maxWorkers=$ROGP_GATE_JOBS`.

### Transição do flock

Antes da v0.8.0, cada worker envolvia o comando em `flock <arquivo>`. As duas formas convivem sem travar uma à outra: `flock <arquivo> python3 .rogp-orca/tools/verify.py` pega a trava antiga, depois espera a vez, e o portão nunca pede a trava antiga. A ordem é sempre a mesma.

1. Atualize o kit nos projetos. Desde então o portão se serializa sozinho.
2. Troque `flock <arquivo> python3 .rogp-orca/tools/verify.py` por `python3 .rogp-orca/tools/verify.py`, e `flock <arquivo> <comando>` por `python3 .rogp-orca/tools/verify.py heavy -- <comando>`, nas instruções, scripts e hooks do projeto.
3. Quando ninguém mais citar o arquivo antigo, apague-o.

Até o passo 2 terminar, um `flock <arquivo> <comando>` que não chama o `verify.py` não vê a fila nova e pode rodar junto com ela. Nunca ponha o `flock` por dentro da vez: na ordem trocada, os dois lados esperam um pelo outro. O `heavy` recusa um comando que começa com `flock`; escondido num script, só o prazo desfaz o impasse.

## Prazos e encerramento

Cada passo tem um prazo, e a rodada tem outro. O tempo na fila não conta. O padrão é 1 h por passo e 2 h no total, folgado de propósito: serve para soltar um passo preso, não para cobrar velocidade.

- **Prazo do passo:** o passo reprova com `Prazo do passo vencido`, e os seguintes ainda rodam.
- **Prazo total:** o passo em andamento reprova, e o resto fica como `não executado`. Se só faltava o `advisory`, que não reprova, o resultado se mantém.
- **Encerramento:** o grupo inteiro de processos recebe TERM e, 10 s depois, KILL, junto com os descendentes que tenham aberto sessão própria. O log guarda o que o passo escreveu até ali.
- **Ctrl-C, TERM e HUP:** encerram da mesma forma, sem gravar resultado, e saem com 130, 143 e 129.
- **Processo deixado em segundo plano:** quando o comando de um passo termina, o que ficou no grupo dele é encerrado depois de 1 s. Um serviço que se desligou do comando em sessão própria (daemon) continua, e não segura a vez.

O log de um passo em andamento fica em `<passo>.log.parcial`, na pasta da rodada. Se o portão for morto com SIGKILL, é esse arquivo que sobra.

## Como o portão descobre o projeto

O portão olha só arquivos do Git, rastreados ou novos e não ignorados. Ele ignora só o código do kit (`.rogp-orca/tools/`), que é verificado no portão do próprio kit. O resto de `.rogp-orca/`, como estado, negócio, documentos e testes do projeto, passa pelo portão como qualquer arquivo do projeto. A precedência evita rodar a mesma coisa duas vezes.

1. `gate.json` do projeto manda na fase em que declara comandos.
2. Alvos do Makefile: `make test`, `make lint`, `make typecheck`.
3. Scripts do package.json: `test`, `lint`, `typecheck` (ou `check` quando chama `tsc`), `audit` e `security`.
4. O que a linguagem oferece: pytest ou unittest, `go test`, `cargo test`, rspec.

Um comando de lint do projeto só cobre uma linguagem quando chama um linter conhecido dela, como palavra inteira, inclusive pelos scripts do package.json que ele chama (`npm run lint:js`, `run-s lint:*`). Por exemplo, `eslint`, `biome lint`/`check`/`ci`, `oxlint`, `xo`, `standard` e `next lint` cobrem JS e TS, e `ruff` cobre Python. `tsc --noEmit` é checagem de tipos, não lint: um script `lint` que só roda `tsc` não cobre JS nem TS, e o portão completo roda o Biome do kit, o mesmo que o pre-commit roda nos arquivos preparados. As outras linguagens recebem o linter do kit. Ele usa a configuração do projeto quando existe e, senão, a padrão do kit. O `setup` grava essa configuração padrão na raiz (`ruff.toml`, `.yamllint.yaml`, `.rumdl.toml`, `biome.json`, `.golangci.yml`, `.rubocop.yml`) só quando a linguagem existe, o projeto não tem configuração equivalente e nenhum lint do projeto (gate.json, `make lint`, script `lint`) cobre a linguagem, pela mesma regra de cobertura do portão. Ele nunca sobrescreve.

## Dependências do projeto

Antes das etapas, o portão confere se as dependências que o plano usa estão instaladas. Se falta alguma, ele reprova ali, sem rodar mais nada, e diz o comando exato. Por exemplo: ``Dependências Node ausentes em frontend: rode `cd frontend && pnpm install --frozen-lockfile` ``. O comando `python3 .rogp-orca/tools/verify.py setup --deps` instala todas as que faltam, sempre pelo lockfile. `verify.py setup --check` e `verify.py check` acusam as mesmas pendências. No `setup` do kit inteiro (`setup_project.py`, `rogp_context.py setup`), elas aparecem como aviso, porque são estado de cada worktree e não do kit.

| Ecossistema | Quando entra | Comando |
|---|---|---|
| Node | um passo roda pnpm, npm, yarn, bun, `npx` ou `node_modules/.bin` numa pasta com lockfile e dependências declaradas | `pnpm install --frozen-lockfile`, `npm ci`, `yarn install --frozen-lockfile` (`--immutable` no Yarn 2+), `bun install --frozen-lockfile` |
| Python | o portão roda pytest, unittest ou mypy, e falta o venv do uv, Poetry, PDM ou Pipenv, ou um pacote dos requirements | `uv sync --frozen`, `poetry install`, `pdm sync`, `pipenv sync --dev`, ou venv com `pip install -r` |
| Ruby | um passo roda `bundle exec`, e `bundle check` falha | `BUNDLE_FROZEN=true bundle install` |
| Go e Rust | faltam módulos ou crates no cache | o próprio portão roda `go mod download` ou `cargo fetch --locked` |

O portão também instala sozinho o `node_modules` da raiz, pelo lockfile. Se essa instalação falhar, ele para ali. Sem lockfile, o setup acusa pendência.

O portão descobre as pastas lendo os comandos do gate.json, do Makefile e dos scripts do package.json, e segue `cd`, `-C` e `--prefix`. Um lockfile que nenhum passo usa não é exigido. Um comando que instala as próprias dependências, como `test -d frontend/node_modules || npm ci --prefix frontend`, dispensa a pasta dele. O portão não lê por dentro um script do projeto (`scripts/ci.sh`): declare as pastas em `deps.paths`. Se uma dependência acusada não faz falta, pule o passo pelo ID, como `"skip": ["deps:node-frontend"]`.

## Caminhos da máquina

O passo `security:host-paths` reprova arquivo versionado com caminho absoluto da máquina: a pasta pessoal em Linux e macOS, `/srv`, `/Volumes` e as pastas temporárias, inclusive em `file://`. Ele mostra arquivo, linha e caminho. No `pre-commit`, olha só o que foi preparado.

O que não identifica a máquina já é exceção do kit:

- usuários de contêiner e nomes de exemplo, como `node`, `app`, `vscode` e `usuario`, e marcadores como `<usuario>` ou `$HOME`;
- pasta temporária em código e configuração, onde é caminho de execução. Em Markdown, texto, log, JSON, CSV e HTML ela reprova, porque ali costuma ser sobra da saída de um comando.

Para o resto, troque por caminho relativo, variável ou marcador. Se o caminho é mesmo do ambiente de execução, como o de um serviço na VPS, declare o arquivo em `host_paths.allow` no gate.json, com `path` (aceita glob) e `reason`. Uma entrada sem um dos dois é recusada. O `exclude` do gate.json também vale aqui.

Tudo o que o kit grava em `state/` passa antes pelo mesmo tipo de filtro: comandos, fim da saída dos testes, caminhos e o texto do checkpoint. Um checkpoint antigo, gravado antes do filtro, é acusado: corrija o arquivo, sem abrir exceção.

## gate.json

Opcional, em `.rogp-orca/gate.json` ou na raiz. Todos os campos são opcionais.

```json
{
  "tests": {"commands": ["pnpm test", "python3 -m unittest discover -s pricing"]},
  "lint": {"commands": ["pnpm lint"], "covers": ["javascript", "typescript"]},
  "types": {"commands": ["pnpm check"]},
  "security": {"commands": ["pnpm audit --prod"]},
  "advisory": {"commands": ["python3 maintenance/check_sources.py"]},
  "deps": {"paths": ["mobile"]},
  "host_paths": {"allow": [{"path": "deploy/*.service", "reason": "caminho do serviço na VPS"}]},
  "queue": {"slots": 1, "progress_seconds": 30},
  "limits": {"step_seconds": 1800, "total_seconds": 5400, "steps": {"tests:gate-1": 3600}, "grace_seconds": 10, "jobs": 4},
  "exclude": ["vendor/**", "fixtures/**"],
  "skip": ["lint:markdown"]
}
```

- `commands` substitui a detecção daquela fase pelo comando do projeto (shell, na raiz).
- `covers` diz quais linguagens o lint do projeto já cobre. Sem esse campo, o portão deduz pelos nomes das ferramentas.
- `advisory` roda por último e informa sem reprovar. Serve para conferências que dependem de terceiros, como mudanças em referências externas.
- `deps.paths` acrescenta pastas cujas [dependências](#dependências-do-projeto) o portão deve conferir.
- `host_paths.allow` lista os arquivos que podem ter [caminho da máquina](#caminhos-da-máquina), com o motivo.
- `queue` ajusta a [vez na máquina](#vez-na-máquina): `slots`, `dir` (absoluto ou com `~`) e `progress_seconds`, o intervalo das mensagens de espera.
- `limits` ajusta os [prazos](#prazos-e-encerramento) em segundos, com exceções por ID de passo em `steps`, a tolerância entre TERM e KILL em `grace_seconds` e o paralelismo em `jobs`. Campo desconhecido em `queue` ou `limits` é recusado.
- `exclude` tira caminhos de lint, SAST, caminhos da máquina e detecção de linguagem. Os segredos continuam varrendo tudo.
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

- **Git:** o `setup` instala `pre-commit` e `pre-push` com um bloco marcado logo depois do `#!`, antes de qualquer `exit` do projeto. O autosetup dos hooks post-merge, post-checkout e post-rewrite reinstala o bloco depois de cada atualização do kit. Com `core.hooksPath` versionado (`.githooks`), o kit não altera os arquivos do projeto: `setup --check` acusa pendência e mostra o bloco a acrescentar. Com lefthook, husky ou pre-commit, veja [Ferramentas de hooks](#ferramentas-de-hooks).
- **Pasta sem Git:** os hooks não se aplicam, e o `setup` diz isso como aviso, sem pendência. Rode `verify.py` à mão. O portão lista os arquivos da pasta sem `.git`, dependências, caches de ferramentas e `.rogp-orca/.cache` (checkpoints, logs e backups do kit). O `biome.json` padrão é gravado com `vcs` desligado, e o `lint:js` passa `--vcs-enabled=false` quando também não há `.gitignore`.
- **Hook sem verify.py:** os hooks valem para o repositório inteiro. Cada worktree decide pelo seu manifesto rastreado (`.consumer-kit.json`). Se ele lista `tools/verify.py` ou `tools/local_gate/` (ou o Git rastreia esses arquivos) e o `verify.py` não existe, a instalação está quebrada e o hook reprova: reinstale com `setup_project.py` ou restaure o arquivo. Numa branch com o kit numa revisão anterior ao portão (manifesto sem ele) ou sem kit nenhum, o hook avisa (`portão NÃO executado`) e deixa seguir; para a branch passar pelo portão, atualize o kit nela com `setup_project.py <projeto> --upgrade-from <revision do manifesto>`. Dentro dos hooks, o `GIT_DIR` que o Git exporta é descartado depois de achar a raiz, para o portão e o autosetup enxergarem a worktree certa, inclusive em worktree ligada.
- **Agentes:** Claude Code, Codex, Gemini CLI e Antigravity recebem no início da sessão a regra de rodar o portão. No fim do turno, se há alterações ou commits não enviados que o portão ainda não aprovou, o hook pede ao agente que rode `verify.py` e corrija as falhas: Stop com `block` no Claude e no Codex, AfterAgent com `deny` no Gemini, Stop com `continue` no Antigravity. O pedido sai uma vez por estado da árvore e por sessão.
- **MCP:** `run_verification` roda o portão (`stage`, `fail_fast`, `plan`). `verification_status` diz se o último resultado vale para a árvore atual.
- **Evidência:** cada rodada grava uma entrada `gate` em `evidence.jsonl` do motor de contexto, com estágio, resultado, passos que falharam, HEAD e impressão digital da árvore. O próximo `checkpoint` traz essa entrada no bloco "## Evidência" e a usa como "Verificação" quando o agente não escreve uma.

### Ferramentas de hooks

lefthook, husky e pre-commit reescrevem os hooks do Git, e o bloco do kit sumia sem aviso. Por isso, `verify.py hooks install` (e o `setup`) registra o portão na config da ferramenta, que é versionada com o projeto. Versione a mudança.

| Ferramenta | Registro |
|---|---|
| lefthook | `extends` do `lefthook.yml` com `tools/local_gate/lefthook.json`. O arquivo também liga `assert_lefthook_installed`: sem o lefthook na máquina, o hook reprova em vez de passar calado. No escopo local, o registro vai para `lefthook-local.yml`, fora do Git. |
| husky | bloco do kit em `.husky/pre-commit` e `.husky/pre-push` |
| pre-commit (3.2 ou mais novo) | `repo: local` no início de `.pre-commit-config.yaml`, com um hook por estágio |

Se os hooks da ferramenta ainda não estão instalados, o kit os instala quando ela existe na máquina e não há outro hook no lugar. Sem ela, o bloco no hook do Git protege até lá. Quando a config está num formato que o kit não edita (TOML, JSON ou `extends` numa linha só), fica a pendência com o trecho a acrescentar.

`setup --check` acusa, e toda rodada do portão avisa no fim, quando um hook não chega ao portão: `o hook pre-push não chama o portão`. Para restaurar, rode `python3 .rogp-orca/tools/verify.py hooks install`.

O pre-commit só informa a primeira referência de um `git push` com várias. Envie uma branch por vez.

`git commit --no-verify` e `git push --no-verify` desligam os hooks. Isso contraria a regra. Se precisar contornar uma falha, registre o motivo no checkpoint e corrija antes do próximo push.

## Repositório raso

Num clone raso (`git clone --depth`, `git rev-parse --is-shallow-repository` responde `true`), o histórico anterior ao commit raso não está no repositório. O gitleaks só veria a partir dele e aprovaria um segredo antigo sem dizer nada. Por isso, no estágio `full`, `security:secrets-history` reprova com a mensagem `Repositório raso (clone com --depth)`, sem aprovar com aviso. Rode `git fetch --unshallow` e o portão de novo. `verify.py check` lista a mesma pendência, e `verify.py status` mostra `"shallow": true` e sai com 1.

O `pre-push` não muda: ele varre só os commits enviados, que estão todos no clone. O que fica abaixo do commit raso veio do remoto e já está publicado. Os outros passos do portão leem a árvore e o índice, não o histórico.

## Falsos positivos

Justifique sempre, no próprio arquivo, por que o achado não se aplica.

| Ferramenta | Como dispensar um achado |
|---|---|
| opengrep | comentário `# nosemgrep: <id-da-regra>` na linha, com o motivo na linha anterior |
| gitleaks | impressão digital em `.gitleaksignore` (o relatório mostra), ou regra em `.gitleaks.toml` |
| osv-scanner | `[[IgnoredVulns]]` com `id`, `reason` e `ignoreUntil` em `osv-scanner.toml` |
| hadolint | `# hadolint ignore=DL3008` na linha anterior |
| Trivy (`security:iac` e `verify.py image`) | por arquivo, em `.trivyignore.yaml` na raiz (formato do Trivy): cada entrada com `id`, `paths` e `statement`, e a dispensa vale só para os arquivos de `paths` (aceita glob, como `docker/*/Dockerfile`). O mesmo achado em outro arquivo continua reprovando. `expired_at: AAAA-MM-DD` é opcional e, vencido, deixa o achado reprovar de novo. Entrada sem `paths` ou sem `statement` reprova o passo. Para o repositório inteiro, entrada em `.trivyignore` na raiz, com o motivo num comentário logo acima e o prazo em `exp:AAAA-MM-DD`, por exemplo `# Laboratório isolado até a migração para rootless` e, na linha seguinte, `ROGP-COMPOSE-001 exp:2027-03-31`. Entrada sem motivo ou sem prazo reprova o passo, e entrada vencida deixa o achado reprovar de novo. Prefira a dispensa por arquivo. |
| ruff | `# noqa: <código>` |
| biome | `// biome-ignore lint/<grupo>/<regra>: <motivo>` |
| shellcheck | `# shellcheck disable=SC2086` |

Exemplo de `.trivyignore.yaml`: imagens que sobem como root de propósito, acertam o dono dos volumes no entrypoint
e depois trocam de usuário.

```yaml
misconfigurations:
  - id: DS-0002
    paths:
      - docker/postgres/Dockerfile
      - docker/minio/Dockerfile
    statement: >-
      A imagem base sobe como root para acertar o dono dos volumes no entrypoint
      e troca para o usuário do serviço antes de iniciá-lo.
```

O portão lê só `id`, `paths`, `statement` e `expired_at`, nas seções `misconfigurations`, `vulnerabilities`, `secrets` e
`licenses`; outro campo, outra seção ou indentação com tab reprovam com a linha do problema.

## Pendências do setup --check

`setup_project.py --check` e `rogp_context.py setup --check` incluem as pendências do portão:

- ferramenta ausente ou com versão diferente do lock;
- hook pre-commit ou pre-push ausente ou que não chama o portão, e portão não registrado no lefthook, husky ou pre-commit;
- dependências do projeto ausentes (pendência no `verify.py`; aviso no setup do kit);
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
