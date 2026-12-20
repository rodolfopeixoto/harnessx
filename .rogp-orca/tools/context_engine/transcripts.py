"""Mensagens do usuário nas sessões recentes de cada cliente para este projeto.

Usado pela consolidação (`dream`) para achar correções, preferências e termos
recorrentes. Só lê arquivos locais que os próprios clientes já gravam.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from . import meter
from .paths import ROOT

NOISE = ("<", "# AGENTS.md", "Caveat:", "[Request interrupted", "This session is being continued")


def _ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _keep(text):
    text = (text or "").strip()
    return bool(text) and not text.startswith(NOISE) and len(text) < 20000


def claude(since):
    folder = meter.claude_project_dir(ROOT)
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        if path.stat().st_mtime < since:
            continue
        for line in path.open(encoding="utf-8", errors="replace"):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") != "user" or event.get("isSidechain") or event.get("isMeta"):
                continue
            content = (event.get("message") or {}).get("content")
            if isinstance(content, list):
                content = " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
            when = _ts(event.get("timestamp"))
            if when >= since and _keep(content):
                yield {"client": "claude", "session": path.stem, "ts": event.get("timestamp"), "text": content.strip()}


def codex(since):
    root = meter.codex_home() / "sessions"
    for path in sorted(root.glob("*/*/*/rollout-*.jsonl")) if root.is_dir() else []:
        if path.stat().st_mtime < since:
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            try:
                meta = json.loads(stream.readline()).get("payload", {})
            except json.JSONDecodeError:
                continue
            if Path(meta.get("cwd", "/nonexistent")).resolve() != ROOT:
                continue
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload") or {}
                if event.get("type") != "response_item" or payload.get("type") != "message" or payload.get("role") != "user":
                    continue
                text = " ".join(p.get("text", "") for p in payload.get("content", []) if isinstance(p, dict))
                if _ts(event.get("timestamp")) >= since and _keep(text):
                    yield {"client": "codex", "session": meta.get("id"), "ts": event.get("timestamp"), "text": text.strip()}


def gemini(since):
    tmp = meter.gemini_home() / "tmp"
    for marker in tmp.glob("*/.project_root") if tmp.is_dir() else []:
        try:
            if Path(marker.read_text().strip()).resolve() != ROOT:
                continue
        except OSError:
            continue
        for path in sorted((marker.parent / "chats").glob("session-*.json*")):
            if path.stat().st_mtime < since:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".jsonl":
                messages = [json.loads(l) for l in raw.splitlines() if l.strip().startswith("{")]
            else:
                messages = json.loads(raw).get("messages", [])
            for message in messages:
                if message.get("type") != "user":
                    continue
                content = message.get("content")
                if isinstance(content, list):
                    content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
                if _ts(message.get("timestamp")) >= since and _keep(content):
                    yield {"client": "gemini", "session": path.stem, "ts": message.get("timestamp"), "text": content.strip()}


def antigravity(since):
    uri = ROOT.as_uri()
    for product in ("antigravity-cli", "antigravity", "antigravity-ide"):
        base = meter.gemini_home() / product
        database = base / "conversation_summaries.db"
        if not database.is_file():
            continue
        try:
            db = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=2)
            rows = db.execute("SELECT conversation_id FROM conversation_summaries WHERE workspace_uris LIKE ?",
                              (f"%{uri}%",)).fetchall()
            db.close()
        except sqlite3.Error:
            continue
        for (conversation,) in rows:
            path = base / "brain" / conversation / ".system_generated/logs/transcript.jsonl"
            if not path.is_file() or path.stat().st_mtime < since:
                continue
            for line in path.open(encoding="utf-8", errors="replace"):
                try:
                    step = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if step.get("source") == "USER" and _ts(step.get("created_at")) >= since and _keep(step.get("content")):
                    yield {"client": "antigravity", "session": conversation, "ts": step.get("created_at"),
                           "text": step["content"].strip()}


def user_messages(since: float, limit=2000):
    out = []
    for reader in (claude, codex, gemini, antigravity):
        try:
            for item in reader(since):
                out.append(item)
                if len(out) >= limit:
                    return out
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return out
