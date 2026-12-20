# CONTEXT-006 Memória em três camadas e consolidação só por proposta

- **Data e estado:** 2026-12-20 · proposto.
- **Contexto e alternativas:** lições e termos se perdem entre sessões, e gravar memória automaticamente em arquivo canônico corrompe decisões revisadas. Alternativas:
  - uma ferramenta de memória que escreve direto (por exemplo, `memory_20250818` da API);
  - nenhuma memória, ficando só os checkpoints.
- **Decisão e justificativa:**
  - **Camadas:** a memória episódica (checkpoints, notas, sessões), a semântica (glossário, decisões, conhecimento) e a procedural (procedimentos, catálogo) vivem no mesmo índice, classificadas pelo caminho. Notas e propostas ficam fora do Git, com segredos mascarados.
  - **Consolidação (`dream`):** lê mensagens do usuário nas transcrições dos quatro clientes, notas, caixa de entrada, Git e checkpoints. Propõe:
    - lições: correções repetidas e notas explícitas, com decaimento de meia-vida de 14 dias;
    - termos de glossário: 3 ou mais fontes, ao menos uma humana;
    - conhecimento vencido: 90 dias ou mais;
    - correções do hub.
  - **Filtro contra o canônico:** cobertura de 0,75 ou mais é duplicata; 0,4 ou mais com negação oposta é conflito.
  - **Saída:** proposta revisável (`PROPOSAL.md`, `changes.patch`, `hub-proposal.json`). A consolidação nunca grava em arquivo canônico. `dream apply --branch` cria uma branch para PR. A proposta ao hub segue o formato `profile_proposal`, aplicado no rogp-profiles por `profile.py proposal apply` só depois de aprovado.
- **Consequências:** consolidar passa a ser um passo revisado, por exemplo no fim de ciclo. O custo é o tempo de revisão, e o ganho é que nada entra no canônico sem fonte.
- **Condições para revisão:** propostas com taxa de aceite abaixo de 30% (ruído), ou lições repetidas que a consolidação não detecta.
