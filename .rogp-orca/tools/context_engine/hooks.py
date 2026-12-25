"""Hooks dos clientes: mesma lógica, formatos de entrada e saída de cada um.

| Evento lógico | Claude Code | Codex | Gemini CLI | Antigravity |
| início de sessão | SessionStart | SessionStart | SessionStart | SessionStart |
| antes do prompt | UserPromptSubmit | UserPromptSubmit | BeforeAgent | PreInvocation (invocationNum 0) |
| antes da compactação | PreCompact | PreCompact | PreCompress | (não existe: limiar no PreInvocation) |
| depois da compactação | SessionStart compact / PostCompact | PostCompact | (próximo BeforeAgent) | — |
| fim do turno | Stop | Stop | AfterAgent | Stop |
| (fim do turno: portão local) | Stop block | Stop block | AfterAgent deny | Stop continue |
| fim de subagente | SubagentStop | SubagentStop | — | — |
| depois de comando | PostToolUse/PostToolUseFailure (Bash) | PostToolUse | AfterTool (run_shell_command) | PostToolUse (run_command) |

Os hooks nunca bloqueiam o cliente por erro interno: falhas vão para
`<git-path>/rogp-context/hooks.log` e a saída é neutra. O fim do turno pede ao
agente para registrar o checkpoint quando o limiar de contexto foi atingido (uma
vez por faixa e por sessão) e, havendo alterações que o portão local ainda não
aprovou, para rodar `verify.py` antes de declarar o trabalho pronto (uma vez por
estado da árvore e por sessão; nunca quando o cliente já continua por um hook).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

from . import evidence, meter
from .paths import config, data_dir, tools_rel

CLI = None


def cli():
    return f"python3 {tools_rel()}/rogp_context.py"


def _state_path():
    return data_dir() / "hooks-state.json"


def load_state():
    try:
        return json.loads(_state_path().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state):
    # Mantém só as 50 sessões mais recentes.
    items = sorted(state.items(), key=lambda kv: kv[1].get("updated", 0))[-50:]
    _state_path().write_text(json.dumps(dict(items), ensure_ascii=False) + "\n")


def session_state(state, session):
    entry = state.setdefault(session or "default", {})
    entry["updated"] = time.time()
    return entry


# ------------------------------------------------------------------ blocos de texto
def orientation(measure=None, checkpoint=True):
    lines = [f"[rogp-context] Antes de abrir arquivos ao acaso, busque no índice do projeto e do hub: "
             f"`{cli()} search \"<pergunta>\"` (ou a ferramenta MCP `search_context`). "
             f"Pacote de uma tarefa do catálogo: `{cli()} pack <tarefa> --goal \"...\"`; lista: `{cli()} tasks`. "
             f"Ao concluir uma etapa verificada: `{cli()} checkpoint --id <id> --step ... --verification ... --next ...`."]
    if checkpoint:
        try:
            path = evidence.resolve()
            report = evidence.freshness(path)
            fields = evidence.parse_checkpoint(path)["fields"]
            lines.append(f"Checkpoint ativo: {report['checkpoint']} (frescor {report['status']}"
                         + (f": {report['detail']}" if report.get("detail") else "") + ").")
            if fields.get("Próxima ação"):
                lines.append(f"Próxima ação registrada: {fields['Próxima ação']}")
            if report["status"] not in ("fresco", "sem_git"):
                lines.append(f"Confirme o estado com `{cli()} handoff check` antes de seguir a próxima ação.")
        except ValueError:
            lines.append("Nenhum checkpoint registrado ainda neste projeto.")
    gate = _gate("orientation")
    if gate:
        lines.append(gate)
    if measure and measure.get("tokens") is not None:
        lines.append(f"Contexto: {measure['tokens']} tokens ({measure['action']}; alvo {measure['target']}, teto {measure['limit']}).")
    return "\n".join(lines)


def threshold_notice(entry, measure):
    action = measure.get("action")
    if action not in ("registrar_e_rotacionar", "rotacao_necessaria"):
        return None
    if entry.get("warned") == action:
        return None
    entry["warned"] = action
    entry["warned_at"] = time.time()
    return (f"[rogp-context] Contexto em {measure['tokens']} tokens ({measure['percent_of_limit']}% do teto de "
            f"{measure['limit']}). Termine a etapa atual, registre o checkpoint com evidência "
            f"(`{cli()} checkpoint --id <nova-revisão> --step \"resultado\" --verification \"prova\" --next \"próxima ação\"`) "
            + ("e continue numa sessão nova a partir dele." if action == "rotacao_necessaria" else "antes de iniciar outra etapa."))


def pointers(prompt, limit=None):
    """Indicadores just-in-time: no máximo N trechos, só arquivo:linha e título (BM25, rápido)."""
    from .store import Index, keywords
    if len(keywords(prompt or "")) < 3:
        return None
    limit = limit or int(config()["hook_pointer_count"])
    index = Index()
    found = index.search(prompt[:600], k=limit * 3, mode="bm25")
    background_vectors(index)
    hits = [r for r in found["results"] if r["coverage"] >= 0.5 and r["layer"] != "code"][:limit]
    if not hits:
        return None
    lines = ["[rogp-context] Trechos do projeto que parecem relevantes (abra só se a tarefa pedir):"]
    for hit in hits:
        lines.append(f"- {hit['ref']} · {hit['heading']}")
    return "\n".join(lines)


def shell_script(command):
    """Comando em lista (Codex): ["bash", "-lc", "<script>"] é o script; outra lista vira texto citado."""
    if not isinstance(command, list):
        return command
    parts = [str(part) for part in command]
    if (len(parts) >= 3 and Path(parts[0]).name in ("sh", "bash", "zsh", "dash")
            and re.fullmatch(r"-[a-z]*c[a-z]*", parts[1])):
        return parts[2]
    import shlex
    return shlex.join(parts)


def background_vectors(index):
    """O hook indexa só com BM25 para ser rápido; os vetores dos trechos novos saem em segundo plano.

    Sem isso, `setup --check` acusaria índice sem vetores a cada arquivo novo até o próximo
    `index` manual. Um trava por worktree evita duas indexações ao mesmo tempo.
    """
    from . import embed
    if not embed.status()["available"]:
        return False
    stats = index.stats()
    if not stats["chunks"] or stats["vectors"] >= stats["chunks"]:
        return False
    lock = data_dir() / "index-background.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < 600:
        return False
    lock.write_text(str(os.getpid()), encoding="utf-8")
    engine = Path(__file__).resolve().parents[1] / "rogp_context.py"
    subprocess.Popen(["sh", "-c", '"$0" "$1" index >/dev/null 2>&1; rm -f "$2"', sys.executable, str(engine), str(lock)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def compaction_block():
    return "[rogp-context] A conversa foi compactada. Estado a preservar:\n" + evidence.survival_summary()


# ------------------------------------------------------------------ eventos lógicos
def on_session_start(payload, client, session, transcript, entry):
    measure = meter.measure(client, transcript, session) if transcript else None
    text = orientation(measure)
    source = payload.get("source") or payload.get("trigger")
    if source == "compact" or entry.pop("compaction_pending", False):
        text += "\n\n" + compaction_block()
    return text


def on_prompt(payload, client, session, transcript, entry, prompt):
    parts = []
    if entry.pop("compaction_pending", False):
        parts.append(compaction_block())
    measure = meter.measure(client, transcript, session) if transcript or client else None
    if measure:
        notice = threshold_notice(entry, measure)
        if notice:
            evidence.write_auto("limiar", client=client, session=session, transcript=transcript, min_interval=300)
            parts.append(notice)
    hint = pointers(prompt)
    if hint:
        parts.append(hint)
    return "\n\n".join(parts) or None


def on_precompact(client, session, transcript, entry, trigger=None):
    evidence.write_auto("precompact", client=client, session=session, transcript=transcript)
    entry["compaction_pending"] = True
    entry["compactions"] = entry.get("compactions", 0) + 1
    entry["warned"] = None
    return evidence.survival_summary()


def on_stop(client, session, transcript, entry, already_continuing):
    measure = meter.measure(client, transcript, session) if transcript or client else {"action": "sem_medicao"}
    action = measure.get("action")
    if action in ("registrar_e_rotacionar", "rotacao_necessaria") and not already_continuing:
        requested = entry.get("checkpoint_requested")
        published = _latest_published()
        if requested != action and not (published and published > entry.get("warned_at", 0)):
            entry["checkpoint_requested"] = action
            evidence.write_auto("stop-limiar", client=client, session=session, transcript=transcript)
            return (f"Contexto em {measure['tokens']} tokens ({action}). Antes de encerrar, registre o checkpoint "
                    f"publicado com evidência: `{cli()} checkpoint --id <nova-revisão> --step \"...\" "
                    f"--verification \"...\" --next \"...\"`. Depois disso pode parar.")
    evidence.write_auto("stop", client=client, session=session, transcript=transcript, min_interval=600)
    return None if already_continuing else _gate("request", entry)


def _gate(action, entry=None):
    """Portão local (motor da máquina, agent.py): orientação no início e pedido de verificação no fim do turno."""
    verify = Path(__file__).resolve().parents[1] / "verify.py"
    if os.environ.get("ROGP_GATE", "").lower() in ("off", "0", "false") or not verify.is_file():
        return None
    seen = (entry or {}).get("gate_requested")
    command = [sys.executable, "-B", str(verify), "agent", action, *(["--seen", seen] if seen else [])]
    try:
        # Um hook do agente não baixa nem instala o motor: isso é do setup e dos hooks do Git.
        done = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
                              env={**os.environ, "ROGP_GATE_NO_INSTALL": "1"})
        answer = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError):
        return None
    except ValueError:
        return ("[rogp-gate] O portão local não executa nesta máquina: "
                + (done.stderr.strip().splitlines() or ["motor não instalado"])[0]) if action == "orientation" else None
    if entry is not None and answer["seen"]:
        entry["gate_requested"] = answer["seen"]
    return answer["text"]


def _latest_published():
    folder = evidence.state_dir()
    times = [p.stat().st_mtime for p in folder.glob("*.md")] if folder.is_dir() else []
    return max(times) if times else None


EXIT = re.compile(r"(?:exit[ _]?code|exited with code|return code|Exit Code)[^\d-]{0,4}(-?\d+)", re.I)


def exit_code(*texts):
    for text in texts:
        if not text:
            continue
        match = EXIT.search(text if isinstance(text, str) else json.dumps(text))
        if match:
            return int(match.group(1))
    return None


def offload(output: str):
    """Guarda a saída completa fora do contexto e devolve início, fim e o caminho."""
    limit = int(config()["offload_tool_output_chars"])
    if not output or len(output) <= limit:
        return None
    folder = data_dir() / "tool-output"
    folder.mkdir(exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%dT%H%M%S')}-{abs(hash(output)) % 10**8}.log"
    path.write_text(output, encoding="utf-8")
    for old in sorted(folder.glob("*.log"))[:-40]:
        old.unlink(missing_ok=True)
    keep = min(limit, int(config()["offload_keep_chars"])) // 2
    return (output[:keep] + f"\n\n[rogp-context] Saída de {len(output)} caracteres reduzida para preservar o contexto. "
            f"Íntegra em {path} (use grep/sed nesse arquivo).\n\n" + output[-keep:])


# ------------------------------------------------------------------ adaptadores
def handle(client, event, payload):
    state = load_state()
    if client == "antigravity":
        session = payload.get("conversationId")
        transcript = payload.get("transcriptPath")
    else:
        session = payload.get("session_id")
        transcript = payload.get("transcript_path")
    entry = session_state(state, session)
    try:
        return ADAPTERS[client](event, payload, session, transcript, entry)
    finally:
        save_state(state)


def claude(event, payload, session, transcript, entry):
    if event == "SessionStart":
        return _json({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": on_session_start(payload, "claude", session, transcript, entry)}})
    if event == "UserPromptSubmit":
        text = on_prompt(payload, "claude", session, transcript, entry, payload.get("prompt", ""))
        return _json({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}) if text else ""
    if event == "PreCompact":
        # O Claude Code usa o stdout do PreCompact como instruções do resumo da compactação.
        return on_precompact("claude", session, transcript, entry, payload.get("trigger"))
    if event == "PostCompact":
        entry["compaction_pending"] = True
        return ""
    if event in ("Stop", "SubagentStop"):
        if event == "SubagentStop":
            evidence.write_auto("subagent", client="claude", session=session, min_interval=300)
            return ""
        reason = on_stop("claude", session, transcript, entry, payload.get("stop_hook_active"))
        return _json({"decision": "block", "reason": reason}) if reason else ""
    if event in ("PostToolUse", "PostToolUseFailure"):
        command = (payload.get("tool_input") or {}).get("command") or ""
        response = payload.get("tool_response")
        if event == "PostToolUseFailure":
            code = exit_code(payload.get("error")) or 1
        else:
            code = exit_code(response if isinstance(response, str) else None) or 0
        stdout = response.get("stdout") if isinstance(response, dict) else None
        tail = (stdout or "") if isinstance(stdout, str) else payload.get("error")
        evidence.record_command(command, code, "claude", tail, session)
        if event == "PostToolUse" and isinstance(response, dict) and isinstance(stdout, str):
            reduced = offload(stdout)
            if reduced:
                return _json({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "updatedToolOutput": {**response, "stdout": reduced}}})
        return ""
    return ""


def codex(event, payload, session, transcript, entry):
    if event in ("SessionStart", "UserPromptSubmit"):
        if event == "SessionStart":
            text = on_session_start(payload, "codex", session, transcript, entry)
        else:
            text = on_prompt(payload, "codex", session, transcript, entry, payload.get("prompt", ""))
        return _json({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}) if text else ""
    if event == "PreCompact":
        on_precompact("codex", session, transcript, entry, payload.get("trigger"))
        return _json({})
    if event == "PostCompact":
        entry["compaction_pending"] = True
        return _json({})
    if event == "Stop":
        reason = on_stop("codex", session, transcript, entry, payload.get("stop_hook_active"))
        return _json({"decision": "block", "reason": reason} if reason else {})
    if event == "SubagentStop":
        evidence.write_auto("subagent", client="codex", session=session, min_interval=300)
        return _json({})
    if event == "PostToolUse":
        tool_input = payload.get("tool_input") or {}
        command = tool_input.get("command") or tool_input.get("cmd") or ""
        command = shell_script(command)
        response = payload.get("tool_response")
        code = exit_code(response if isinstance(response, str) else json.dumps(response, ensure_ascii=False))
        evidence.record_command(command, 0 if code is None else code, "codex",
                                str(response) if response else None, session)
        return ""
    return ""


def gemini(event, payload, session, transcript, entry):
    if event == "SessionStart":
        return _json({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": on_session_start(payload, "gemini", session, transcript, entry)}})
    if event == "BeforeAgent":
        text = on_prompt(payload, "gemini", session, transcript, entry, payload.get("prompt", ""))
        return _json({"hookSpecificOutput": {"hookEventName": "BeforeAgent", "additionalContext": text}} if text else {})
    if event == "PreCompress":
        on_precompact("gemini", session, transcript, entry, payload.get("trigger"))
        return _json({})
    if event in ("AfterAgent", "SessionEnd"):
        evidence.write_auto("stop" if event == "AfterAgent" else "session-end", client="gemini",
                            session=session, transcript=transcript, min_interval=600 if event == "AfterAgent" else 0)
        if event == "AfterAgent" and not payload.get("stop_hook_active"):
            # "deny" rejeita a resposta e devolve o motivo ao agente como novo pedido.
            reason = _gate("request", entry)
            if reason:
                return _json({"decision": "deny", "reason": reason})
        return _json({})
    if event == "AfterTool":
        command = (payload.get("tool_input") or {}).get("command") or ""
        response = payload.get("tool_response") or {}
        failed = bool(response.get("error")) if isinstance(response, dict) else False
        code = exit_code(response.get("llmContent") if isinstance(response, dict) else response)
        evidence.record_command(command, code if code is not None else (1 if failed else 0), "gemini",
                                str(response.get("llmContent", "")) if isinstance(response, dict) else None, session)
        return _json({})
    return _json({})


def antigravity(event, payload, session, transcript, entry):
    def inject(text):
        return _json({"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {})

    if event == "SessionStart":
        return inject(on_session_start(payload, "antigravity", session, transcript, entry))
    if event == "PreInvocation":
        if payload.get("invocationNum", 0) != 0:
            # Checagem barata de limiar durante o turno: o Antigravity não tem PreCompact.
            measure = meter.measure("antigravity", transcript) if transcript else None
            if measure and measure.get("action") == "rotacao_necessaria" and entry.get("warned") != "rotacao_necessaria":
                evidence.write_auto("limiar", client="antigravity", session=session, transcript=transcript, min_interval=300)
                return inject(threshold_notice(entry, measure))
            return _json({})
        return inject(on_prompt(payload, "antigravity", session, transcript, entry, payload.get("lastUserInput", "")))
    if event == "Stop":
        if payload.get("terminationReason") not in (None, "", "NO_TOOL_CALL"):
            evidence.write_auto("stop", client="antigravity", session=session, transcript=transcript, min_interval=600)
            return _json({"decision": ""})
        reason = on_stop("antigravity", session, transcript, entry, payload.get("continuationActive"))
        return _json({"decision": "continue", "reason": reason} if reason else {"decision": ""})
    if event == "PostToolUse":
        call = payload.get("toolCall") or {}
        command = (call.get("args") or {}).get("CommandLine") or ""
        evidence.record_command(command, exit_code(payload.get("error")) or (1 if payload.get("error") else 0),
                                "antigravity", payload.get("error"), session)
        return _json({})
    return _json({})


ADAPTERS = {"claude": claude, "codex": codex, "gemini": gemini, "antigravity": antigravity}
NEUTRAL = {"claude": "", "codex": "{}", "gemini": "{}", "antigravity": "{}"}


def _json(data):
    return json.dumps(data, ensure_ascii=False)


def main(client, event):
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        payload = json.loads(raw) if raw.strip() else {}
        output = handle(client, event, payload)
    except Exception:  # noqa: BLE001 — hook nunca derruba o cliente
        try:
            with (data_dir() / "hooks.log").open("a", encoding="utf-8") as log:
                log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {client} {event}\n{traceback.format_exc()}\n")
        except OSError:
            pass
        output = NEUTRAL.get(client, "")
        if client == "antigravity" and event == "Stop":
            output = _json({"decision": ""})
    if output:
        sys.stdout.write(output + ("\n" if not output.endswith("\n") else ""))
    return 0
