# GATE-005 Dependências do projeto, ferramentas de hooks e caminhos da máquina

- **Data e estado:** 2026-12-23 · aceito. Pedido de Rodolfo Peixoto (dono), depois de aplicar o kit nos projetos.

- **Contexto:** três falhas apareceram no uso real.
  - No clone limpo do empresa-platform, três etapas reprovaram com `eslint` não encontrado e `tsc` sem permissão. A causa era uma só: faltava `frontend/node_modules`.
  - No rogpOS, `lefthook install` e o setup do projeto reescreviam os hooks e apagavam o bloco do kit. O portão deixava de rodar sem aviso.
  - No Farmacias, um checkpoint levou para o Git o caminho do checkout, dentro de um `file://` na saída dos testes.

- **Decisão e justificativa:**
  - **Dependências conferidas antes das etapas.** O portão exige só o que o plano usa. Ele lê os comandos do gate.json, do Makefile e do package.json, em vez de exigir todo lockfile do repositório: o empresa-platform tem oito, e o plano usa um. Faltando algo, para e diz o comando exato. A instalação fica no `setup --deps`, a pedido. A raiz Node, o Go e o Rust continuam automáticos, porque o portão ou a própria ferramenta já os baixava pelo lockfile.
  - **Registro na config da ferramenta de hooks.** O lefthook recebe um `extends` para um arquivo do kit, e não os comandos copiados: atualizar o kit atualiza o hook. O kit não reescreve config que não sabe editar com segurança.
  - **Aviso, e não reprovação, em cada rodada quando o hook não chama o portão.** Quem lê o aviso já está rodando o portão. `setup --check` trata como pendência.
  - **Caminho da máquina reprova.** O filtro que grava `state/` passou a cobrir `file://`, cor de terminal, opção colada e corte no meio do caminho. O passo `security:host-paths` pega o que entrar por outra via. Cada exceção leva o motivo no gate.json.

- **Alternativas descartadas:**
  - Instalar tudo sozinho em qualquer pasta: um `git push` passaria a baixar pacotes e a rodar scripts de instalação sem ninguém pedir.
  - Repor o bloco no hook a cada rodada: o lefthook o apagaria de novo no próximo commit.
  - Reprovar pasta temporária também em código: scripts e testes a usam como caminho de execução.

- **Consequências:**
  - Projetos com caminhos da máquina já versionados reprovam ao atualizar o kit, até corrigir ou declarar a exceção.
  - Um script do projeto não é lido por dentro: as pastas que ele usa entram em `deps.paths`.
  - Branches sem o registro na config não chamam o portão pelo hook da ferramenta, mesmo que outra branch já o tenha.

- **Condições para revisão:** uma ferramenta de hooks nova nos projetos, ou falso positivo recorrente em `security:host-paths`.
