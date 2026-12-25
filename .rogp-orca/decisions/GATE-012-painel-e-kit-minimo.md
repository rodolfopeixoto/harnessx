# GATE-012 Painel único, travas antigas e versão mínima nos projetos

- **Data e estado:** 2026-12-24 · aceito. Pedido de Rodolfo Peixoto (dono), para a v1.0.0.

- **Contexto:** o estado da máquina estava espalhado em cinco comandos, e um deles passava de 110 s na pasta inteira. Alguns scripts ainda seguram carga pesada com `flock` próprio, fora da fila. E cada versão do motor pediria um PR em cada projeto, só porque o `engine.json` do kit muda.

- **Decisão e justificativa:**
  - **O painel só lê e tem prazo.** Não busca na rede nem cria pasta. O que não coube aparece como `não medido`, e então ele nunca diz que está tudo em dia.
  - **Uma sonda por hook, não por worktree.** O hook da máquina é o mesmo arquivo para todas. Sondar uma vez trouxe a medição de mais de 110 s para 4 s, e 14 s com a máquina ocupada.
  - **Versão e travas vêm da branch de destino.** É ela que os próximos trabalhos recebem. Uma branch antiga com o script velho não é pendência.
  - **Trava antiga é a que segura um comando pesado.** Um `flock` em volta de leitura e escrita de dados está certo e não é apontado. No shell, conta o que vem depois da trava; no Python, o que a função chama dentro do mesmo arquivo. `# rogp-gate: trava mantida` na linha registra uma exceção consciente.
  - **`PROJECTS` é a menor versão de kit que o motor aceita nos projetos.** Ela só sobe quando o lançador ou outro arquivo do projeto precisa mudar. Entre ela e a versão atual, o projeto está em dia, e a propagação responde `compatible`, sem PR.
  - **O pin do projeto é piso, não ordem.** `machine install` chamado num projeto com pin antigo não troca o motor da máquina por um mais velho.

- **Alternativas descartadas:**
  - Guardar o resultado do painel em cache: ele poderia dizer que está em dia com dado velho.
  - Ler todas as branches: multiplica o tempo e aponta código que ninguém vai integrar.
  - Tirar a versão do `engine.json` do projeto: um clone novo não saberia o que instalar.
  - Atualizar o pin por PR automático a cada versão: são 16 PRs sem efeito no que roda.

- **Consequências:**
  - As branches remotas são as do último `fetch`. O painel não sabe de um merge que a máquina ainda não buscou.
  - Sem `origin/HEAD`, a branch de destino é deduzida, e o painel avisa.
  - Uma trava montada em outro arquivo e usada por importação não é vista.
  - Uma máquina nova instala a versão do pin, que pode ser antiga. O motor sobe com `machine install` a partir do kit.

- **Condições para revisão:** falso positivo recorrente de trava, painel que não cabe em 30 s, ou mudança no lançador, que exige subir `PROJECTS`.
