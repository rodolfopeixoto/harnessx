# CONTEXT-007 Orçamento de contexto, medição real e poda na origem

- **Data e estado:** 2026-12-20 · proposto.
- **Contexto e alternativas:** a regra anterior (checkpoint a 150 mil tokens, rotação a 200 mil) dependia de o agente saber quanto usou, e só o Codex tinha medição. Alternativas:
  - estimar por bytes da conversa, sem considerar o cache;
  - ligar a limpeza da API (`clear_tool_uses_20250919`), que não existe nos clientes de linha de comando.
- **Decisão e justificativa:**
  - **Medição:** lida da telemetria real de cada cliente.
    - Claude: `usage` da última resposta, com cache incluído e `compact_boundary.postTokens`.
    - Codex: `token_count.last_token_usage` e `model_context_window`.
    - Gemini: `tokens` das mensagens `gemini`.
    - Antigravity: `PLANNER_RESPONSE` da transcrição.
  - **Orçamento:** o alvo é min(150 mil, 75% da janela) e o teto é min(200 mil, janela). A janela pode ser ajustada em `.rogp-orca/context.json` (`windows`) ou em `ROGP_CONTEXT_WINDOW`.
  - **Poda:**
    - Claude: saídas de Bash acima de 20 mil caracteres vão para arquivo, e o contexto recebe 6 mil caracteres (começo e fim) mais o caminho, via `updatedToolOutput`.
    - Codex: `tool_output_token_limit = 12000` quando o projeto não define.
    - Gemini (`summarizeToolOutput`, `contextManagement`) e Antigravity (`overwriteResult`): ficam documentados e não são ligados, por serem experimentais ou sem formato garantido.
- **Consequências:** o aviso de limiar e o checkpoint automático usam o mesmo número que o cliente usa para compactar. Saídas grandes continuam acessíveis por arquivo.
- **Condições para revisão:** clientes que exponham a medição por API própria, ou poda que esconda informação necessária (sinal: releitura frequente dos arquivos de saída).
