"""Memória em três camadas sobre o mesmo índice do contexto dinâmico.

- episódica: checkpoints publicados (state/), automáticos, briefs, notas da sessão e sessão corrente do hub;
- semântica: glossário, knowledge/, decisões, docs e claims do perfil no hub;
- procedural: procedures/, skills e catálogos de tarefa.

Gravação rápida (caminho quente) só existe para a camada episódica local, fora
do Git. Tudo que mudaria glossário, knowledge/, procedimentos ou o hub vira
candidato no inbox da consolidação (`dream`), revisado antes de ir ao canônico.
"""
from __future__ import annotations

import json
import re

from .evidence import head, now_iso, session_ids
from .paths import data_dir

LAYERS = ("episodic", "semantic", "procedural", "code")
KINDS = ("lesson", "fact", "decision", "preference", "glossary", "procedure", "hub", "note")
SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9\-]{10,}|"
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}|"
    r"(?i:(password|senha|token|secret|api[_-]?key)\s*[:=]\s*\S+)|[\w.+-]+@[\w-]+\.[\w.-]+)")


def redact(text: str) -> str:
    return SECRET.sub("[removido]", text or "")


def _folder():
    path = data_dir() / "memory"
    path.mkdir(exist_ok=True)
    return path


def remember(text, kind="note", tags=None, client=None):
    """Nota episódica local (não versionada), indexada na próxima busca."""
    if kind not in KINDS:
        raise ValueError(f"Tipo inválido: {kind}. Use {', '.join(KINDS)}")
    text = redact(text).strip()
    if not text:
        raise ValueError("Nota vazia")
    entry = {"ts": now_iso(), "kind": kind, "text": text[:4000], "tags": tags or [],
             "head": head(), "session": session_ids(client)}
    with (_folder() / "notes.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def propose(text, target, kind="lesson", source=None, client=None):
    """Candidato para a camada semântica/procedural ou para o hub; aplicado só após revisão."""
    if target not in ("glossary", "knowledge", "procedure", "hub"):
        raise ValueError("Destino deve ser glossary, knowledge, procedure ou hub")
    entry = {"ts": now_iso(), "target": target, "kind": kind, "text": redact(text).strip()[:4000],
             "source": source, "head": head(), "session": session_ids(client)}
    with (_folder() / "inbox.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_jsonl(name):
    path = _folder() / name
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def recall(query, layer=None, k=8):
    from .store import Index
    layers = [layer] if layer else None
    return Index().search(query, k=k, layers=layers)
