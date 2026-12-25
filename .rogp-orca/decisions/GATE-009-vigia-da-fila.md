# GATE-009 Vigia da fila, por medida e com ação opcional

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v0.11.0.

- **Contexto:** o prazo de um passo é de 1 h, e um passo travado segura a fila da máquina inteira até lá. Já houve esperas acima de 40 min com load perto de 4 em 8 núcleos. Um serviço da VPS reiniciou mais de 100 mil vezes sem ninguém notar.

- **Decisão e justificativa:**
  - **Um comando que roda uma vez e sai**, chamado de fora a cada poucos minutos. Compara as medidas com as da rodada anterior. Não há serviço novo a manter, e nenhum modelo é chamado sem achado novo.
  - **Demorado não é travado. O critério é a medida entre duas rodadas, nas três classes da tabela abaixo.**
  - **Só a classe parada pode ser encerrada**, depois de 20 min e de dois intervalos seguidos, com mais uma medida de 2 s na hora de agir. Dúvida só avisa, aos 30 min. Uma conexão aberta é dúvida porque o trabalho pode estar do outro lado: um contêiner, um banco ou um servidor.
  - **Observar é o padrão.** Agir exige `act` em `watch.json`, na pasta da fila desta máquina. Nenhum projeto liga isso pelo gate.json. Arquivo inválido volta à observação.
  - **Só processo registrado pelo kit, com identidade conferida.** A vez e cada comando iniciado gravam PID, hora de início e boot. O sinal ao dono vai por `pidfd`, que não muda de alvo se o PID for reaproveitado.
  - **O sinal vai para o dono da vez**, que já sabe encerrar o próprio grupo e soltar a vez. Se ele não sai, recebe KILL, e o guardião limpa.
  - **O portão roda de novo; `heavy` não.** Repetir um portão só repete verificações. Um `heavy` pode publicar ou migrar. O mesmo passo só é retomado uma vez em 24 h, para um travamento que se repete não virar ciclo.
  - **A retomada usa o ambiente do portão encerrado**, lido de `/proc` e nunca gravado. O ambiente faz parte da chave de cada passo (GATE-008): com outro, tudo rodaria de novo.
  - **Achado repetido não acorda ninguém.** Cada um tem uma assinatura sem os números que crescem. Ela muda quando muda o que há a decidir.
  - **Serviço em loop:** 3 reinícios ou mais entre rodadas, ou 20 no total com o serviço reiniciando agora. Só leitura.
  - **O limite de cargas não muda.** O motor passa a medir espera, CPU, memória e ociosidade, para a decisão ser tomada com dados.

- **Classes de uma carga entre duas rodadas:**

| Classe | Critério |
|---|---|
| avança | basta um: outro comando do kit começou, o arquivo de saída cresceu, CPU de 5% de um núcleo ou mais, 4 KB/min escritos ou 1 MB/min de disco |
| parada | tudo junto: CPU até 0,2% de um núcleo, nada escrito nem lido do disco, os mesmos processos, nenhum suspenso ou esperando disco, nenhuma conexão com processo de fora e nenhuma espera por trava de arquivo |
| dúvida | o resto |

- **Alternativas descartadas:**
  - Encerrar por tempo: é o que o prazo já faz, e ele não separa demorado de travado.
  - Usar a CPU como único sinal: um teste que espera um contêiner não gasta CPU na própria árvore.
  - Encerrar qualquer processo com a variável da vez no ambiente: alcançaria serviços deixados de propósito.
  - Repetir o `heavy` declarado como seguro: exigiria confiar numa declaração, e ninguém pediu isso.
  - Reiniciar ou desligar o serviço em loop: é produção, e a decisão é de uma pessoa.

- **Consequências:**
  - Um comando que só dorme por mais de 20 min, sem conexão nem saída, é indistinguível de um travado e seria encerrado. Imprimir algo de vez em quando evita isso.
  - Um laço que consulta algo sem parar conta como avanço ou dúvida, e só o prazo do passo o encerra.
  - Uma vez de motor anterior à v0.11.0 só gera aviso, porque não tem hora de início.
  - Entre a última conferência de um grupo órfão e o sinal há um instante sem proteção: não existe `pidfd` de grupo.
  - Se o agente acordado falhar, o achado não volta a acordar. `watch --last` continua a mostrá-lo.
  - Cada comando do portão grava e apaga um arquivo pequeno na pasta da fila.

- **Condições para revisão:** carga encerrada que ainda trabalhava, travamento que ficou só em dúvida, ou relatório com 20 cargas ou mais mostrando que uma segunda vez cabe.
