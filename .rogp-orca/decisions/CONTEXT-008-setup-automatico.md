# CONTEXT-008 Setup automático na instalação e após atualizar o kit

- **Data e estado:** 2026-12-20 · proposto.
- **Contexto e alternativas:** um passo manual ("rode o setup depois") fica esquecido, e o motor não funciona. Alternativas:
  - um daemon, que é frágil e invisível;
  - instruir o agente em AGENTS.md, que depende de o agente obedecer.
- **Decisão e justificativa:**
  - **Instalação:** `setup_project.py` instala o motor também no modo compacto (`.rogp-orca/tools`) e roda `rogp_context.py setup` no fim. Esse passo cobre clientes, hooks do Git, embeddings fora de CI e índice. `setup_project.py --check` roda `setup --check`.
  - **Consumidores:** `catalog/install_consumer.py` (usado por `maintenance/propagate.py sync`) roda `setup --scope local` depois de sincronizar.
  - **Atualizações:** hooks Git `post-merge`, `post-checkout` e `post-rewrite` chamam `autosetup` em segundo plano, com trava por worktree, e reaplicam o registro quando o kit muda. Com `core.hooksPath` versionado, o kit não altera os hooks do projeto: informa o bloco a acrescentar.
  - **Índice:** construído na primeira chamada que precisa dele.
  - **Portão local (GATE-001):** o mesmo `setup` e o mesmo autosetup instalam as ferramentas fixadas do portão, os hooks `pre-commit` e `pre-push` e as configurações padrão de lint que faltam. `setup --check` inclui as pendências do portão.
  - **AGENTS.md personalizado:** recebe uma linha com o link do manual quando ainda não o cita.
- **Consequências:** instalar ou atualizar deixa o motor pronto sem intervenção. A exceção é a aprovação de confiança de cada cliente (CONTEXT-004), que é do usuário.
- **Condições para revisão:** projetos que proíbam hooks Git locais, ou setup que passe de 60 s sem embeddings.
