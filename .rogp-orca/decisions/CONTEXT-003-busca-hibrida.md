# CONTEXT-003 Busca híbrida com RRF e trechos com trilha de títulos

- **Data e estado:** 2026-12-20 · proposto.
- **Contexto e alternativas:** BM25 sozinho falha em paráfrases, e vetores sozinhos falham em nomes próprios, IDs e termos do glossário. O Contextual Retrieval da Anthropic mostra ganhos somando os dois e contextualizando cada trecho. Alternativas de fusão:
  - soma ponderada de escores, que exige calibrar escalas;
  - reranking por modelo, que exige um segundo modelo e é lento em CPU.
- **Decisão e justificativa:**
  - **Fusão:** Reciprocal Rank Fusion com k = 60 (Cormack, Clarke e Büttcher, SIGIR 2009) sobre até 80 candidatos de cada lista.
  - **Código:** perguntas em linguagem natural multiplicam por 0,75 a pontuação de trechos de código, para que documentação e decisões venham primeiro.
  - **Diversidade:** no máximo 2 trechos por arquivo.
  - **Fragmentação:** Markdown por título, com a trilha `arquivo (título) › seção` como prefixo determinístico. Tabelas com 8 linhas ou mais viram uma linha por trecho, com o cabeçalho. Código é cortado em fronteiras de definição.
  - **BM25:** termos alfabéticos de 6 letras ou mais ganham uma consulta de prefixo, um radical simples para o português.
  - **Citações:** `arquivo:linha-linha` ou `hub:<id>@r<rev>#<claim>`.
- **Consequências:** **medido** na cópia do rogp-studio: "como aprovar a embalagem antes do roteiro" devolve primeiro o ADR correspondente, e "o que é Anti-CTA" devolve a linha do glossário. Antes do ajuste vinham testes e rascunhos JSON.
- **Condições para revisão:** consultas de avaliação com resposta conhecida ficando abaixo de 80% no top 3.
