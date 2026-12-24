"""Limpeza do que vai para checkpoints publicados e memória: segredos e caminhos do host.

Caminhos dentro do projeto ficam relativos à raiz; os de fora viram marcadores
(`$HOME`, `<tmp>`, `<fora-do-projeto>`), em Linux e macOS. Caminhos de sistema
(`/usr/bin/python3`, `/dev/null`) não identificam a máquina e ficam como estão.
O usuário do sistema e o nome da máquina (curto e completo) viram `<usuario>` e
`<host>`, inclusive em `usuario@host` de ssh, scp, rsync e afins.
"""
from __future__ import annotations

from functools import lru_cache
import getpass
import os
from pathlib import Path
import re
import socket
import tempfile

SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9\-]{10,}|"
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}|"
    r"(?i:(password|senha|token|secret|api[_-]?key)\s*[:=]\s*\S+)|[\w.+-]+@[\w-]+\.[\w.-]+)")
# Onde um caminho absoluto pode começar: depois de espaço, aspas, `=`, `:` ou início; de um `\\n` escrito por
# extenso (saída em JSON); ou de uma opção curta colada (`-I/home/<pessoa>`).
START = r"(?:(?<![\w.~$/-])|(?<=\\[nrt])|(?<=[\s'\"=]-[A-Za-z]))"
# Um esquema sem servidor (`file:///srv/<pasta>`, `webpack-internal:///srv/<pasta>`) faz parte do caminho.
PATH = re.compile(START + r"(?:[A-Za-z][\w+.-]*://)?(/(?!/)[^\s'\"`;|&<>(),\\]+)")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TMP = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/", "/var/tmp/")
HOST = ("/srv/", "/home/", "/Users/", "/opt/", "/mnt/", "/Volumes/", "/root/", "/var/", "/private/",
        "/data/", "/workspace/", "/workspaces/", "/media/", "/nix/store/")


# Nomes genéricos demais para mascarar como palavra solta (ainda saem em usuario@host).
COMMON = {"root", "user", "admin", "ubuntu", "runner", "app", "dev", "test", "localhost", "localdomain", "local"}
# usuario@host em forma remota: depois de ssh/scp/rsync/sftp/mosh/git, seguido de ":", ou com host IPv4.
REMOTE = re.compile(r"(?<![\w.@/-])([A-Za-z_][\w.-]*)@([A-Za-z0-9][\w.-]*[A-Za-z0-9]|\d{1,3}(?:\.\d{1,3}){3})(?=(:)|[\s'\"`;|&)]|$)")
TOOLS = re.compile(r"\b(ssh|scp|rsync|sftp|mosh|ssh-copy-id)\b")
IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
# Nome inteiro, como palavra ou segmento de caminho (/home/<pessoa>/, ana@host, "por ana."), nunca dentro de
# outro nome: `.ana` (pasta oculta, como .rogp-orca para o usuário rogp-orca), `ana-2`, `ana.log`.
WHOLE = r"(?<![\w.-]){}(?![\w-]|\.[\w-])"


@lru_cache(maxsize=1)
def identity():
    """Usuário atual e nomes da máquina (curto e completo); getfqdn pode consultar o DNS, uma vez só."""
    users, hosts = set(), set()
    for getter in (getpass.getuser, lambda: os.environ.get("USER"), lambda: os.environ.get("LOGNAME")):
        try:
            value = getter()
        except (OSError, KeyError):
            value = None
        if value:
            users.add(value)
    for getter in (socket.gethostname, socket.getfqdn, lambda: os.environ.get("HOSTNAME")):
        try:
            value = getter()
        except OSError:
            value = None
        if value:
            hosts.update({value, value.split(".")[0]})
    return frozenset(users), frozenset(hosts)


def scrub_identity(text: str, users=None, hosts=None) -> str:
    """Mascara usuário e máquina: `usuario@host` remoto e as palavras soltas conhecidas."""
    if users is None or hosts is None:
        found_users, found_hosts = identity()
        users = found_users if users is None else users
        hosts = found_hosts if hosts is None else hosts
    users = {u for u in users if u and len(u) >= 2} - {"<usuario>"}
    hosts = {h for h in hosts if h and len(h) >= 2}
    text = text or ""
    remote = bool(TOOLS.search(text))

    def pair(match):
        user, host, colon = match.group(1), match.group(2), match.group(3)
        if remote or colon or IPV4.fullmatch(host) or user in users or host in hosts or host.split(".")[0] in hosts:
            return "<usuario>@<host>"
        return match.group(0)

    text = REMOTE.sub(pair, text)
    for marker, names in (("<host>", hosts), ("<usuario>", users)):
        for name in sorted(names - COMMON, key=len, reverse=True):
            text = re.sub(WHOLE.format(re.escape(name)), marker, text)
    return text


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
        path = match.group(1)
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
        return match.group(0)

    # Cor do terminal colada no caminho ("\\x1b[36m/srv/<pasta>") esconderia o começo dele.
    text = ANSI.sub("", text or "")
    # O token de PATH para no espaço: raiz, HOME ou tmp com espaço ("/home/<a b>") seriam cortados ao meio
    # e o resto vazaria. Esses caminhos conhecidos são trocados antes, pelo texto inteiro.
    known = [(base, lambda rest: rest[1:] or ".") for base in roots]
    known += [(t.rstrip("/"), lambda rest: "<tmp>") for t in temps]
    if home and home != "/":
        known.append((home, lambda rest: "$HOME" + rest))
    for base, mapped in sorted(known, key=lambda item: len(item[0]), reverse=True):
        if not any(ch.isspace() for ch in base):
            continue
        pattern = re.compile(START + r"(?:[A-Za-z][\w+.-]*://)?" + re.escape(base) + r"(/[^\s'\"`;|&<>(),]*)?(?![^\s'\"`;|&<>(),/])")
        text = pattern.sub(lambda match, mapped=mapped: mapped(match.group(1) or ""), text)
    text = PATH.sub(replace, text)
    # A raiz e o HOME desta máquina não saem nem no meio de outro texto (`http://localhost:5173/@fs/srv/...`).
    # Só com duas pastas ou mais: `/app` ou `/root` apareceriam em endereços que não são caminhos daqui.
    for base, mapped in [(b, "") for b in roots] + [(home, "$HOME/")]:
        if base.count("/") >= 2:
            text = re.sub(r"(\w?)" + re.escape(base) + r"(?:/|(?![\w.-]))",
                          lambda m, mapped=mapped: (m.group(1) + "/" if m.group(1) else "") + mapped, text)
    return text


def clean(value, **where):
    """Aplica caminhos e segredos em textos, listas e dicionários (antes de serializar)."""
    if isinstance(value, str):
        return redact(scrub_identity(scrub_paths(value, **where)))
    if isinstance(value, list):
        return [clean(item, **where) for item in value]
    if isinstance(value, dict):
        return {key: clean(item, **where) for key, item in value.items()}
    return value
