# portao-local-r4

**Etapa e resultado** Portão local instalado no harnessx (kit cf288e7) sem GitHub Actions: não havia .github/workflows para migrar. Branch chore/local-gate com fixes de audit, dashboard dist, shell, YAML, markdown, Biome, SAST, deps, chmod dos hooks e RuboCop dos templates Ruby/Rails; gate.json com coverage-gate, build+test-sh, e2e-local, dashboard-ci e dashboard-typecheck; e2e com Docker (phase13) em make e2e-docker, fora do portão; Makefile isola as variáveis locais do Git; hooks versionados com o bloco do portão.

**Artefato** sem artefato

**Verificação** verify.py full APROVADO no HEAD 90d9d88: 20 ok, 0 falha (testes, lint, tipos, segurança); setup --check 0 pendência; verify.py status saída 0

**Bloqueio** nenhum registrado

**Próxima ação** Commitar este checkpoint, push sem --no-verify, conferir core.bare/worktree list/branch -a, abrir PR PT-BR para develop com a evidência

**Contexto** 121255 tokens · continuar (claude)

## Evidência

```json
{
 "schema": 1,
 "created_at": "2026-12-20T23:55:43Z",
 "reason": "publish",
 "git": true,
 "branch": "chore/local-gate",
 "head": "90d9d88456a5bc4034a313f27325c3beb3d98970",
 "head_subject": "fix(scaffold): clear RuboCop findings in templates",
 "upstream": {
  "ref": "origin/develop",
  "ahead": 19,
  "behind": 0
 },
 "dirty": [
  "M  .rogp-orca/STATE.md"
 ],
 "dirty_count": 1,
 "diffstat": "1 file changed, 4 insertions(+), 2 deletions(-)",
 "fingerprint": "4de817fa50cd17c3",
 "recent_commits": [
  "90d9d88 fix(scaffold): clear RuboCop findings in templates",
  "1fa2d23 chore(context): update context kit to cf288e7",
  "b9cf0d6 chore(context): update context kit to 90bedc3",
  "e7b2a84 chore(context): update context kit to 879c4b1",
  "a822031 build: serialize concurrent golangci-lint runs"
 ],
 "commands": [
  {
   "ts": "2026-12-20T21:11:34Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage pre-commit",
   "exit": 0,
   "head": "e7b2a844a7117d007b14f562a727063080246f3f",
   "client": null,
   "stage": "pre-commit",
   "summary": "6 ok, 0 falha(s)",
   "fingerprint": "487872cd243409df"
  },
  {
   "ts": "2026-12-20T21:11:41Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage pre-commit",
   "exit": 1,
   "head": "b9cf0d6e857ed22bb87f6d06dba6e2be21269750",
   "client": null,
   "stage": "pre-commit",
   "summary": "3 ok, 1 falha(s): lint:ruby",
   "fingerprint": "15ef25aace8ffcdf",
   "tail": "lint:ruby: ruby/4.0.10-efd2c0b834e70896/ruby-4.0.10/lib/ruby/4.0.0/rubygems.rb:305:in 'Gem.activate_and_load_bin_path'\n$HOME/.cache/rogp-gate/ruby/4.0.10-efd2c0b834e70896/gems/bin/rubocop:36:in '<main>'"
  },
  {
   "ts": "2026-12-20T23:47:48Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage full",
   "exit": 1,
   "head": "b9cf0d6e857ed22bb87f6d06dba6e2be21269750",
   "client": null,
   "stage": "full",
   "summary": "19 ok, 1 falha(s): lint:ruby",
   "fingerprint": "82b66ad5b013cbf1",
   "tail": "lint:ruby: -rails` in internal/scaffoldpkg/templates/rails/.rubocop.yml.\nFor more information, see https://docs.rubocop.org/rubocop/plugin_migration_guide.html."
  },
  {
   "ts": "2026-12-20T23:48:18Z",
   "kind": "test",
   "command": "d=internal/scaffoldpkg/templates/rails; sed -i 's/^require:$/plugins:/' $d/.rubocop.yml; sed -i \"s/gem 'rubocop-rails', '~> 2.24'/gem 'rubocop-rails', '~> 2.28'/\" $d/Gemfile; sed -i 's/rubocop-rails 2.24+/rubocop-rails 2.28+/' $d/scaffold.yaml; for f in $d/config/environment.rb $d/config/routes.rb; do printf '# frozen_string_literal: true\\n\\n%s\\n' \"$(cat $f)\" > $f; done; head -3 $d/.rubocop.yml; g",
   "exit": 0,
   "head": "b9cf0d6e857ed22bb87f6d06dba6e2be21269750",
   "client": "claude",
   "session": "b52ddb75-bc6d-4346-b365-4260137b5e5f",
   "tail": "plugins:\n  - rubocop-rails\n\n  lint:ruby-sintaxe            [kit] …10-7612d4699225d74c/ruby-4.0.10/bin/ruby -wc (+8 arquivo(s))\n  lint:ruby                    [kit] …10-7612d4699225d74c/ruby-4.0.10/bin/ruby $HOME/.cache/rogp-gate/ruby/4.0.10-7612d4699225d74c/gems/bin/rubocop --force-exclusion --cache false --format emacs (+8 arquivo(s))\nrc=0\nok  \tgithub.com/ropeixoto/harnessx/internal/scaffoldpkg\t0.124s"
  },
  {
   "ts": "2026-12-20T23:48:27Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage pre-commit",
   "exit": 0,
   "head": "b9cf0d6e857ed22bb87f6d06dba6e2be21269750",
   "client": null,
   "stage": "pre-commit",
   "summary": "5 ok, 0 falha(s)",
   "fingerprint": "49ba1f7233014d50"
  },
  {
   "ts": "2026-12-20T23:48:40Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage pre-commit",
   "exit": 0,
   "head": "1fa2d23a02611e76ead74c3fb548c3432579b068",
   "client": null,
   "stage": "pre-commit",
   "summary": "5 ok, 0 falha(s)",
   "fingerprint": "1d429e4806d8953d"
  },
  {
   "ts": "2026-12-20T23:54:54Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage full",
   "exit": 0,
   "head": "90d9d88456a5bc4034a313f27325c3beb3d98970",
   "client": null,
   "stage": "full",
   "summary": "20 ok, 0 falha(s)",
   "fingerprint": "96a296d224f285c6"
  },
  {
   "ts": "2026-12-20T23:55:32Z",
   "kind": "gate",
   "command": "python3 .rogp-orca/tools/verify.py --stage pre-commit",
   "exit": 1,
   "head": "90d9d88456a5bc4034a313f27325c3beb3d98970",
   "client": null,
   "stage": "pre-commit",
   "summary": "2 ok, 1 falha(s): lint:markdown",
   "fingerprint": "da8b3002e4572541",
   "tail": "lint:markdown: .rogp-orca/STATE.md:7:30: [MD057] Relative link 'state/portao-local-r4.md' does not exist\n\nIssues: Found 1 issue in 1 file (6ms)"
  }
 ],
 "commands_since_previous": 6,
 "session": {
  "orca_agent_session_id": "5fd2ed3a-6ed2-439a-8095-6fd689d4b688",
  "claude_code_session_id": "b52ddb75-bc6d-4346-b365-4260137b5e5f"
 },
 "meter": {
  "client": "claude",
  "tokens": 121255,
  "window": 1000000,
  "action": "continuar",
  "percent_of_limit": 60.6
 }
}
```
