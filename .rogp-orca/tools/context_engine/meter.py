"""Medidor de contexto lido da telemetria real de cada cliente.

| Cliente | Fonte | Medida |
| Claude Code | transcript JSONL (`~/.claude/projects/<cwd>/<sessão>.jsonl`, ou `transcript_path` do hook) | `usage` da última resposta principal: input + cache_creation + cache_read + output |
| Codex | rollout JSONL (`~/.codex/sessions/AAAA/MM/DD/rollout-*.jsonl`) | último `token_count.info.last_token_usage.total_tokens` e `model_context_window` |
| Gemini CLI | `~/.gemini/tmp/<projeto>/chats/session-*.json[l]` | `tokens.input + tokens.output` da última mensagem `gemini` |
| Antigravity | `transcriptPath` do hook ou `brain/<conversa>/.system_generated/logs/transcript.jsonl` | `input_tokens + output_tokens` do último `PLANNER_RESPONSE` |

A política de orçamento é a mesma do `session.py budget`: registrar checkpoint
em min(150k, 75% da janela) e rotacionar até min(200k, janela).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3

from .paths import ROOT, config, data_dir

GEMINI_WINDOW = 1_048_576


def budget(tokens, window):
    cfg = config()
    limit = min(int(cfg["session_limit_tokens"]), window) if window else int(cfg["session_limit_tokens"])
    target = min(int(cfg["session_target_tokens"]), limit * 3 // 4)
    if tokens is None:
        action = "sem_medicao"
    elif tokens >= limit:
        action = "rotacao_necessaria"
    elif tokens >= target:
        action = "registrar_e_rotacionar"
    else:
        action = "continuar"
    return {"tokens": tokens, "window": window, "target": target, "limit": limit, "action": action,
            "percent_of_limit": round(100 * tokens / limit, 1) if tokens is not None and limit else None}


def _tail_lines(path: Path, max_bytes=8_000_000):
    """Lê o fim do arquivo: sessões longas podem ter centenas de MB."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        if size > max_bytes:
            stream.seek(size - max_bytes)
            stream.readline()
        data = stream.read()
    return data.decode("utf-8", errors="replace").splitlines()


def _window_override(client, model):
    windows = config().get("windows", {})
    env = os.environ.get("ROGP_CONTEXT_WINDOW")
    if env and env.isdigit():
        return int(env)
    for key in (model or "", client):
        if key and key in windows:
            return int(windows[key])
    return None


def resolve_window(client, model, observed, session_key=None):
    """Fonte única da janela de contexto, usada pelo meter da CLI, pelos hooks e pelo checkpoint.

    Ordem: ROGP_CONTEXT_WINDOW; `windows` do context.json por modelo ou cliente; a maior
    janela já vista nesta sessão (registrada por worktree) ou a observada agora. Assim a
    janela de uma sessão não volta de 1 milhão para 200 mil entre uma medição e outra.
    """
    override = _window_override(client, model)
    if override:
        return override
    if not session_key:
        return observed
    memo_path = data_dir() / "windows.json"
    try:
        memo = json.loads(memo_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        memo = {}
    key = f"{client}:{session_key}"
    best = max([w for w in (observed, memo.get(key)) if isinstance(w, int)], default=None)
    if best and memo.get(key) != best:
        memo[key] = best
        memo = dict(list(memo.items())[-200:])
        memo_path.write_text(json.dumps(memo, indent=1) + "\n", encoding="utf-8")
    return best


# ------------------------------------------------------------------ Claude Code
def claude_home():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def claude_project_dir(cwd: Path):
    return claude_home() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


def claude_usage(path: Path):
    last, model, compacted = None, None, False
    for line in _tail_lines(path):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "compact_boundary":
            meta = event.get("compactMetadata") or {}
            last = {"input_tokens": meta.get("postTokens") or 0} if meta.get("postTokens") else None
            compacted = True
            continue
        message = event.get("message")
        if event.get("type") != "assistant" or event.get("isSidechain") or not isinstance(message, dict):
            continue
        usage = message.get("usage")
        if isinstance(usage, dict) and usage.get("input_tokens") is not None:
            last = usage
            model = message.get("model") or model
    if last is None:
        return {"tokens": None, "window": resolve_window("claude", model, None, path.stem), "model": model,
                "compacted": compacted}
    tokens = sum(int(last.get(k) or 0) for k in (
        "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    observed = 1_000_000 if (model and "[1m]" in model) or tokens > 200_000 else 200_000
    window = resolve_window("claude", model, observed, path.stem)
    return {"tokens": tokens, "window": window, "model": model, "compacted": compacted}


def claude_find(cwd: Path, session=None):
    folder = claude_project_dir(cwd)
    if session and (folder / f"{session}.jsonl").is_file():
        return folder / f"{session}.jsonl"
    files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    return files[-1] if files else None


# ------------------------------------------------------------------ Codex
def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def codex_usage(path: Path):
    usage, window, model = None, None, None
    for line in _tail_lines(path):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if event.get("type") == "compacted":
            usage = None
        elif event.get("type") == "turn_context":
            model = payload.get("model") or model
        elif event.get("type") == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info") or {}
            last = info.get("last_token_usage") or {}
            if isinstance(last.get("total_tokens"), int):
                usage = last["total_tokens"]
            if isinstance(info.get("model_context_window"), int):
                window = info["model_context_window"]
    return {"tokens": usage, "window": resolve_window("codex", model, window, path.stem), "model": model}


def codex_find(cwd: Path, session=None):
    root = codex_home() / "sessions"
    if not root.is_dir():
        return None
    candidates = sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates[:200]:
        if session and session not in path.name:
            continue
        try:
            with path.open("rb") as stream:
                meta = json.loads(stream.readline()).get("payload", {})
        except (OSError, json.JSONDecodeError):
            continue
        if Path(meta.get("cwd", "/nonexistent")).resolve() == cwd or session:
            return path
    return None


# ------------------------------------------------------------------ Gemini CLI
def gemini_home():
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini"


def gemini_usage(path: Path):
    messages = []
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".jsonl":
        for line in text.splitlines():
            try:
                messages.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    else:
        try:
            messages = json.loads(text).get("messages", [])
        except json.JSONDecodeError:
            messages = []
    last, model = None, None
    for message in messages:
        if isinstance(message, dict) and message.get("type") == "gemini" and isinstance(message.get("tokens"), dict):
            last = message["tokens"]
            model = message.get("model") or model
    if not last:
        return {"tokens": None, "window": resolve_window("gemini", model, GEMINI_WINDOW, path.stem), "model": model}
    tokens = int(last.get("input") or 0) + int(last.get("output") or 0)
    return {"tokens": tokens, "window": resolve_window("gemini", model, GEMINI_WINDOW, path.stem), "model": model}


def gemini_find(cwd: Path, session=None):
    tmp = gemini_home() / "tmp"
    if not tmp.is_dir():
        return None
    folders = []
    for marker in tmp.glob("*/.project_root"):
        try:
            if Path(marker.read_text().strip()).resolve() == cwd:
                folders.append(marker.parent)
        except OSError:
            continue
    files = []
    for folder in folders:
        files += [p for p in (folder / "chats").glob("session-*.json*") if not session or session in p.name]
    files.sort(key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


# ------------------------------------------------------------------ Antigravity
def antigravity_usage(path: Path):
    last, model = None, None
    for line in _tail_lines(path):
        try:
            step = json.loads(line)
        except json.JSONDecodeError:
            continue
        if step.get("type") == "PLANNER_RESPONSE" and step.get("input_tokens") is not None:
            last = step
            model = step.get("model") or model
    if not last:
        return {"tokens": None, "window": resolve_window("antigravity", model, GEMINI_WINDOW, path.stem), "model": model}
    tokens = int(last.get("input_tokens") or 0) + int(last.get("output_tokens") or 0)
    return {"tokens": tokens, "window": resolve_window("antigravity", model, GEMINI_WINDOW, path.stem), "model": model}


def antigravity_find(cwd: Path, session=None):
    uri = cwd.as_uri()
    for product in ("antigravity-cli", "antigravity", "antigravity-ide"):
        base = gemini_home() / product
        conversation = session
        database = base / "conversation_summaries.db"
        if not conversation and database.is_file():
            try:
                db = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=2)
                row = db.execute("SELECT conversation_id FROM conversation_summaries WHERE workspace_uris LIKE ?"
                                 " ORDER BY last_modified_time DESC LIMIT 1", (f"%{uri}%",)).fetchone()
                db.close()
                conversation = row[0] if row else None
            except sqlite3.Error:
                conversation = None
        if conversation:
            path = base / "brain" / conversation / ".system_generated/logs/transcript.jsonl"
            if path.is_file():
                return path
    return None


ADAPTERS = {
    "claude": (claude_find, claude_usage),
    "codex": (codex_find, codex_usage),
    "gemini": (gemini_find, gemini_usage),
    "antigravity": (antigravity_find, antigravity_usage),
}


def detect_client():
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_MANAGED_BY_NPM"):
        return "codex"
    if os.environ.get("GEMINI_CLI") or os.environ.get("GEMINI_PROJECT_DIR"):
        return "gemini"
    if os.environ.get("ANTIGRAVITY_AGENT") or os.environ.get("ANTIGRAVITY_CLI"):
        return "antigravity"
    return None


def measure(client=None, transcript=None, session=None, cwd: Path = ROOT):
    """Mede o contexto da sessão. Sem cliente explícito, usa o ambiente ou a sessão mais recente."""
    cwd = Path(cwd).resolve()
    if client is None and session is None and transcript is None:
        session = os.environ.get("CLAUDE_CODE_SESSION_ID") if detect_client() == "claude" else None
    client = client or detect_client()
    candidates = [client] if client else list(ADAPTERS)
    found = []
    for name in candidates:
        finder, reader = ADAPTERS[name]
        path = Path(transcript) if transcript else finder(cwd, session)
        if path and path.is_file():
            found.append((path.stat().st_mtime, name, path, reader))
    if not found:
        return {"client": client, "source": None, **budget(None, None),
                "reason": "nenhuma telemetria encontrada para este diretório; informe --client e --transcript"}
    _, name, path, reader = max(found)
    try:
        usage = reader(path)
    except (OSError, ValueError) as error:
        return {"client": name, "source": str(path), **budget(None, None), "reason": str(error)}
    return {"client": name, "source": str(path), "model": usage.get("model"),
            **budget(usage.get("tokens"), usage.get("window"))}
