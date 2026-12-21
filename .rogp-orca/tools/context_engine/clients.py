"""Registro do servidor MCP e dos hooks em cada cliente, sem apagar configuração alheia.

| Cliente | MCP | Hooks | Observação |
| Claude Code | `.mcp.json` + `enabledMcpjsonServers` em `.claude/settings.json` | `.claude/settings.json` | servidor de projeto pede aprovação numa pasta não confiável |
| Codex | `.codex/config.toml` (bloco gerenciado) | `.codex/hooks.json` | projeto precisa ser confiável e os hooks revisados em `/hooks` |
| Gemini CLI | `.gemini/settings.json` | `.gemini/settings.json` | pasta precisa ser confiável (trusted folders) |
| Antigravity | `.agents/plugins/rogp-context/mcp_config.json` | `.agents/plugins/rogp-context/hooks.json` | plugin de workspace habilitado por padrão |

Escopo `local` (kit fora do Git, como nos consumidores com `.rogp-orca/` não
versionado): os hooks do Claude vão para `.claude/settings.local.json`, arquivo
rastreado nunca é alterado (vira aviso) e cada arquivo criado entra em
`.git/info/exclude`, deixando a árvore do projeto limpa.

Entradas do kit são reconhecidas pelo texto `rogp_context.py` no comando e
substituídas em cada execução; as demais ficam intactas.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from .paths import ROOT, data_dir, git, is_git, tools_rel

SERVER = "rogp-context"
MARK = "rogp_context.py"
BLOCK_START = "# >>> rogp-context (gerenciado pelo kit; edite fora deste bloco) >>>"
BLOCK_END = "# <<< rogp-context <<<"
TOP_START = "# >>> rogp-context:top >>>"
TOP_END = "# <<< rogp-context:top <<<"


SCOPES = ("project", "local")


def scope(value=None):
    """Escopo persistido por worktree; `setup --scope` grava, o autosetup reaproveita."""
    path = data_dir() / "client-scope"
    if value:
        if value not in SCOPES:
            raise ValueError(f"Escopo inválido: {value}")
        path.write_text(value + "\n", encoding="utf-8")
        return value
    stored = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    return stored if stored in SCOPES else "project"


def tracked(name):
    return is_git() and git("ls-files", "--error-unmatch", "--", name).returncode == 0


def _exclude_file():
    return Path(git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude").stdout.strip())


LOCAL_HEADER = "# rogp-context (escopo local)"


def unexclude(names):
    """Escopo project: tira de .git/info/exclude as entradas que o escopo local gravou.

    Um consumidor convertido de local para versionado não pode ter os arquivos dos clientes
    escondidos do `git add`. Só saem as linhas exatas `/<arquivo>` deste kit; o cabeçalho
    some quando o bloco fica vazio.
    """
    if not is_git() or not names:
        return []
    path = _exclude_file()
    if not path.is_file():
        return []
    drop = {f"/{n}" for n in names}
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if line.strip() not in drop]
    removed = [line.strip()[1:] for line in lines if line.strip() in drop]
    if not removed:
        return []
    cleaned = []
    for index, line in enumerate(kept):
        following = kept[index + 1] if index + 1 < len(kept) else ""
        if line == LOCAL_HEADER and (not following.strip() or following.startswith("#")):
            continue
        cleaned.append(line)
    path.write_text("\n".join(cleaned) + ("\n" if cleaned else ""), encoding="utf-8")
    return removed


def hidden(names):
    """Arquivos que .git/info/exclude esconde do `git add`: {caminho: padrão}."""
    if not is_git() or not names:
        return {}
    import subprocess
    result = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", "-v", "-z", "--stdin"],
                            input="".join(f"{name}\0" for name in names), capture_output=True, text=True)
    fields = result.stdout.split("\0")
    source = _exclude_file()
    found = {}
    for start in range(0, len(fields) - 3, 4):
        origin, _line, pattern, name = fields[start:start + 4]
        if origin and (ROOT / origin).resolve() == source.resolve():
            found[name] = pattern
    return found


def exclude_locally(names):
    """Acrescenta caminhos a .git/info/exclude (não versionado)."""
    if not is_git() or not names:
        return
    path = _exclude_file()
    current = path.read_text(encoding="utf-8") if path.is_file() else ""
    missing = [f"/{n}" for n in names if f"/{n}" not in current.splitlines()]
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(("" if current.endswith("\n") or not current else "\n")
                         + LOCAL_HEADER + "\n" + "\n".join(missing) + "\n")


def launcher(arguments: str) -> str:
    """Comando sh que acha o motor e o executa; sem motor, avisa em stderr e sai com 0.

    Ordem: a pasta do projeto informada pelo cliente (CLAUDE_PROJECT_DIR no Claude Code,
    GEMINI_PROJECT_DIR no Gemini CLI, PLUGIN_ROOT no Antigravity) e depois o diretório
    atual (Codex e servidores MCP), subindo diretórios até achar o motor. Não usa a raiz
    do Git: um repositório aninhado ou uma pasta sem Git apontariam para o lugar errado,
    e saída 2 vira erro bloqueante no Claude Code.
    """
    engine = f"{tools_rel()}/rogp_context.py"
    return (f'f="{engine}"; for d in "${{CLAUDE_PROJECT_DIR:-}}" "${{GEMINI_PROJECT_DIR:-}}" "${{PLUGIN_ROOT:-}}" "$PWD"; do '
            'case "$d" in ""|/*) ;; *) d="$PWD/$d";; esac; '
            'while [ -n "$d" ]; do [ -f "$d/$f" ] && exec python3 "$d/$f" ' + arguments + '; '
            '[ "$d" = / ] && break; d=$(dirname "$d"); done; done; '
            'echo "rogp-context: $f não encontrado a partir de $PWD; hook ignorado" >&2; exit 0')


def mcp_entry():
    return {"command": "sh", "args": ["-c", launcher("mcp")]}


CLAUDE_HOOKS = [
    ("SessionStart", None, 30), ("UserPromptSubmit", None, 20), ("PreCompact", None, 60),
    ("PostCompact", None, 10), ("Stop", None, 60), ("SubagentStop", None, 30),
    ("PostToolUse", "Bash", 20), ("PostToolUseFailure", "Bash", 20),
]
CODEX_HOOKS = [
    ("SessionStart", None, 30), ("UserPromptSubmit", None, 20), ("PreCompact", None, 60),
    ("PostCompact", None, 10), ("Stop", None, 60), ("SubagentStop", None, 30), ("PostToolUse", "^Bash$", 20),
]
GEMINI_HOOKS = [
    ("SessionStart", None, 30000), ("BeforeAgent", None, 20000), ("PreCompress", None, 60000),
    ("AfterAgent", None, 60000), ("SessionEnd", None, 10000), ("AfterTool", "run_shell_command", 20000),
]
ANTIGRAVITY_HOOKS = [
    ("SessionStart", None, 30), ("PreInvocation", None, 20), ("Stop", None, 60), ("PostToolUse", "run_command", 20),
]


def _group(client, event, matcher, timeout, name_key=False):
    handler = {"type": "command", "command": launcher(f"hook {client} {event}"), "timeout": timeout}
    if name_key:
        handler["name"] = f"rogp-context-{event}"
    group = {"hooks": [handler]}
    if matcher:
        group = {"matcher": matcher, **group}
    return group


def _ours(group):
    return MARK in json.dumps(group)


def merge_hooks(existing: dict, client, table, name_key=False):
    hooks = dict(existing or {})
    for event, matcher, timeout in table:
        groups = [g for g in hooks.get(event, []) if not _ours(g)]
        groups.append(_group(client, event, matcher, timeout, name_key))
        hooks[event] = groups
    return hooks


def _load_json(path: Path):
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if text.strip() else {}


def _dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def plan():
    """Conteúdo desejado de cada arquivo de cliente: {caminho: texto}."""
    files = {}
    mcp = _load_json(ROOT / ".mcp.json")
    mcp.setdefault("mcpServers", {})[SERVER] = mcp_entry()
    files[".mcp.json"] = _dump(mcp)

    claude_file = ".claude/settings.local.json" if scope() == "local" else ".claude/settings.json"
    claude = _load_json(ROOT / claude_file)
    claude["hooks"] = merge_hooks(claude.get("hooks"), "claude", CLAUDE_HOOKS)
    enabled = claude.get("enabledMcpjsonServers", [])
    if SERVER not in enabled:
        claude["enabledMcpjsonServers"] = [*enabled, SERVER]
    files[claude_file] = _dump(claude)

    codex_hooks = _load_json(ROOT / ".codex/hooks.json")
    codex_hooks["hooks"] = merge_hooks(codex_hooks.get("hooks"), "codex", CODEX_HOOKS)
    files[".codex/hooks.json"] = _dump(codex_hooks)
    files[".codex/config.toml"] = codex_toml((ROOT / ".codex/config.toml").read_text(encoding="utf-8")
                                             if (ROOT / ".codex/config.toml").is_file() else "")

    gemini = _load_json(ROOT / ".gemini/settings.json")
    gemini.setdefault("mcpServers", {})[SERVER] = mcp_entry()
    gemini["hooks"] = merge_hooks(gemini.get("hooks"), "gemini", GEMINI_HOOKS, name_key=True)
    files[".gemini/settings.json"] = _dump(gemini)

    plugin = ".agents/plugins/rogp-context"
    files[f"{plugin}/plugin.json"] = _dump({"name": SERVER, "description":
                                            "Contexto dinâmico, checkpoint com evidência e memória do kit ROGP"})
    files[f"{plugin}/mcp_config.json"] = _dump({"mcpServers": {SERVER: mcp_entry()}})
    antigravity = {}
    for event, matcher, timeout in ANTIGRAVITY_HOOKS:
        handler = {"type": "command", "command": launcher(f"hook antigravity {event}"), "timeout": timeout}
        antigravity[event] = [{"matcher": matcher, "hooks": [handler]}] if matcher else [handler]
    files[f"{plugin}/hooks.json"] = _dump({SERVER: antigravity})
    return files


def _toml_string(value):
    return json.dumps(value, ensure_ascii=False)


def _top_level_key(text: str, key: str) -> bool:
    """A chave existe no nível raiz do TOML? tomllib quando há (3.11+); senão, linhas antes da 1ª tabela."""
    try:
        import tomllib
    except ImportError:
        for line in text.splitlines():
            if re.match(r"\s*\[", line):
                return False
            if re.match(rf"\s*{re.escape(key)}\s*=", line):
                return True
        return False
    try:
        return key in (tomllib.loads(text) if text.strip() else {})
    except ValueError:
        return bool(re.search(rf"(?m)^\s*{re.escape(key)}\s*=", text))


def codex_toml(current: str) -> str:
    text = re.sub(rf"\n?{re.escape(BLOCK_START)}.*?{re.escape(BLOCK_END)}\n?", "\n", current, flags=re.S)
    text = re.sub(rf"{re.escape(TOP_START)}.*?{re.escape(TOP_END)}\n?", "", text, flags=re.S)
    entry = mcp_entry()
    block = "\n".join([
        BLOCK_START,
        f"[mcp_servers.{SERVER}]",
        f"command = {_toml_string(entry['command'])}",
        "args = [" + ", ".join(_toml_string(a) for a in entry["args"]) + "]",
        "startup_timeout_sec = 30",
        "tool_timeout_sec = 1800",  # run_verification roda a suíte inteira do projeto
        BLOCK_END,
    ])
    top = ""
    if not _top_level_key(text, "tool_output_token_limit"):
        # Poda na origem: limita quanto da saída de cada ferramenta entra no histórico do Codex.
        top = f"{TOP_START}\ntool_output_token_limit = 12000\n{TOP_END}\n"
    body = text.strip("\n")
    return top + (body + "\n\n" if body else "") + block + "\n"


def check():
    pending = []
    local = scope() == "local"
    for name, wanted in plan().items():
        path = ROOT / name
        if not path.is_file():
            pending.append(f"Ausente: {name}")
        elif path.read_text(encoding="utf-8") != wanted and not (local and tracked(name)):
            pending.append(f"Desatualizado: {name}")
    if not local:
        for name, pattern in sorted(hidden(list(plan())).items()):
            pending.append(f"Oculto do git add por .git/info/exclude ({pattern}): {name}")
    return pending


def skipped():
    """No escopo local, arquivos rastreados que precisariam mudar (registro por PR)."""
    if scope() != "local":
        return []
    return [name for name, wanted in plan().items() if tracked(name) and
            (ROOT / name).is_file() and (ROOT / name).read_text(encoding="utf-8") != wanted]


def write():
    changed, created = [], []
    local = scope() == "local"
    for name, wanted in plan().items():
        path = ROOT / name
        if path.is_symlink():
            raise OSError(f"Recusado: {name} é link simbólico")
        if path.is_file() and path.read_text(encoding="utf-8") == wanted:
            continue
        if local and tracked(name):
            continue
        if local and not path.exists():
            created.append(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".rogp-tmp")
        temp.write_text(wanted, encoding="utf-8")
        temp.replace(path)
        changed.append(name)
    if local:
        exclude_locally([n for n in plan() if not tracked(n)])
    else:
        unexclude(list(plan()))
    if (ROOT / ".codex/config.toml").is_file():
        try:
            import tomllib
        except ImportError:
            tomllib = None
        if tomllib:
            # Falha alto se o TOML resultante não for válido (o Codex recusaria o arquivo inteiro).
            tomllib.loads((ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
    return changed
