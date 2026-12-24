"""Raiz do projeto, arquivos do Git, configuração `gate.json` e pasta de dados fora do Git."""
from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
import subprocess

from . import gitenv

TOOLS = Path(__file__).resolve().parents[1]
SUPPORT = TOOLS.parent


def project_root() -> Path:
    """Raiz da worktree que contém as ferramentas (consumidor, worktree ou o próprio kit)."""
    override = os.environ.get("ROGP_GATE_ROOT")
    if override:
        return Path(override).resolve()
    found = gitenv.toplevel(TOOLS)
    if found:
        return found.resolve()
    return (SUPPORT.parent if SUPPORT.name == ".rogp-orca" else SUPPORT).resolve()


ROOT = project_root()
# Dentro de um hook, o GIT_DIR herdado prenderia todo git filho (inclusive gitleaks) ao repositório do hook.
gitenv.settle(ROOT)


def git(*args, cwd=None, input_text=None):
    return subprocess.run(["git", "-C", str(cwd or ROOT), *args], capture_output=True, text=True,
                          input=input_text, env={**os.environ, "LC_ALL": "C"})


def is_git():
    return git("rev-parse", "--is-inside-work-tree").stdout.strip() == "true"


def shallow():
    """Clone raso (`--depth`): o histórico anterior ao commit raso não está no repositório."""
    return git("rev-parse", "--is-shallow-repository").stdout.strip() == "true"


SHALLOW = ("Repositório raso (clone com --depth): o histórico anterior ao commit raso não está aqui, e o gitleaks não "
           "veria segredos em commits antigos. Rode `git fetch --unshallow` e o portão de novo "
           "(procedures/LOCAL_GATE.md#repositório-raso).")


def tools_rel() -> str:
    return TOOLS.relative_to(ROOT).as_posix() if TOOLS.is_relative_to(ROOT) else str(TOOLS)


def support_rel():
    """Pasta do kit no projeto (`.rogp-orca`), quando o layout é agrupado ou compacto."""
    if SUPPORT.name == ".rogp-orca" and SUPPORT.is_relative_to(ROOT):
        return SUPPORT.relative_to(ROOT).as_posix()
    return None


def kit_code_rel():
    """Código do kit no projeto (`.rogp-orca/tools`), fora de lint e SAST: o kit o verifica no próprio portão.

    O resto de `.rogp-orca/` (estado, negócio, documentos e testes do projeto) é conteúdo do projeto e
    passa por todo o portão.
    """
    support = support_rel()
    return f"{support}/tools" if support else None


def config() -> dict:
    """`gate.json` do projeto (em .rogp-orca/ ou na raiz). Ausente: configuração vazia."""
    for candidate in (SUPPORT / "gate.json", ROOT / ".rogp-orca/gate.json", ROOT / "gate.json"):
        if candidate.is_file():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"{candidate}: esperado um objeto JSON")
            return data
    return {}


def data_dir() -> Path:
    """Mesma pasta do motor de contexto (`git rev-parse --git-path rogp-context`), fora do Git."""
    override = os.environ.get("ROGP_CONTEXT_DATA")
    if override:
        path = Path(override)
    else:
        result = git("rev-parse", "--path-format=absolute", "--git-path", "rogp-context")
        path = Path(result.stdout.strip()) if result.returncode == 0 else ROOT / ".rogp-orca/.cache/rogp-context"
    path.mkdir(parents=True, exist_ok=True)
    return path


def scope():
    """Escopo do kit no projeto: `local` (fora do Git, sem alterar arquivo rastreado) ou `project`."""
    path = data_dir() / "client-scope"
    value = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    return value if value in ("project", "local") else "project"


def exclude_locally(names):
    path = Path(git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude").stdout.strip())
    current = path.read_text(encoding="utf-8") if path.is_file() else ""
    missing = [f"/{n}" for n in names if f"/{n}" not in current.splitlines()]
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(("" if current.endswith("\n") or not current else "\n")
                         + "# rogp-gate (escopo local)\n" + "\n".join(missing) + "\n")


def excluded(path: str, patterns) -> bool:
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.rstrip("/") + "/*") or path.startswith(p.rstrip("/") + "/")
               for p in patterns)


# Sem Git não há .gitignore que tire dependências, bytecode e caches das ferramentas da lista.
PRUNE = {".git", "node_modules", ".venv", "__pycache__", ".ruff_cache", ".rumdl_cache", ".mypy_cache", ".pytest_cache"}


def cache_dirs() -> list[Path]:
    """Caches do kit dentro do projeto quando não há Git: checkpoints, logs, evidência e backups."""
    return [ROOT / ".rogp-orca/.cache", SUPPORT / ".cache"]


def walk_files():
    """Sem Git: arquivos do projeto, sem links, dependências, caches e o que o próprio kit gera."""
    skip = {path.resolve() for path in cache_dirs()}
    override = os.environ.get("ROGP_CONTEXT_DATA")
    if override and Path(override).resolve() != ROOT:
        skip.add(Path(override).resolve())
    for folder, dirs, names in os.walk(ROOT):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d not in PRUNE and (here / d).resolve() not in skip]
        for name in names:
            path = here / name
            if not name.endswith(".pyc") and path.is_file() and not path.is_symlink():
                yield path.relative_to(ROOT).as_posix()


def project_files(include_support=False) -> list[str]:
    """Arquivos rastreados e novos não ignorados, relativos à raiz, sem os excluídos em gate.json.

    Sem Git, todos os arquivos da pasta menos os de `walk_files`."""
    if is_git():
        listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout.split("\0")
        names = sorted({n for n in listed if n and (ROOT / n).is_file() and not (ROOT / n).is_symlink()})
    else:
        names = sorted(walk_files())
    patterns = list(config().get("exclude", []))
    kit_code = kit_code_rel()
    if kit_code and not include_support:
        patterns.append(kit_code)
    return [n for n in names if not excluded(n, patterns)]


def staged_files() -> list[str]:
    listed = git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR").stdout.split("\0")
    patterns = list(config().get("exclude", []))
    kit_code = kit_code_rel()
    if kit_code:
        patterns.append(kit_code)
    return [n for n in listed if n and (ROOT / n).is_file() and not excluded(n, patterns)]


def head():
    result = git("rev-parse", "HEAD")
    return result.stdout.strip() if result.returncode == 0 else None
