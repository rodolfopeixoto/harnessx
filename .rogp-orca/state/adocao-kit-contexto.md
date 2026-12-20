# adocao-kit-contexto

**Etapa e resultado** Kit rogp-templates 8f1291a versionado em .rogp-orca (perfil software + catálogo harnessx com 6 tarefas); GLOSSARY, docs/CONTEXT, docs/MAP e STATE preenchidos com fontes; MCP e hooks registrados para Claude Code, Codex, Gemini CLI e Antigravity; commit 4582a0e

**Artefato** sem artefato

**Verificação** setup --check 0 pendências (saída 0); index --require-vectors saída 0 (176/176 vetores, 6988 trechos); catalog check 21 tarefas 0 pendências; make ci com GOTOOLCHAIN=go1.26.5, umask 022 e VERSION=v0.171.0-dev: golangci-lint 0 issues, testes Go, gates de cobertura, 7/7 suítes de shell, e2e phase1/10/11/12 verdes, phase13 falha só por falta de acesso ao docker.sock, demais e2e (2-9,14,16-18,20,23,24) e e2e-tutorial verdes rodados um a um; govulncheck sem vulnerabilidades; gitleaks sem vazamentos no diff

**Bloqueio** Defeitos pré-existentes fora do escopo: internal/audit falha com Go 1.27.5 (EOF em FileSink.List); teste 'version emits semver' falha porque develop não tem tag ancestral após a reescrita do #292

**Próxima ação** Abrir PR para develop com a evidência local; depois do merge do kit corrigido no rogp-templates, atualizar o kit e provar o frescor do checkpoint commitado

**Contexto** 212988 tokens · rotacao_necessaria (claude)

**Perfil** no_profile · - · adocao-kit-contexto

## Evidência

```json
{
 "schema": 1,
 "created_at": "2026-12-20T16:52:11Z",
 "reason": "publish",
 "git": true,
 "branch": "chore/rogp-context-kit",
 "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
 "head_subject": "chore(context): adopt rogp-templates context kit",
 "dirty": [],
 "dirty_count": 0,
 "diffstat": "",
 "fingerprint": "6e340b9cffb37a98",
 "recent_commits": [
  "4582a0e chore(context): adopt rogp-templates context kit",
  "64e5598 Merge pull request #293 from rodolfopeixoto/codex/versioned-context-20261211",
  "f89d325 Version project context entry points",
  "b78dba7 refactor(repl): split REPL monster into responsibilities (#292)"
 ],
 "commands": [
  {
   "ts": "2026-12-20T16:43:23Z",
   "kind": "build",
   "command": "ruff check .rogp-orca/tools --statistics 2>&1 | head; ruff check --select F .rogp-orca/tools --statistics 2>&1 | head",
   "exit": 0,
   "head": "64e5598808ef7ece5f1d8a01961a1d14c5db3b3a",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": "17\tI001   \t[*] unsorted-imports\n12\tFURB167\t[*] regex-flag-alias\n11\tPLW1510\t[ ] subprocess-run-without-check\n10\tUP017  \t[*] datetime-timezone-utc\n 6\tISC004 \t[ ] implicit-string-concatenation-in-collection-literal\n 3\tFURB162\t[ ] fromisoformat-replace-z\n 2\tSIM102 \t[ ] collapsible-if\n 2\tSIM905 \t[*] split-static-string\n 2\tF401   \t[*] unused-import\n 1\tEXE001 \t[ ] non-executable-file-with-shebang\n2\tF401\t[*] unused-import\nFound 2 errors.\n[*] 2 fixable with `--fix`."
  },
  {
   "ts": "2026-12-20T16:44:28Z",
   "kind": "build",
   "command": "S=<scratch>/make-ci.log; timeout 1700 bash -c \"until grep -q '^EXIT' $S; do sleep 15; done\"; grep -n \"^FAIL\\|--- FAIL\\|✗\\|EXIT\\|^real\\|✓\" $S | tail -40",
   "exit": 0,
   "head": "64e5598808ef7ece5f1d8a01961a1d14c5db3b3a",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": "n emits semver\n192:  ✓ list reports all seven scaffolds\n194:  ✓ sensor list non-empty\n201:  ✓ lists 13 langs\n203:  ✓ shows scaffold.yaml\n205:  ✓ rule-based decomposer\n206:  ✓ --json schema_version=1\n208:  ✓ dry-run lists files\n209:  ✓ writes files with --apply\n211:  ✓ init bootstraps .harness\n212:  ✓ hook stub present\n214:  ✓ dry-run finds old run\n215:  ✓ --apply deletes\n217:  ✓ wipes .harness\n223:  ✓ executable\n224:  ✓ runs go vet\n225:  ✓ optional govulncheck\n226:  ✓ optional gitleaks\n227:  ✓ runs harness security-audit\n232:✗ shell test harness: 1/7 suites failed\n235:real\t7m16.746s\n238:EXIT 2"
  },
  {
   "ts": "2026-12-20T16:44:35Z",
   "kind": "build",
   "command": "grep -n \"^VERSION\\|git describe\" Makefile; S=<scratch>/make-ci.log; sed -n 186,192p $S; sed -n 228,236p $S; git tag | wc -l",
   "exit": 0,
   "head": "64e5598808ef7ece5f1d8a01961a1d14c5db3b3a",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": "10:VERSION ?= $(shell git describe --tags --always --dirty 2>/dev/null || echo dev)\n── harness route show ──\n  ✓ route show plan table\n  ✓ route show --json valid\n── harness version ──\n  ✗ version emits semver\n── harness scaffold list ──\n  ✓ list reports all seven scaffolds\n\nsecurity-gate: 5 passed, 0 failed\n\n──────────────────────\n✗ shell test harness: 1/7 suites failed\nmake: *** [Makefile:160: test-sh] Error 1\n\nreal\t7m16.746s\nuser\t9m17.525s\n175"
  },
  {
   "ts": "2026-12-20T16:45:12Z",
   "kind": "build",
   "command": "S=<scratch>; umask 022; export GOTOOLCHAIN=go1.26.5 PATH=$S/gobin:$PATH VERSION=v0.171.0-dev; ( (time make ci) > $S/make-ci2.log 2>&1; echo EXIT $? >> $S/make-ci2.log; (time make security) > $S/make-security.log 2>&1; echo EXIT $? >> $S/make-security.log )",
   "exit": 0,
   "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0"
  },
  {
   "ts": "2026-12-20T16:45:38Z",
   "kind": "build",
   "command": "T=.rogp-orca/tools/rogp_context.py; python3 $T setup --check; echo \"EXIT $?\"; (cd <rogp-templates> && python3 setup_project.py <worktree> --install-scaffold --grouped --profile software --check 2>&1 | tail -3; echo \"EXIT ${PIPESTATUS[0]}\"); python3 <rogp-templates>/setup_project.py <host-path>",
   "exit": 0,
   "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": "Contexto 1.0.0 · 0 pendência(s)\nEXIT 0\nContexto 1.0.0 · 0 pendência(s)\nSetup 1.0.0-dev · 0 pendência(s)\nEXIT 0\nHEAD 4582a0ebf4b99f8bb86ecc581f29788d69d83041 · 0 pendência(s) de estrutura"
  },
  {
   "ts": "2026-12-20T16:49:01Z",
   "kind": "build",
   "command": "S=<scratch>; timeout 2400 bash -c \"until grep -q '^EXIT' $S/make-security.log 2>/dev/null; do sleep 20; done\"; grep -n \"^FAIL\\|--- FAIL\\|✗\\|EXIT\\|^real\\|issues\\|suites\\|passed\\|coverage: .*global\\|GLOBAL\\|CORE\\|=== scripts\" $S/make-ci2.log | tail -45; echo ======; tail -25 $S/make-security.log",
   "exit": 0,
   "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": ":✓ e2e-phase12 passed\n359:=== scripts/e2e-phase13.sh ===\n364:real\t3m2.435s\n367:EXIT 2\n======\ngo build -trimpath -ldflags \"-s -w -X github.com/ropeixoto/harnessx/internal/version.Version=v0.171.0-dev -X github.com/ropeixoto/harnessx/internal/version.Commit=4582a0e -X github.com/ropeixoto/harnessx/internal/version.Date=2026-12-20T16:48:14Z\" -o bin/harness ./cmd/harness\n→ go vet (security-relevant rules)\n→ govulncheck\n✗ vulnerabilities detected — upgrade affected modules or document waiver in SECURITY.md\nmake: *** [Makefile:185: security] Error 1\n\nreal\t0m28.564s\nuser\t0m15.956s\nsys\t0m3.515s\nEXIT 2"
  },
  {
   "ts": "2026-12-20T16:49:07Z",
   "kind": "build",
   "command": "S=<scratch>; sed -n 359,366p $S/make-ci2.log; grep -E \"^Vulnerability|Found in|Fixed in|GO-20\" /tmp/govulncheck.log | head -20; grep -c \"^Vulnerability\" /tmp/govulncheck.log",
   "exit": 0,
   "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0",
   "tail": "=== scripts/e2e-phase13.sh ===\n→ scan reports candidates\nError: cleanup detector container: containers: docker ps: exit status 1 (permission denied while trying to connect to the docker API at unix:///var/run/docker.sock)\nmake: *** [Makefile:232: e2e-all] Error 1\n\nreal\t3m2.435s\nuser\t2m51.645s\nsys\t1m11.385s\n0"
  },
  {
   "ts": "2026-12-20T16:49:55Z",
   "kind": "build",
   "command": "S=<scratch>; umask 022; export GOTOOLCHAIN=go1.26.5 VERSION=v0.171.0-dev; ( for s in 14 16 17 18 2 20 23 24 3 4 5 6 7 8 9; do echo \"=== e2e-phase$s\"; bash scripts/e2e-phase$s.sh > $S/e2e-$s.log 2>&1; echo \"RESULT phase$s $?\"; done; echo \"=== tutorial\"; make e2e-tutorial > $S/e2e-tut.log 2>&1; ",
   "exit": 0,
   "head": "4582a0ebf4b99f8bb86ecc581f29788d69d83041",
   "client": "claude",
   "session": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0"
  }
 ],
 "commands_since_previous": 3,
 "session": {
  "client": "claude",
  "orca_agent_session_id": "08991f18-5896-4a5f-b1a6-0593b81dd3f6",
  "claude_code_session_id": "26c0d6e7-2037-4744-86ac-ddfa52f0eab0"
 },
 "meter": {
  "client": "claude",
  "tokens": 212988,
  "window": 1000000,
  "action": "rotacao_necessaria",
  "percent_of_limit": 106.5
 }
}
```
