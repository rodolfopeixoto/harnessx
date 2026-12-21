# Motor de contexto

O motor de contexto atende os quatro pilares: contexto dinâmico, otimização, isolamento e memória. Ele serve igualmente Claude Code, Codex, Gemini CLI, Antigravity e qualquer cliente que leia AGENTS.md ou fale MCP. Os arquivos versionados continuam canônicos. O índice é derivado e fica fora do Git (`git rev-parse --git-path rogp-context`), e pode ser apagado e reconstruído a qualquer momento.

Interface única: `python3 .rogp-orca/tools/rogp_context.py <comando>` ou as ferramentas do servidor MCP `rogp-context`. Elas têm os mesmos nomes e os mesmos resultados.

## Uso diário

| Preciso de | CLI | MCP |
|---|---|---|
| Achar onde algo está decidido ou explicado | `search "pergunta"` | `search_context` |
| Montar o contexto de uma tarefa | `tasks`, depois `pack <tarefa> --goal "..."` | `list_tasks`, `build_task_pack` |
| Saber quanto da janela a sessão já usou | `meter` | `context_meter` |
| Registrar o ponto atual com evidência | `checkpoint --step ... --verification ... --next ...` | `record_checkpoint` |
| Receber ou passar uma frente | `handoff check`, `handoff prepare`, `handoff accept` | `handoff_check`, `handoff_accept` |
| Guardar ou consultar memória | `memory write`, `memory read` | `memory_write`, `memory_read` |
| Propor consolidação | `memory propose`, `dream run` | `propose_consolidation` |
| Verificar antes de declarar pronto | `python3 .rogp-orca/tools/verify.py` (portão local) | `run_verification`, `verification_status` |

A busca devolve citações `arquivo:linha` e, para o perfil no hub, `hub:<entidade>@r<revisão>#<claim>`. Abra só o trecho citado. Em projeto com várias entidades, passe `--entity <id>` para incluir a entidade certa. Claims do hub aposentados (`retired`) ou substituídos (`superseded`, ou citados em `supersedes` de outro claim) ficam fora da busca. Para consultá-los, use `search --include-retired`: eles voltam com peso menor que os vigentes.

## Manifesto do kit

O instalador grava `.consumer-kit.json` na pasta de suporte (`.rogp-orca/` no layout agrupado, a raiz no layout plano antigo) com a revisão do kit, os perfis e o SHA-256 de cada arquivo que ainda é cópia intacta do modelo. Arquivo personalizado fica fora da lista. No consumidor versionado, o manifesto é versionado junto com o kit.

Portões do projeto (lint de layout, revisão de estrutura, checagem de arquivos) devem ler esse manifesto para saber quais arquivos são do kit: um caminho listado em `files` é do kit enquanto o hash bater; o resto da pasta de suporte é do projeto. `setup --check` acusa pendência quando o manifesto falta ou diverge dos arquivos. Para regravá-lo, rode `setup_project.py` (versionado) ou `catalog/install_consumer.py` (local) a partir do kit.

Sem embeddings instalados, a busca usa só BM25 e avisa. `setup --embeddings on` instala o modelo local gratuito, que funciona sem rede depois do download. As dependências do venv têm versão exata e hash, conforme `tools/context_engine/runtime-lock.json`. Com embeddings pedidos, um ambiente quebrado ou desatualizado aparece como pendência, com saída 1, em `setup --check`. Rodar `setup` de novo reinstala as versões fixadas.

## Automático

O `setup` registra o servidor MCP e os hooks de cada cliente e instala hooks do Git (post-merge, post-checkout, post-rewrite) que refazem o setup depois de atualizar o kit. Ele também prepara o [portão local](LOCAL_GATE.md): ferramentas com versão fixa, hooks `pre-commit` e `pre-push` e configuração padrão de lint onde falta. `setup --check` lista o que falta e não altera nada, incluindo as pendências do portão: projeto sem testes automáticos, `.github/workflows/`, linguagem sem lint, ferramenta ou hook ausente.

- Início de sessão: os hooks injetam orientação curta, o último checkpoint e o estado do medidor.
- A cada pedido: até três ponteiros `arquivo:linha` relevantes, nunca o conteúdo inteiro.
- Perto do limite: aviso com a sugestão de registrar checkpoint e compactar.
- Antes de compactar e ao parar: checkpoint automático com HEAD, diff, comandos de teste e build, e o que deve sobreviver ao resumo.
- Só contam como evidência comandos que de fato rodam um executor de teste ou build (pytest, unittest, `npm test`, `go test`, `cargo test`, `make test`, scripts de build...), também dentro de `sh -c '...'`. Heredoc ou código inline (`python3 -c`, `node -e`) que só edita arquivo, `git commit -m "..."` e `grep pytest` não contam. Num pipe sem `pipefail` (`pnpm test | tail`), o código de saída é do último comando; o motor grava o código como desconhecido, ou como falha quando a saída mostra uma. Use `set -o pipefail` para registrar o código real.
- A janela de contexto vem de uma fonte só para `meter`, hooks e checkpoint: `ROGP_CONTEXT_WINDOW`, depois `windows` do `context.json` por modelo ou cliente, depois a maior janela já vista na sessão.
- O checkpoint publicado sai sem segredos e sem caminhos da máquina: caminhos do projeto ficam relativos à raiz e os de fora viram `$HOME`, `<tmp>` ou `<fora-do-projeto>`; o usuário do sistema e o nome da máquina (curto e completo) viram `<usuario>` e `<host>`, inclusive em `usuario@host` de ssh, scp e rsync. Só o nome inteiro é trocado, como palavra ou segmento de caminho: `.rogp-orca` continua `.rogp-orca` mesmo para o usuário `rogp-orca`.
- Os hooks e o MCP acham o motor pela pasta do projeto que o cliente informa (`CLAUDE_PROJECT_DIR`, `GEMINI_PROJECT_DIR`, `PLUGIN_ROOT`) e depois subindo a partir do diretório atual. Sem motor, avisam em stderr e saem com 0.
- Saídas grandes de comando são salvas em arquivo e substituídas por um ponteiro, onde o cliente permite.
- Fim do turno com alterações ou commits não enviados que o portão local não aprovou: o hook pede ao agente para rodar `verify.py` e corrigir as falhas antes de declarar pronto. O pedido sai uma vez por estado da árvore e por sessão. Cada rodada do portão entra na evidência do checkpoint (entrada `gate`).

O Codex só executa hooks e MCP do projeto depois que o projeto é marcado como confiável e os hooks são revisados em `/hooks`. O Antigravity carrega o plugin de `.agents/plugins/rogp-context`.

## retomar-frente

Quando usar: começar uma sessão nova numa frente existente ou receber uma frente de outro agente.

1. Rode `handoff check <checkpoint>`. Um checkpoint `velho`, `divergente` ou `estranho` é recusado. Atualize com `handoff prepare` ou investigue antes de seguir. Commits que só versionam checkpoints publicados (`state/*.md`) não tiram o frescor. Sem Git, o frescor vem da impressão digital do conteúdo dos arquivos e de `stale_hours`, com os mesmos status e códigos de saída. Sem `<checkpoint>`, o ativo é o que o `STATE.md` aponta (`state/<id>.md`) ou, sem ponteiro, o de data registrada mais recente.
2. Rode `handoff prepare <checkpoint> --task <tarefa>` e leia o pacote: evidência, diff desde o checkpoint e contexto da tarefa.
3. Confirme que entendeu com `handoff accept <checkpoint> --last-proof "<última prova>" --next "<próxima ação>"`. O aceite falha se a prova e a ação não baterem com o checkpoint.
4. Execute a próxima ação e registre o novo checkpoint ao concluir.

Prova de aceite: recibo de aceite em `handoffs/` e checkpoint novo com evidência.
Armadilhas: retomar de memória sem checar frescor; aceitar com `--accept-stale` sem registrar o motivo.

## registrar-decisao

Quando usar: uma escolha técnica que afeta trabalho futuro no projeto.

1. Busque decisões anteriores com `search "<tema>" --layer semantic` e cite as que esta substitui.
2. Copie `decisions/ADR_TEMPLATE.md` para um arquivo numerado e preencha contexto, opções, decisão e consequências.
3. Se a decisão muda fatos reutilizáveis da entidade, proponha ao hub com `memory propose "<fato e fonte>" --target hub`.

Prova de aceite: ADR versionado, encontrado por `search` com a citação certa.
Armadilhas: decisão só no chat; ADR sem as opções descartadas.

## consolidar-memoria

Quando usar: fim de ciclo, depois de várias sessões, ou quando correções se repetem.

1. Rode `dream run` para ler sessões recentes, notas, checkpoints e o histórico do Git.
2. Leia a proposta com `dream show <id>`: lições, termos de glossário, conhecimento vencido e correções para o hub. Cada item tem as fontes que o sustentam.
3. Aprove aplicando o diff com `dream apply <id> --branch <nome>`, que cria uma branch para PR. Edite ou descarte o que não serve.
4. Correções do perfil seguem como `hub-proposal.json`. Proponha com o módulo na frente do texto, por exemplo `memory propose "offer: Plano anual custa 520 reais (contrato 2027)" --target hub`. No rogp-profiles, `python3 profile.py proposal submit --input hub-proposal.json` registra a proposta como pendente. `proposal apply --proposal <id> --actor <quem> --reason <por quê>` é a aprovação: grava a revisão seguinte com os claims em rascunho, ou aceitos com `--accept`. `proposal reject` encerra a proposta sem alterar o perfil.

Prova de aceite: PR com o diff revisado ou proposta descartada com motivo.
Armadilhas: aplicar sem ler; tratar repetição de uma única sessão como padrão.
