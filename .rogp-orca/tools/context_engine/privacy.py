"""Limpeza do que vai para checkpoints publicados e memória: segredos e caminhos do host.

Caminhos dentro do projeto ficam relativos à raiz; os de fora viram marcadores
(`$HOME`, `<tmp>`, `<fora-do-projeto>`), em Linux e macOS. Caminhos de sistema
(`/usr/bin/python3`, `/dev/null`) não identificam a máquina e ficam como estão.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile

SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9\-]{10,}|"
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}|"
    r"(?i:(password|senha|token|secret|api[_-]?key)\s*[:=]\s*\S+)|[\w.+-]+@[\w-]+\.[\w.-]+)")
# Caminho absoluto como token de comando: começa em / depois de espaço, aspas, = ou início.
PATH = re.compile(r"(?<![\w.~$:/-])/[^\s'\"`;|&<>(),]+")
TMP = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/", "/var/tmp/")
HOST = ("/srv/", "/home/", "/Users/", "/opt/", "/mnt/", "/Volumes/", "/root/", "/var/", "/private/",
        "/data/", "/workspace/", "/workspaces/", "/media/", "/nix/store/")


def redact(text: str) -> str:
    return SECRET.sub("[removido]", text or "")


def _roots(root):
    """A raiz como escrita e resolvida (no macOS /var é link para /private/var)."""
    found = []
    for item in (root, Path(root).resolve() if root else None):
        text = str(item).rstrip("/") if item else ""
        if text and text not in found:
            found.append(text)
    return sorted(found, key=len, reverse=True)


def scrub_paths(text: str, root=None, home=None, tmp=None) -> str:
    from .paths import ROOT
    roots = _roots(root if root is not None else ROOT)
    home = str(home if home is not None else os.environ.get("HOME") or Path.home()).rstrip("/")
    temps = [t.rstrip("/") + "/" for t in ([tmp] if tmp else [tempfile.gettempdir(), os.environ.get("TMPDIR") or ""]) if t]

    def replace(match):
        path = match.group(0)
        for base in roots:
            if path == base:
                return "."
            if path.startswith(base + "/"):
                return path[len(base) + 1:]
        if path.startswith(TMP) or any(path.startswith(t) for t in temps):
            return "<tmp>"
        if home and home != "/" and (path == home or path.startswith(home + "/")):
            return "$HOME" + path[len(home):]
        if path.startswith(HOST) or path in {h.rstrip("/") for h in HOST}:
            return "<fora-do-projeto>"
        return path

    return PATH.sub(replace, text or "")


def clean(value, **where):
    """Aplica caminhos e segredos em textos, listas e dicionários (antes de serializar)."""
    if isinstance(value, str):
        return redact(scrub_paths(value, **where))
    if isinstance(value, list):
        return [clean(item, **where) for item in value]
    if isinstance(value, dict):
        return {key: clean(item, **where) for key, item in value.items()}
    return value
