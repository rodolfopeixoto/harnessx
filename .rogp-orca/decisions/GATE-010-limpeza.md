# GATE-010 Limpeza com prova de origem, em dois tempos

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v0.12.0.

- **Contexto:** clones de verificação, versões do motor, logs e worktrees se acumulam na VPS, com o disco em 84%. Um `du` inteiro de `/tmp` passou de 100 s. Uma limpeza por nome ou idade já poderia ter apagado trabalho sem commit.

- **Decisão e justificativa:**
  - **Simular é o padrão, e remover exige o código da simulação.** Quem remove já viu a lista. O plano vale 24 h.
  - **Cada item tem uma impressão** com nome, inode, modo, tamanho e hora de tudo que há dentro. Se ela mudou, o item é recusado.
  - **Só é candidato o que o kit prova que criou.** A marca guarda o dispositivo e o inode da pasta: uma cópia leva o arquivo, mas não a prova. Nome, `/tmp` e idade só levam à lista informativa.
  - **Clone de verificação nasce por comando, com registro fora dele.** Os clones feitos à mão antes desta versão não têm prova e não saem por aqui.
  - **Worktree é a exceção à autoria.** Ela é do Git, não do kit. Por isso só sai quando nada dela se perde: tudo no remoto, integrado, sem sessão e sem arquivo que não se refaça.
  - **Dúvida é impedimento.** Git que falha, Orca que não responde, destino desconhecido e prazo vencido deixam o item onde está.
  - **Rename antes de apagar.** Depois dele, ninguém mais chega à pasta pelo nome antigo, e uma segunda conferência acha quem já a tinha aberta. Um diário permite terminar uma remoção interrompida.
  - **Worktree é removida pelo Git ou pelo Orca, sem forçar.** Os dois ainda recusam alteração local.
  - **Sessão nunca é candidata.** O CLI do Orca informa `done` e `success` até para uma sessão que terminou pedindo uma escolha. Não há campo que prove a ausência de pergunta.
  - **A propagação roda na pré-checagem.** Atualizar os consumidores não pede modelo. O agente só é aberto para um estado que nenhum comando resolve, e uma vez por decisão. Falha da propagação também acorda: calada, ela passaria despercebida.

- **Alternativas descartadas:**
  - Apagar por idade em `/tmp`: a pasta é de todos os projetos.
  - Reconhecer clones antigos pelo endereço do `origin`: um clone de trabalho tem o mesmo.
  - Mover para uma lixeira: não devolve espaço e cria outra pasta para limpar.
  - Ler o texto da última mensagem para achar perguntas: depende de interpretação, e o erro fecharia uma sessão que espera resposta.
  - Aceitar squash como integração quando o conteúdo é igual: fica para quando houver demanda.

- **Consequências:**
  - A primeira limpeza libera pouco: quase tudo que existe hoje é anterior às marcas.
  - Logs do portão anteriores à v0.12.0 continuam sob a regra antiga, das 20 últimas rodadas por worktree.
  - Entre a última conferência de uma worktree e a remoção pelo Git há um instante sem proteção para arquivo ignorado novo.
  - Uma ferramenta em cache que só uma cópia antiga do motor usa pode sair. Ela é baixada de novo.

- **Condições para revisão:** o Orca passar a informar pergunta aberta, item removido que fazia falta, ou lista informativa grande que ninguém consegue tratar.
