# CONTEXT-001 Índice derivado em SQLite, fora do Git

- **Data e estado:** 2026-12-20 · proposto (aprovação no PR do motor de contexto).
- **Contexto e alternativas:** o contexto dinâmico precisa de busca por texto e por significado sobre os documentos do projeto e o perfil do hub. Ele deve funcionar offline, sem servidor, nos quatro clientes e em toda worktree. Alternativas:
  - um servidor vetorial (Chroma, Qdrant), que exige processo e dependência pesada;
  - FAISS, que exige dependência nativa e não traz texto completo;
  - um índice versionado, que gera conflito de merge e vaza dados derivados.
- **Decisão e justificativa:** os arquivos Markdown e JSON versionados continuam canônicos. O índice é derivado e descartável: um SQLite com FTS5 (BM25, `unicode61 remove_diacritics 2`, pesos para título e caminho). Os vetores ficam numa tabela `vec0` do `sqlite-vec` 0.1.9, com busca exata em numpy quando a extensão falta. O arquivo fica em `git rev-parse --git-path rogp-context`, por worktree e nunca rastreado. Fora do Git, fica em `.rogp-orca/.cache` com `.gitignore` próprio. O ambiente de embeddings e o cache de vetores ficam por máquina em `~/.cache/rogp-context`, com chave `sha256(modelo, revisão, texto)`. Uma segunda worktree reaproveita os vetores sem recalcular. A atualização é incremental: primeiro `mtime` e tamanho, depois sha256.
- **Consequências:** `index --rebuild` reconstrói tudo a qualquer momento, e apagar a pasta não perde informação. **Medido** numa cópia do rogp-studio (857 arquivos, 11.814 trechos): reconstrução em 1,6 s só com BM25; 27 s na primeira vez com vetores; 8,8 s com o cache de vetores quente.
- **Condições para revisão:** índice acima de 1 GB, consultas acima de 500 ms ou necessidade de busca entre projetos.
