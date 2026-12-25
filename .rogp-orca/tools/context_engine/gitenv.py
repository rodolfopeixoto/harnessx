"""Ambiente do Git dentro de hooks.

Num hook, o Git exporta GIT_DIR (relativo na worktree principal, absoluto numa worktree
ligada) e às vezes GIT_WORK_TREE e GIT_INDEX_FILE. Um `git -C <pasta>` filho respeita essas
variáveis e ignora a pasta: `git -C .rogp-orca/tools rev-parse --show-toplevel` devolve a
própria pasta tools, e um `git -C <outro repositório>` age sobre o repositório do hook.

`settle(root)` remove GIT_DIR e afins do processo quando apontam para o mesmo repositório
que o Git acha a partir de `root` (o caso dos hooks): os filhos voltam a descobrir o
repositório pela pasta. GIT_INDEX_FILE fica, em caminho absoluto, porque no pre-commit ele
indica o índice que vai ser commitado (`git commit -a` ou com caminhos usa um índice
temporário). Variáveis que apontam para outro repositório foram postas de propósito e ficam.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_PREFIX")
# `git rev-parse --local-env-vars` (Git 2.43) e afins: tudo que prende o Git a um repositório.
REPOSITORY = frozenset((*LOCATION, "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                        "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_IMPLICIT_WORK_TREE",
                        "GIT_GRAFT_FILE", "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE",
                        "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
                        "GIT_QUARANTINE_PATH"))


def _local_vars():
    """Lista do próprio Git instalado (versões novas podem acrescentar variáveis), somada à fixa."""
    try:
        listed = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                                env={k: v for k, v in os.environ.items() if k not in REPOSITORY}, cwd=os.sep)
    except OSError:
        return REPOSITORY
    return REPOSITORY | {name for name in listed.stdout.split() if name.startswith("GIT_")}


_LOCAL = None


def clean(base=None):
    """Cópia do ambiente sem nenhuma variável local de repositório do Git. É o ambiente de todo comando do
    projeto (testes, lint, tipos, segurança, advisory, instalação): um teste que faz `git -C <tmp> init`
    e commit não pode agir sobre o repositório do hook (índice, objetos, config)."""
    global _LOCAL
    if _LOCAL is None:
        _LOCAL = _local_vars()
    return {k: v for k, v in (os.environ if base is None else base).items() if k not in _LOCAL}


def toplevel(path):
    """Raiz da worktree que contém `path`, descoberta pela pasta (nunca pelo GIT_DIR herdado)."""
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True,
                                text=True, env=clean())
    except OSError:
        return None
    return Path(result.stdout.strip()) if result.returncode == 0 and result.stdout.strip() else None


def _absolute_git_dir(path):
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "--absolute-git-dir"], capture_output=True,
                                text=True, env=clean())
    except OSError:
        return None
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 and result.stdout.strip() else None


def settle(root):
    """Tira do processo o GIT_DIR (e afins) herdado do hook quando ele é o repositório de `root`."""
    inherited = os.environ.get("GIT_DIR")
    if not inherited:
        return
    cwd = Path.cwd()
    ours = _absolute_git_dir(root)
    if ours is None or (cwd / inherited).resolve() != ours:
        return
    index = os.environ.get("GIT_INDEX_FILE")
    if index:
        os.environ["GIT_INDEX_FILE"] = str((cwd / index).resolve())
    for name in LOCATION:
        os.environ.pop(name, None)
