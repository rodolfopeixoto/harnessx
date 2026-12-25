# GATE-007 Motor único do portão por máquina

- **Data e estado:** 2026-12-24 · aceito. Decisão de Rodolfo Peixoto (dono), para a v0.9.0: o portão não pode depender da branch de cada worktree.

- **Contexto:** os hooks ficavam no `.git` comum, mas chamavam o `verify.py` da worktree. Em 67 worktrees de 14 projetos, 20 tinham a fila, 40 tinham um motor antigo e 7 só recebiam um aviso. Com `core.hooksPath` versionado, o próprio hook mudava com a branch.

- **Decisão e justificativa:**
  - **Um motor por usuário e máquina, fora dos projetos**, em `~/.local/share/rogp-gate`. A pasta vem do cadastro do sistema, como a da fila (GATE-006): sessões com outro `HOME` teriam outro motor sem aviso.
  - **Versões lado a lado, com o sha256 no nome.** Uma versão instalada nunca é editada. A ativa é um ponteiro trocado por `rename`. O lançador confere todos os arquivos a cada chamada e só então executa.
  - **A execução usa o caminho da versão, não o do ponteiro.** Trocar a ativa não alcança um portão em andamento, nem o `verify.py` que um passo dele chama (`ROGP_GATE_ENGINE`).
  - **Rota por `include` no fim do `config` do repositório.** O `config` é comum a todas as worktrees e não é versionado, então vale para qualquer branch. No fim do arquivo, o include vence o `core.hooksPath` que o husky regrava. Se a pasta da máquina some, ele some junto, e o Git volta aos hooks do projeto, cujo bloco reprova sem motor.
  - **O hook da máquina encadeia o do projeto**, lido na hora do `core.hooksPath` próprio da worktree. O do projeto roda antes, para o portão ver o que ele alterou. Um hook antigo que chama a cópia da branch é desviado para o motor da máquina e não roda o portão duas vezes.
  - **A pasta de hooks da máquina é somente leitura.** `lefthook install` grava onde o Git manda. Falhar alto num projeto é melhor que tirar o portão de todos.
  - **O projeto guarda um lançador e um pino.** `tools/verify.py` é o mesmo arquivo para todas as versões, e `tools/engine.json` fixa a tag e o sha256 do motor. Um clone sem motor baixa a tag, confere o sha256 e só então instala. Sem isso, reprova.
  - **Chave desconhecida no gate.json é erro.** O motor é um e as branches são muitas: uma chave ignorada deixaria de valer sem ninguém notar.

- **Alternativas descartadas:**
  - Atualizar o kit em cada branch: é o que não funcionou.
  - `core.hooksPath` global: um valor local, como `.githooks` ou `.husky/_`, vence o global, e repositórios de terceiros entrariam no portão.
  - Trocar os hooks do `.git`: `lefthook install` os regrava, e o Git nem os lê quando há `core.hooksPath`.
  - Trocar o `verify.py` antigo dentro das worktrees: é arquivo rastreado; suja a árvore, e o `checkout` o desfaz.
  - Um `usercustomize.py` que interceptasse todo `python3`: alcançaria a chamada à mão, mas mexeria em todo programa Python do usuário.
  - Baixar a versão mais nova quando falta o motor: executaria código sem conferência.

- **Consequências:**
  - Branches antigas, que antes só recebiam um aviso, passam pelas regras atuais e podem reprovar no push.
  - `python3 .rogp-orca/tools/verify.py` chamado à mão numa branch com a cópia antiga ainda executa essa cópia: o Python abre aquele arquivo, e nada fora dele é consultado antes. Ali, use `python3 ~/.local/share/rogp-gate/bin/verify.py`. Os hooks não são afetados.
  - `lefthook install` e `pre-commit install` diretos falham num repositório com a rota. Use `verify.py hooks tool -- <comando>`.
  - Um clone em que ninguém rodou o `setup` não tem a rota: o Git não executa nada de um clone novo. Só um hook versionado que o projeto já ative (lefthook, husky, pre-commit, `.githooks`) reprova ali.
  - Alterar o motor no kit exige rodar `maintenance/pin_engine.py`, e a tag precisa apontar para um commit com aquele conteúdo.

- **Condições para revisão:** hooks configuráveis pelo próprio Git em todas as máquinas, um segundo usuário do sistema na mesma máquina, ou um projeto que precise fixar outra versão do motor.
