"""Caminhos absolutos da máquina em arquivos versionados.

Um caminho como o da pasta pessoal ou do checkout não vale em outra máquina e mostra quem trabalhou e onde.
O passo lê os arquivos do Git (sem o `exclude` do gate.json) e reprova com arquivo e linha.

Exceções do kit, para o que não identifica a máquina:

- usuários de contêiner e nomes de exemplo em /home e /Users (`node`, `app`, `vscode`, `usuario`...);
- pasta temporária em código e configuração, onde é caminho de execução. Em registros (Markdown, texto, log,
  JSON, CSV, HTML) ela reprova: ali é sobra da saída de um comando.

Exceções do projeto: `host_paths.allow` no gate.json, cada uma com `path` (glob) e `reason`.
"""
from __future__ import annotations

from pathlib import PurePosixPath
import re

from . import env

GENERIC = ("node", "app", "appuser", "user", "nonroot", "runner", "vscode", "coder", "gitpod", "circleci",
           "linuxbrew", "deploy", "Shared", "usuario", "you", "me", "example", "exemplo")
RECORDS = {".md", ".markdown", ".txt", ".log", ".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".html"}
# Início de caminho, e não meio de URL ou de caminho relativo. `file://` faz parte dele.
START = r"(?:(?<![\w.~$:/})>*%-])|(?<=file://)|(?<=\\[nrt]))"
NAME = r"[A-Za-z0-9_]"
HOST = re.compile(START + rf"/(?:srv/{NAME}|Volumes/{NAME}|(?:home|Users)/(?!(?:{'|'.join(GENERIC)})(?![\w.-])){NAME})"
                  r"[^\s'\"`;|&<>(),\\]*")
TEMPORARY = re.compile(START + rf"/(?:private/)?(?:tmp|var/tmp|var/folders)/{NAME}[^\s'\"`;|&<>(),\\]*")
LIMIT = 5_000_000
SHOWN = 40


def exceptions(config):
    """Globs de `host_paths.allow`. Sem `path` ou sem `reason`, o gate.json é recusado."""
    allowed = (config.get("host_paths") or {}).get("allow") or []
    for number, entry in enumerate(allowed):
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry[k].strip()
                                                  for k in ("path", "reason")):
            raise ValueError(f"gate.json: host_paths.allow[{number}] precisa de `path` e `reason`")
    return [entry["path"] for entry in allowed]


def find(name):
    """(linha, caminho) de cada ocorrência no arquivo; arquivo binário ou enorme fica de fora."""
    path = env.ROOT / name
    try:
        if path.stat().st_size > LIMIT:
            return []
        data = path.read_bytes()
    except OSError:
        return []
    if b"\0" in data[:8000]:
        return []
    patterns = [HOST] + ([TEMPORARY] if PurePosixPath(name).suffix.lower() in RECORDS else [])
    return [(number, match.group(0)) for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1)
            for pattern in patterns for match in pattern.finditer(line)]


def scan(names, config):
    allowed = exceptions(config)
    found = [(name, number, path) for name in names if not env.excluded(name, allowed) for number, path in find(name)]
    if not found:
        return 0, f"{len(names)} arquivo(s) sem caminho absoluto da máquina"
    files = len({name for name, _, _ in found})
    lines = [f"{name}:{number}: {path[:160]}" for name, number, path in found[:SHOWN]]
    if len(found) > SHOWN:
        lines.append(f"… e mais {len(found) - SHOWN}")
    return 1, "\n".join([*lines, "", f"{len(found)} caminho(s) da máquina em {files} arquivo(s) versionado(s).",
                         "Troque por caminho relativo, variável ou marcador. Se o caminho é mesmo do ambiente de "
                         "execução, declare o arquivo em host_paths.allow no gate.json, com `path` e `reason` "
                         "(procedures/LOCAL_GATE.md#caminhos-da-máquina)."])
