"""Configurações padrão de lint que o kit instala quando o projeto não tem a sua.

O setup grava cada arquivo na raiz do projeto só se a linguagem existe e nenhuma
configuração equivalente foi encontrada; nunca sobrescreve. Sem o arquivo na raiz
(por exemplo, removido de propósito), o portão passa esta mesma configuração por
argumento, de modo que a linguagem nunca fica sem lint. Justificativa de cada
regra desligada em `decisions/GATE-001-portao-local.md`.
"""
from __future__ import annotations

RUFF = """\
# Padrão do portão local ROGP (decisions/GATE-001-portao-local.md). Edite à vontade: o kit não sobrescreve.
line-length = 120
target-version = "py310"

[lint]
# Erros do pycodestyle e do pyflakes, avisos e flake8-bugbear: defeitos reais, pouco ruído.
select = ["E", "F", "W", "B"]
# Comprimento de linha é estilo de formatação, não defeito; o formatador do projeto decide.
ignore = ["E501"]
"""

YAMLLINT = """\
# Padrão do portão local ROGP. Edite à vontade: o kit não sobrescreve.
extends: default
rules:
  document-start: disable
  line-length:
    max: 160
    level: warning
  truthy:
    check-keys: false
  comments:
    min-spaces-from-content: 1
"""

RUMDL = """\
# Padrão do portão local ROGP. Edite à vontade: o kit não sobrescreve.
[global]
# Comprimento de linha (MD013) é estilo: os documentos do kit usam um parágrafo por linha.
disable = ["MD013"]

[per-file-ignores]
# CLAUDE.md e GEMINI.md só importam o AGENTS.md (`@./AGENTS.md`): não são documentos com título.
"CLAUDE.md" = ["MD041"]
"GEMINI.md" = ["MD041"]
"**/CLAUDE.md" = ["MD041"]
"**/GEMINI.md" = ["MD041"]
"""

BIOME = """\
{
  "$schema": "https://biomejs.dev/schemas/2.6.11/schema.json",
  "vcs": { "enabled": true, "clientKind": "git", "useIgnoreFile": true },
  "files": { "ignoreUnknown": true },
  "formatter": { "enabled": false },
  "linter": { "enabled": true, "rules": { "preset": "recommended" } }
}
"""

# Padrões que o kit já gravou e que a ferramenta fixada hoje rejeita ou avisa. O setup não sobrescreve
# configuração do projeto: `setup --check` acusa o arquivo idêntico a um destes (LOCAL_GATE.md).
OUTDATED = {
    "biome.json": [(BIOME.replace('"rules": { "preset": "recommended" }', '"rules": { "recommended": true }'),
                    'o Biome 2.6 marca `linter.rules.recommended` como DEPRECATED e o lint:js roda com '
                    '--error-on-warnings; troque por `"rules": { "preset": "recommended" }`')],
}

GOLANGCI = """\
# Padrão do portão local ROGP. Edite à vontade: o kit não sobrescreve.
version: "2"
linters:
  # errcheck, govet, ineffassign, staticcheck e unused.
  default: standard
formatters:
  enable:
    - gofmt
"""

RUBOCOP = """\
# Padrão do portão local ROGP (decisions/GATE-003-ruby-gerenciado.md). Edite à vontade: o kit não sobrescreve.
AllCops:
  NewCops: enable
  SuggestExtensions: false
  # Só os departamentos de defeito e segurança; estilo, layout, métricas e nomes ficam com o projeto.
  DisabledByDefault: true
Lint:
  Enabled: true
Security:
  Enabled: true
"""

# arquivo na raiz → (linguagem, conteúdo, verificação de config existente em detect.Project)
FILES = {
    "ruff.toml": ("python", RUFF, "ruff_config"),
    ".yamllint.yaml": ("yaml", YAMLLINT, "yamllint_config"),
    ".rumdl.toml": ("markdown", RUMDL, "markdown_config"),
    "biome.json": ("javascript", BIOME, "js_lint_config"),
    ".golangci.yml": ("go", GOLANGCI, "golangci_config"),
    ".rubocop.yml": ("ruby", RUBOCOP, "rubocop_config"),
}
