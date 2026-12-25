# GATE-011 Vez própria para carga longa

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v1.0.0.

- **Contexto:** a fila aceita uma carga por vez, e um render de vídeo dura muito mais que um portão. Em 65 renders terminados do rogp-studio, a duração foi de 18 a 59 min, com mediana de 32. Dez deles rodaram em sequência por quase 6 h. Um render 3D que passou pela fila comum levou 87 min com 7,85 dos 8 núcleos ocupados, e um portão de outro projeto esperou 1h46.

- **Decisão e justificativa:**
  - **`heavy --long` usa outra vez, ao lado da comum.** Uma carga longa por máquina, na ordem de chegada entre elas. Nenhuma das duas filas espera a outra.
  - **A carga longa cede.** Ela roda com `nice` 19 e a classe `idle` de disco, abaixo do `nice` 10 das demais.
  - **Só começa com um terço da memória disponível.** CPU se divide por prioridade; memória, não. Sem essa folga, ela espera e diz por quê.
  - **Um portão chamado de dentro dela pede a vez comum.** Se reusasse a vez longa, rodaria ao lado de outro portão.
  - **O prazo é outro:** `limits.long_seconds`, 6 h por padrão, em vez das 2 h da carga comum.
  - **Quem escolhe é quem chama.** O kit não deduz pelo nome do comando.

- **Medida:** uma carga comum de 4 núcleos levou 4,9 e 6,7 s sozinha, e 8,5 e 8,7 s com uma longa de 7 processos ao lado, com a máquina já ocupada por outros trabalhos. É de 1,3 a 1,7 vez o tempo, em troca de não esperar o render inteiro.

- **Alternativas descartadas:**
  - Duas vagas para todos: dois portões juntos disputam porta, banco e memória, e o relatório da fila ainda não sustenta a mudança.
  - Suspender o render (SIGSTOP) enquanto um portão roda: a memória continua presa, e prazos internos do navegador do render vencem.
  - Dividir o render em pedaços que devolvem a vez: exige mudar cada renderizador e a montagem do áudio.
  - Deixar o render na fila comum: um lote de vídeos para todos os projetos por horas.
  - Manter a trava própria do projeto: a fila não a vê, e ela não limpa o que sobra de uma morte abrupta.

- **Consequências:**
  - Um portão ao lado de um render fica mais lento. Um passo com prazo apertado pode precisar de folga.
  - A memória é conferida só no início. Um render que cresce depois ainda pode apertar a máquina.
  - Um motor anterior à v1.0.0 vê a carga longa como uma carga comum e espera por ela. É lento, mas seguro numa reversão.
  - A fila é por usuário do sistema. Um render de outro usuário não aparece nela.

- **Condições para revisão:** falta de memória com um render ao lado de um portão, passo reprovado por prazo nessa situação, ou mais de uma carga longa esperando com a máquina ociosa.
