# GATE-002 Ferramentas do portão: gratuitas, offline e com versão e hash fixos

- **Data e estado:** 2026-12-20 · aceito.

- **Contexto e alternativas:** o portão precisa analisar segurança e lint de várias linguagens na VPS Linux e no Mac, sem conta paga, funcionando offline depois da instalação. A instalação precisa ser reproduzível, como o `runtime-lock.json` do motor de contexto (CONTEXT-002). Alternativas avaliadas por função:
  - **Segredos:**
    - TruffleHog: verifica credenciais na rede por padrão e é mais pesado.
    - detect-secrets: só Python, com baseline obrigatório.
  - **SAST:**
    - Semgrep CE: as regras do registro exigem rede a cada execução, e o pacote Python é grande.
    - CodeQL: exige build e licença restrita fora de código aberto.
    - bandit e gosec: cobrem uma linguagem só.
  - **Dependências:**
    - npm/pnpm audit, pip-audit e bundler-audit: um por ecossistema, todos exigem rede e alguns exigem o ambiente instalado.
    - Trivy: duplica o que osv-scanner, hadolint e opengrep já cobrem, e mantém uma base própria grande. Ele entrou depois só para configuração de IaC e scan de imagem ([GATE-004](GATE-004-trivy-iac-e-imagem.md)); dependências continuam com o osv-scanner.
  - **IaC:**
    - Checkov: dezenas de dependências Python, difíceis de fixar com hash.
    - tfsec: incorporado ao Trivy.
  - **Lint de Markdown:** markdownlint-cli2 exige Node em projetos que não usam Node.
  - **Lint de JS/TS sem configuração do projeto:** instalar ESLint no projeto altera o package.json e o lockfile do consumidor.

- **Decisão e justificativa:** `base/tools/local_gate/tools-lock.json` fixa versão e sha256 de cada ferramenta para linux e darwin, x86_64 e arm64. O lock é gerado por `maintenance/lock_gate_tools.py`, que lê o `digest` sha256 das releases do GitHub e os hashes do PyPI. Releases com menos de 7 dias ficam de fora: uma release comprometida tem tempo de ser descoberta antes de chegar aos projetos.

  | Função | Ferramenta (versão no lock) | Por quê |
  |---|---|---|
  | Segredos | gitleaks 8.30.1 | binário único, offline, modos `--staged`, histórico e stdin |
  | SAST | opengrep 2.1.0 + semgrep-rules em commit fixo | fork aberto do Semgrep (LGPL), binário único. As regras ficam em cache, só as de segurança, sem as de auditoria: fora as pastas `audit`, sai todo arquivo cujas regras têm `metadata.subcategory: audit`, como no conjunto padrão do registro (no commit fixado: 345 de 768 arquivos, com as 342 regras `vuln`). O opengrep-rules foi descartado por estar parado desde janeiro de 2025 |
  | IaC e Kubernetes/Compose | mesmas regras (terraform, yaml, dockerfile) | sem ferramenta extra. Somam-se ao `trivy config` da [GATE-004](GATE-004-trivy-iac-e-imagem.md) |
  | Dependências | osv-scanner 2.7.1 | todos os lockfiles numa ferramenta, com base local por ecossistema (`--offline-vulnerabilities`) |
  | Dependências Go | govulncheck v1.11.0 | análise de alcance; `go install` com checksum do sumdb |
  | Dockerfile | hadolint 2.16.1 | padrão de mercado, binário único |
  | Shell | shellcheck 0.12.0 | binário único |
  | Go | golangci-lint 2.16.0 | inclui staticcheck, govet, errcheck, ineffassign, unused e gofmt |
  | JS/TS sem lint do projeto | Biome 2.6.11 | binário único, sem dependências no projeto. ESLint do projeto tem prioridade quando configurado |
  | Python | ruff 0.17.7 | venv com hash, configuração do projeto respeitada |
  | YAML | yamllint 1.38.0 (+ pyyaml, pathspec) | venv com hash |
  | Markdown | rumdl 0.4.2 | binário em wheel, compatível com `.markdownlint.*` |

  - **Instalação:** fica em `~/.cache/rogp-gate`, por máquina. Um binário só fica executável depois de conferido o sha256. O venv instala só wheels, com `--no-deps` e `--require-hashes`.
  - **Regras do opengrep:** o semgrep-rules usa a Semgrep Rules License v1.0, que permite uso interno. O kit baixa as regras no setup e não as redistribui. O formato é o mesmo, e o opengrep carrega todas as regras de segurança do commit fixado sem erro.
  - **Base do osv-scanner:** é atualizada quando tem mais de 24 h e há rede. Sem rede, o portão usa o cache e avisa a idade.
  - **Ferramentas do projeto primeiro:** ESLint, mypy, pyright, RuboCop e clippy vêm do projeto. O kit não instala linguagens (Go, Rust, Node) nem dependências de terceiros no projeto. A exceção é o Ruby, que o portão instala no próprio cache, nunca no projeto, só para o lint (GATE-003).

- **Consequências:**
  - A primeira instalação baixa cerca de 500 MB por máquina. Depois, o portão roda sem rede, salvo a atualização diária da base do osv-scanner e o govulncheck, que avisa e segue quando está offline.
  - Plataformas fora do lock (Windows e Linux 32 bits) recebem pendência explícita.
  - Ruby sem RuboCop no Gemfile, ou máquina sem Ruby, usa o Ruby e o RuboCop fixados pelo portão. Terraform sem binário no sistema usa o OpenTofu fixado ([GATE-003](GATE-003-ruby-gerenciado.md)).

- **Condições para revisão:**
  - `lock_gate_tools.py --check` acusa versões novas elegíveis: revisar mensalmente.
  - Uma ferramenta muda a licença ou é comprometida.
  - O semgrep-rules passa a usar recursos que o opengrep não suporta, que aparecem como erro de regra no passo `security:sast`. Nesse caso, reavaliar a fonte das regras.
