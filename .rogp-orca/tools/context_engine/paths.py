"""Localização do projeto, do suporte do kit e dos dados derivados fora do Git."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from local_gate import gitenv

TOOLS = Path(__file__).resolve().parents[1]
SUPPORT = TOOLS.parent
# Layout agrupado (.rogp-orca/tools) ou compacto com motor em .rogp-orca/tools;
# no layout plano legado as ferramentas ficam em <raiz>/tools.
ROOT = SUPPORT.parent if SUPPORT.name == ".rogp-orca" else SUPPORT
# Hooks Git (post-checkout, post-merge) exportam GIT_DIR: sem isto, `git -C <hub>` agiria sobre o projeto.
gitenv.settle(ROOT)

DEFAULTS = {
    "include_ext": [
        ".md", ".markdown", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml",
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".sh",
        ".sql", ".c", ".h", ".cpp", ".hpp", ".asm", ".s", ".inc", ".java", ".kt", ".swift",
        ".php", ".lua", ".css", ".scss", ".html", ".vue", ".svelte",
    ],
    "exclude_globs": [
        "**/node_modules/**", "**/vendor/**", "**/dist/**", "**/build/**", "**/.venv/**",
        "**/__pycache__/**", "**/*.min.js", "**/*.min.css", "**/*.map",
        "**/package-lock.json", "**/yarn.lock", "**/pnpm-lock.yaml", "**/*.lock",
        "**/context_engine/**", "**/.consumer-kit.json", "**/.rogp-orca/.cache/**",
    ],
    "max_file_bytes": 262144,
    "chunk_chars": 1600,
    "embedding_model": "minishlab/potion-multilingual-128M",
    "session_target_tokens": 150000,
    "session_limit_tokens": 200000,
    "pack_budget_tokens": 8000,
    "hook_pointer_count": 3,
    "stale_hours": 24,
    "offload_tool_output_chars": 20000,
    "offload_keep_chars": 6000,
    "hub": True,
    "windows": {},
}


def git(*args, cwd=None, check=False):
    # Fora da raiz (o hub, por exemplo), nada do Git do projeto vale: nem o índice do pre-commit.
    base = os.environ if cwd is None or Path(cwd).resolve() == ROOT.resolve() else gitenv.clean()
    result = subprocess.run(["git", "-C", str(cwd or ROOT), *args], capture_output=True,
                            text=True, env={**base, "LC_ALL": "C"})
    if check and result.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result


def is_git():
    return git("rev-parse", "--is-inside-work-tree").stdout.strip() == "true"


def data_dir() -> Path:
    """Diretório por worktree para índice e evidências, nunca versionado."""
    override = os.environ.get("ROGP_CONTEXT_DATA")
    if override:
        path = Path(override)
    else:
        result = git("rev-parse", "--path-format=absolute", "--git-path", "rogp-context")
        path = Path(result.stdout.strip()) if result.returncode == 0 else SUPPORT / ".cache/rogp-context"
    path.mkdir(parents=True, exist_ok=True)
    if not override and path.is_relative_to(SUPPORT) and not (path / ".gitignore").exists():
        (path / ".gitignore").write_text("*\n", encoding="utf-8")
    return path


# Pastas que nunca são do trabalho quando não há Git para listar os arquivos.
PRUNE = {".git", "node_modules", ".venv", "__pycache__"}


def walk_files():
    """Sem Git: arquivos do projeto, sem .git, dependências e o cache do motor (checkpoints automáticos)."""
    skip = {data_dir().resolve(), (SUPPORT / ".cache").resolve()}
    for folder, dirs, names in os.walk(ROOT):
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in PRUNE and (here / d).resolve() not in skip)
        for name in sorted(names):
            yield (here / name).relative_to(ROOT).as_posix()


def cache_home() -> Path:
    """Diretório por máquina com o ambiente de embeddings e o cache de vetores."""
    if os.environ.get("ROGP_CONTEXT_HOME"):
        return Path(os.environ["ROGP_CONTEXT_HOME"]).expanduser()
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "rogp-context"


def state_dir() -> Path:
    for candidate in (SUPPORT / "state", ROOT / "state"):
        if candidate.is_dir():
            return candidate
    return SUPPORT / "state" if SUPPORT != ROOT else ROOT / ".rogp-orca/state"


def tools_rel() -> str:
    return TOOLS.relative_to(ROOT).as_posix() if TOOLS.is_relative_to(ROOT) else str(TOOLS)


def config() -> dict:
    merged = json.loads(json.dumps(DEFAULTS))
    for candidate in (SUPPORT / "context.json", ROOT / ".rogp-orca/context.json"):
        if candidate.is_file():
            override = json.loads(candidate.read_text(encoding="utf-8"))
            for key, value in override.items():
                if key == "exclude_globs_extra":
                    merged["exclude_globs"] = merged["exclude_globs"] + list(value)
                else:
                    merged[key] = value
            break
    return merged


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def safe_project_path(relative: str) -> Path:
    candidate = (ROOT / relative)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError(f"Caminho fora do projeto: {relative}")
    return candidate
