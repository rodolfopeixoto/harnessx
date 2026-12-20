# CONTEXT-005 Checkpoint por evidência e política de frescor do handoff

- **Data e estado:** 2026-12-20 · proposto.
- **Contexto e alternativas:** checkpoints só com texto do agente mentem por omissão. Eles dizem "testes passaram" sem dizer em que commit, e o sucessor retoma de um estado que já mudou. Alternativas:
  - confiar no texto;
  - travar a branch durante o handoff, o que não funciona entre clientes.
- **Decisão e justificativa:**
  - **Evidência:** todo checkpoint grava HEAD, branch, upstream, arquivos alterados, impressão digital do diff (sem os próprios checkpoints e sem bytecode), últimos comandos de teste e build observados pelos hooks com código de saída, medição de contexto e IDs de sessão. Isso vale para `checkpoint --id`, MCP `record_checkpoint`, `session.py record` e o automático dos hooks.
  - **Onde ficam:** os publicados vão para `state/<id>.md`, com o bloco "## Evidência". Os automáticos ficam fora do Git, com os 60 mais recentes.
  - **Frescor:**
    - `fresco`: mesmo commit e mesmo diff.
    - `atualizavel`: o HEAD descende do checkpoint, ou o diff mudou. Entrega com a lista de commits e arquivos.
    - `velho`: mais de 24 h (`stale_hours`) sem estar fresco.
    - `divergente`: o HEAD não descende do checkpoint.
    - `estranho`: o commit não existe.
  - **Recusa:** `handoff prepare` e `session.py prepare --resume` recusam `velho`, `divergente` e `estranho`, com código 3 na CLI. `--accept-stale` entrega com aviso.
  - **Aceite:** o sucessor declara a última prova e a próxima ação (`handoff accept`). São exigidos 50% ou mais de sobreposição de termos com o checkpoint, e um recibo é gravado.
- **Consequências:** retomar exige a CLI ou o MCP, e o texto do checkpoint deixa de ser a única fonte. Checkpoints antigos sem evidência são aceitos como `sem_evidencia`, usando o commit do Git que os gravou quando existe.
- **Condições para revisão:** handoffs recusados por falso positivo, ou sucessores que aceitam pacote e erram a próxima ação.
