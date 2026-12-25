# GATE-006 Vez única na máquina, prazos e encerramento sem órfãos

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v0.8.0.

- **Contexto:** o kit não tinha trava. Numa VPS de 8 núcleos compartilhada com produção, cada worker punha `flock` no comando, em dois arquivos diferentes, e hooks e auditorias rodavam sem nenhum. O load chegou a 40. Os passos rodavam sem prazo e sem grupo de processos: um passo preso segurava a fila para sempre.

- **Decisão e justificativa:**
  - **O `verify.py` pega a vez, não quem o chama.** Assim hooks, agentes e MCP entram na fila sem ninguém lembrar.
  - **Um arquivo por participante, com `flock`.** O sistema solta o `flock` quando o dono morre, inclusive com SIGKILL. Não é preciso conferir PID, que pode ser reaproveitado, nem apagar trava velha. A fila dá ordem de chegada, limite maior que 1 e a lista de quem espera, que um `flock` único não dá.
  - **O descritor não passa para os comandos.** Um serviço deixado por um passo seguraria a vez para sempre. Só o guardião o recebe: um processo pequeno, ligado ao portão por um pipe, que encerra os órfãos se o portão for morto e então solta a vez.
  - **Reentrada pelo ambiente, com a árvore de processos como reserva.** `ROGP_GATE_TURN` aponta o arquivo da vez e só vale enquanto o dono o segura. Se o ambiente se perde (`env -i`), o portão reconhece o dono entre os processos pais.
  - **`pre-commit` fora da fila.** Ele leva segundos e olha só o que foi preparado. Esperar horas por ele levaria a `--no-verify`. Fica com prioridade baixa e limite de paralelismo.
  - **Pasta pelo cadastro do usuário.** Sessões com `HOME` ou `XDG_STATE_HOME` próprios teriam filas separadas sem aviso. Pasta inutilizável reprova, em vez de seguir sem fila.
  - **Travas antigas ignoradas.** Se o portão também as pegasse, a ordem entre dois arquivos antigos e a vez poderia travar os três. Sem isso, a ordem é sempre trava antiga e depois vez.
  - **Saída em arquivo, não em pipe.** O log sobrevive ao prazo, e um neto que segura a saída não prende o portão.
  - **Paralelismo só por variáveis que não mudam a escolha do projeto sobre testes.** No Vitest 4, `VITEST_MAX_WORKERS` vale mais que `fileParallelism: false`: uma suíte serial, com banco compartilhado, passaria a rodar em paralelo.

- **Alternativas descartadas:**
  - Um `flock` único em volta do portão: sem ordem, sem lista de espera e sem limite maior que 1.
  - Arquivo de PID: exige adivinhar se o PID ainda é do mesmo processo.
  - Um serviço de fila: mais uma coisa para instalar, vigiar e atualizar em cada máquina.
  - `PR_SET_PDEATHSIG` contra órfãos: só existe no Linux e só alcança o filho direto.
  - Seguir sem fila depois de um tempo de espera: traria de volta a carga simultânea justamente com a máquina cheia.

- **Consequências:**
  - Um push pode esperar outras cargas. `verify.py heavy -- git push` espera antes de abrir a conexão.
  - Um passo que passa de 1 h reprova até o projeto declarar um prazo maior.
  - Um processo que um passo deixava em segundo plano no próprio grupo agora é encerrado quando o passo termina.
  - Enquanto houver `flock` antigo em comandos que não chamam o `verify.py`, eles podem rodar junto com a fila nova.
  - Um dono suspenso (SIGSTOP) segura a vez: ele está vivo, e o prazo dele não anda. `verify.py queue` mostra quem é, e o vigia avisa ([GATE-009](GATE-009-vigia-da-fila.md)).
  - Dois usuários do sistema têm filas separadas.

- **Condições para revisão:** cargas de usuários diferentes na mesma máquina, ou esperas longas com a máquina ociosa.
