# Tarefas do HarnessX

Procedimentos para o trabalho recorrente deste repositório. Cada seção é carregada sozinha por `rogp_context.py pack <tarefa>`. Os passos resumem as regras de `CONTRIBUTING.md`, `AGENTS.md` e da documentação de cada subsistema. Quando houver divergência, vale o documento do projeto citado.

## validar-ci-local

Quando usar: antes de abrir ou atualizar qualquer PR. Não existe GitHub Actions; a evidência é local.

1. Rode `python3 .rogp-orca/tools/verify.py setup --check` e confirme 0 pendências (ferramentas, hooks e configurações de lint).
2. Rode `python3 .rogp-orca/tools/verify.py`. Os comandos do projeto estão em `.rogp-orca/gate.json`: `make coverage-gate` (testes com race e limites de cobertura), `make build test-sh`, `make e2e-local`, `make dashboard-ci` e, nos tipos, `make dashboard-typecheck`. O kit soma lint de todas as linguagens (golangci-lint pelo `make lint`), segredos, SAST e dependências.
3. Se mudou a superfície da CLI, confirme que o `scripts/e2e-phase*.sh` correspondente cobre o comando. Os e2e que precisam do daemon Docker ficam em `make e2e-docker`, fora do portão; rode-os quando a mudança tocar contêineres.
4. Cole no PR o resumo do `verify.py` (passos ok e falhos) e o `setup --check`. Um passo vermelho entra como pendência, com a saída.

Prova de aceite: `verify.py status` sai com 0 e o checkpoint traz a entrada `gate` com exit 0 no HEAD.
Armadilhas: usar `--no-verify`; dispensar achado sem justificativa no próprio arquivo; tratar `make check` como gate de merge.

## adicionar-sensor

Quando usar: uma verificação determinística nova, universal ou de um rule pack de stack.

1. Confirme que a verificação é determinística. Sensor não chama LLM; revisão semântica fica no crítico.
2. Scanner em Go puro: crie um tipo que implementa `Sensor` (`ID`, `Category`, `Kind`, `AppliesTo`…) e registre em `sensors.Catalog`. Ferramenta externa: use `ShellSensor` com `OptionalTool: true`, para que a falta do binário pule sem falhar.
3. Escreva os testes do caso que falha e do caso que passa, pela interface do sensor.
4. Documente o ID e quando ele se aplica em `docs/sensors.md`. Se o sensor embute padrões de segredo ou comando, avalie a entrada em `.harnessignore` para o autoexame.
5. Rode `harness check` num projeto de exemplo e `make ci`.

Prova de aceite: sensor listado por `harness sensor list` no stack certo, testes de falha e de sucesso e `docs/sensors.md` atualizado.
Armadilhas: chamar rede ou LLM dentro do sensor; bloquear por aviso de lint sem configuração explícita; apagar teste para o sensor passar, o que `forbidden_files` bloqueia.

## adicionar-adaptador-agente

Quando usar: suportar uma nova CLI de agente ou atualizar uma existente.

1. Gere o esqueleto com `harness agent discover <binário> > .harness/config/agents/<id>.yaml`.
2. Preencha healthcheck, argumentos de execução, caminhos JSON em `output.*` e `failure_detection`. Fixe os modelos.
3. Rode `harness agent certify <id>` até `passed`. Use `--skip-run` só onde o binário não está instalado, e registre isso.
4. Leve o YAML para `internal/app/agentcmd/bundled/`, atualize `templates/agents/` e estenda `docs/agents.md`.
5. Se o roteador deve usar o agente, ajuste a rota (`harness config set --task … --primary …`) e teste o fallback.

Prova de aceite: certificação `passed` com a nota registrada, YAML embutido e `docs/agents.md` com o novo ID.
Armadilhas: importar código do fornecedor no núcleo em vez de passar pelo contrato; classificar 429 como falha permanente e cortar a cadeia de fallback.

## alterar-comando-cli

Quando usar: criar um comando ou mudar flags, saída ou códigos de saída da CLI `harness`.

1. Gere ou atualize a spec: `harness feature "<pedido>" --yes` e revise `.harness/artifacts/specs/<id>.md`.
2. Implemente em `cmd/harness/cmd_*.go`, com a lógica em `internal/app/<x>cmd` e o domínio sem imports. Respeite os limites de lint: arquivo ≤ 400 linhas, gocognit ≤ 25, gocyclo ≤ 15.
3. Toda string de interface passa por `i18n.T("chave")`, com a cópia em inglês em `internal/platform/i18n/locales/en.json`. Valores repetidos vão para `internal/platform/constants`.
4. Teste na interface pública do comando e cubra o fluxo no `scripts/e2e-phase*.sh` correspondente.
5. Atualize `docs/COMMANDS.md`, o `README.md` se o comando estiver na lista principal, e o `CHANGELOG.md` na release.
6. Rode `make e2e-all` e `make ci`.

Prova de aceite: spec revisada, teste de interface e e2e verdes, e `docs/COMMANDS.md` coerente com `harness <comando> --help`.
Armadilhas: misturar trabalho de outra fase (declare no PR); deixar string literal fora do i18n; mudar código de saída sem atualizar os scripts e2e que dependem dele.

## alterar-dashboard

Quando usar: mudar a API REST local ou a SPA React do dashboard.

1. Leia `docs/dashboard.md` (REST, SPA, segurança) e `docs/dashboard-scope.md`.
2. Backend em `internal/adapters/http`: handler com teste ao lado (`handlers_test.go` e afins). Defina a resposta para estado ausente; a issue #1 registra um 404 em `/api/profile` quando o índice nunca rodou.
3. Frontend em `web/dashboard/src`, com TypeScript estrito e React Query. Rode `make dashboard-test` e, para fluxo visual, os testes Playwright em `web/dashboard/playwright`.
4. Rode `make dashboard-build` antes de `make check`, porque o binário embute `web/dashboard/dist`.

Prova de aceite: testes Go do handler, Vitest verde e captura ou saída do fluxo alterado no PR.
Armadilhas: expor o servidor fora de localhost sem revisar `docs/dashboard.md` ("Security"); deixar `.js` gerado em `web/dashboard/src`, que o `.gitignore` exclui.

## publicar-release

Quando usar: o dono decide cortar uma versão. Release é local; não há pipeline hospedado.

1. Confirme a versão nova contra a última tag (`gh release list`) e atualize o `CHANGELOG.md`.
2. Na branch e no commit escolhidos pelo dono, rode `VERSION=vX.Y.Z make cd`: dashboard, `make ci`, segurança, licenças, SBOM e `make release`. O release falha se um binário passar de 40 MiB.
3. Confira as somas em `dist/` com `(cd dist && sha256sum -c *.sha256)` (no macOS sem `sha256sum`, use `shasum -a 256 -c *.sha256`).
4. Gere a fórmula com `scripts/gen-brew-formula.sh vX.Y.Z > Formula/harness.rb` e publique os artefatos na release do GitHub.

Prova de aceite: release no GitHub com tarballs e `.sha256`, `CHANGELOG.md` e `Formula/harness.rb` na mesma versão.
Armadilhas: publicar sem `make cd` verde; esquecer a fórmula. Hoje `Formula/harness.rb` declara 0.104.0 e a última release é v0.171.0.
