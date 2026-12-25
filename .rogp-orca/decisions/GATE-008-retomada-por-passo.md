# GATE-008 Retomada do portão por passo

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v0.10.0: retomar em vez de recomeçar.

- **Contexto:** um portão de 14 a 30 minutos, morto no meio ou repetido no push logo depois de aprovar, começava do zero e voltava para o fim da fila.

- **Decisão e justificativa:**
  - **Um arquivo por passo aprovado, com o sha256 das entradas no nome.** Não há estado de rodada a recuperar: o que terminou está gravado, e o que não terminou não está. Serve igual para SIGTERM, SIGKILL e queda da máquina.
  - **As entradas são tudo que o passo enxerga:** arquivos rastreados e novos, arquivos ignorados pelo Git, motor, ferramentas, comando, gate.json e ambiente. O motor compara as entradas antes e depois do passo e só grava se forem as mesmas.
  - **Só aprovação é gravada.** Reprovação roda sempre de novo.
  - **O registro é do repositório**, em `<git comum>/rogp-gate/steps`, comum às worktrees. Outra worktree reaproveita quando todas as entradas coincidem. Pasta ignorada grande é identificada por inode e horários, que nunca coincidem entre worktrees: ali o resultado vale só na worktree dele.
  - **O commit só entra na conta quando o código do projeto cita o Git.** Sem isso, commitar o que acabou de aprovar faria tudo rodar de novo no push. Com citação, um teste pode depender do histórico, e entram HEAD, branch, tags, remotos, status e a pasta.
  - **Validade além da igualdade:** 6 h para quem lê dado externo, 24 h para comando do projeto, que pode depender de banco, serviço ou relógio, e 30 dias para ferramenta fixada que só lê os arquivos.
  - **A validade conta da hora do pedido.** A espera na fila não vence um resultado.
  - **Tudo pesado já aprovado: o portão não entra na fila.** Só faltam passos de segundos, os mesmos que o pre-commit já roda fora dela.
  - **Uma nova tentativa, só com prova de infraestrutura:** processo encerrado por SIGKILL ou SIGTERM que o portão não mandou, ou falha de rede numa etapa em que quem acessa a rede é o portão.
  - **Saídas de comandos ficam fora da chave, mas não são esquecidas (v0.10.1).** `.coverage*`, `test-results` e semelhantes mudam a cada rodada; na chave, impediriam qualquer reaproveitamento. O registro guarda o estado delas no fim do passo. Um comando do projeto só roda depois de outros reaproveitados se elas ainda estão assim; senão, os anteriores rodam antes.
  - **Reprovação depois de comandos reaproveitados não é final (v0.10.1).** O efeito que falta pode estar fora do projeto. Os anteriores rodam de verdade, na ordem, e só o resultado seguinte vale. Não é nova tentativa: sem nada reaproveitado antes, a primeira reprovação é final.
  - **Reprovar apaga a aprovação antiga da mesma chave (v0.10.1).**
  - **Comando `rogp-gate` no PATH e aviso nas instruções globais dos agentes**, para a chamada à mão numa branch com a cópia antiga do motor.

- **Alternativas descartadas:**
  - Gravar a posição da rodada: exigiria provar, na volta, que nada mudou em nenhum passo anterior, que é o trabalho das chaves.
  - Ler o conteúdo de `node_modules` e `.venv` inteiros a cada passo: custa mais que muitos dos passos.
  - Ignorar tudo que o Git ignora: `.env` e dependências mudam resultado de teste.
  - Considerar `dist/` ou `.next/` saída por padrão: há teste que lê a pasta gerada. O projeto declara em `reuse.outputs`.
  - Repetir teste que falhou com texto de rede na saída: esconderia teste instável.
  - Interceptar `python3` para alcançar a cópia antiga: já recusado na GATE-007.
  - Hook de agente que reescreve o comando: cada cliente tem um formato, e o Orca regrava esses arquivos.
  - Rodar a fase inteira sempre que um comando dela precisa rodar: perderia a retomada de uma suíte longa na maioria dos projetos, em que um comando não depende do outro.

- **Consequências:**
  - Repetir sem mudança um portão que reprovou num comando do projeto roda de novo também os comandos do projeto anteriores a ele.
  - Um portão morto enquanto um comando gravava saídas repete os comandos do projeto anteriores.
  - Um comando do projeto que lê algo fora do projeto e do ambiente, como um banco de dados ou `~/.npmrc`, pode ser reaproveitado por até 24 h depois de esse dado mudar. `reuse.never` tira o passo, e `--force` roda tudo.
  - Projeto que gera saída ignorada pelo Git durante os testes não reaproveita esses passos até declará-la. O relatório diz qual pasta mudou.
  - Num projeto que lê o Git, um `fetch` feito por outra worktree invalida os passos do projeto.
  - Sem Git, tudo roda sempre.
  - Quem pode escrever no `.git` pode forjar um registro, como já podia trocar os hooks. O checksum protege contra corrupção, não contra o dono da máquina.

- **Condições para revisão:** aprovação indevida causada por entrada não identificada, ou registro compartilhado entre máquinas.
