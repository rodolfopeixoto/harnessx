"""Servidor MCP stdio (JSON-RPC 2.0, uma mensagem por linha) com as mesmas operações do CLI.

Processo de vida longa: o modelo de embeddings é carregado uma vez por sessão,
então a busca semântica fica disponível sem custo por chamada.
"""
from __future__ import annotations

import json
import os
import sys
import traceback

from . import VERSION

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


def _schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = [
    {"name": "search_context",
     "description": "Busca híbrida (BM25 + embeddings, fusão RRF) no projeto e no perfil do hub vinculado. "
                    "Use antes de abrir arquivos ao acaso. Devolve trechos com citação arquivo:linhas.",
     "inputSchema": _schema({"query": {"type": "string"}, "k": {"type": "integer", "default": 8},
                             "layer": {"type": "string", "enum": ["episodic", "semantic", "procedural", "code"]},
                             "source": {"type": "string", "enum": ["project", "hub", "local"]},
                             "entity": {"type": "string", "description": "entidade do hub a incluir (projetos multi_entity)"},
                             "include_retired": {"type": "boolean", "default": False,
                                                 "description": "inclui claims do hub aposentados ou substituídos, com peso menor"}},
                            ["query"])},
    {"name": "list_tasks", "description": "Tarefas do catálogo do projeto (base + perfis), com descrição.",
     "inputSchema": _schema({})},
    {"name": "build_task_pack",
     "description": "Monta o pacote de contexto de uma tarefa do catálogo dentro de um orçamento de tokens.",
     "inputSchema": _schema({"task": {"type": "string"}, "goal": {"type": "string"},
                             "budget_tokens": {"type": "integer"}, "entity": {"type": "string"}}, ["task"])},
    {"name": "context_meter",
     "description": "Mede o contexto da sessão a partir da telemetria do cliente (Claude, Codex, Gemini, Antigravity).",
     "inputSchema": _schema({"client": {"type": "string", "enum": ["claude", "codex", "gemini", "antigravity"]},
                             "transcript": {"type": "string"}, "session": {"type": "string"}})},
    {"name": "record_checkpoint",
     "description": "Registra checkpoint com evidência (HEAD, diff, testes observados, medição). Com id, publica em "
                    "state/<id>.md; sem id, grava checkpoint automático fora do Git.",
     "inputSchema": _schema({"id": {"type": "string"}, "step": {"type": "string"}, "verification": {"type": "string"},
                             "next": {"type": "string"}, "artifact": {"type": "string"}, "blocker": {"type": "string"}})},
    {"name": "handoff_check",
     "description": "Verifica frescor de um checkpoint contra o HEAD e devolve o pacote de handoff, ou a recusa.",
     "inputSchema": _schema({"checkpoint": {"type": "string"}, "accept_stale": {"type": "boolean"},
                             "task": {"type": "string"}, "goal": {"type": "string"}})},
    {"name": "handoff_accept",
     "description": "Sucessor confirma a última prova e a próxima ação do checkpoint.",
     "inputSchema": _schema({"checkpoint": {"type": "string"}, "last_proof": {"type": "string"},
                             "next": {"type": "string"}}, ["last_proof", "next"])},
    {"name": "memory_read",
     "description": "Recupera memória por camada (episodic, semantic, procedural) pelo mesmo índice.",
     "inputSchema": _schema({"query": {"type": "string"},
                             "layer": {"type": "string", "enum": ["episodic", "semantic", "procedural"]},
                             "k": {"type": "integer"}}, ["query"])},
    {"name": "memory_write",
     "description": "Grava nota episódica local (fora do Git) ou, com target, um candidato para glossário, "
                    "knowledge, procedimento ou hub, aplicado só após revisão da consolidação.",
     "inputSchema": _schema({"text": {"type": "string"},
                             "kind": {"type": "string", "enum": ["lesson", "fact", "decision", "preference", "glossary", "procedure", "hub", "note"]},
                             "target": {"type": "string", "enum": ["glossary", "knowledge", "procedure", "hub"]}},
                            ["text"])},
    {"name": "run_verification",
     "description": "Portão local obrigatório (substitui o GitHub Actions): testes, lint, tipos e segurança, nesta "
                    "ordem. Rode antes de declarar o trabalho pronto; o resultado vai para a evidência do checkpoint. "
                    "stage: full (padrão, o mesmo do pre-push) ou pre-commit (rápido). plan: só lista os passos.",
     "inputSchema": _schema({"stage": {"type": "string", "enum": ["full", "pre-commit"]},
                             "fail_fast": {"type": "boolean"}, "plan": {"type": "boolean"}})},
    {"name": "verification_status",
     "description": "Último resultado do portão local e se ele vale para a árvore atual (mesmo HEAD e alterações).",
     "inputSchema": _schema({})},
    {"name": "propose_consolidation",
     "description": "Roda a consolidação (dream): relê sessões, checkpoints, git log e notas e gera proposta revisável.",
     "inputSchema": _schema({"since_days": {"type": "number"}})},
]


def call(name, args):
    from . import dream, evidence, memory, meter, pack, store
    if name == "search_context":
        index = store.Index()
        if args.get("entity"):
            from . import hub
            hub.request(index, args["entity"])
        found = index.search(args["query"], k=int(args.get("k", 8)),
                             layers=[args["layer"]] if args.get("layer") else None,
                             sources=[args["source"]] if args.get("source") else None,
                             include_retired=bool(args.get("include_retired")))
        return store.format_results(found, max_chars=1200)
    if name == "list_tasks":
        from . import catalog
        return "\n".join(f"- {r['task']} [{r['profile']}]: {r['description']}" for r in catalog.describe())
    if name == "build_task_pack":
        if args.get("entity"):
            from . import hub
            hub.request(store.Index(), args["entity"])
        return pack.build(args["task"], args.get("goal", ""), args.get("budget_tokens"))["text"]
    if name == "context_meter":
        return json.dumps(meter.measure(args.get("client"), args.get("transcript"), args.get("session")), ensure_ascii=False)
    if name == "record_checkpoint":
        narrative = {k: args.get(k) for k in ("step", "verification", "next", "artifact", "blocker") if args.get(k)}
        if args.get("id"):
            return json.dumps(evidence.publish(args["id"], narrative), ensure_ascii=False)
        record = evidence.write_auto("manual", narrative)
        return f"Checkpoint automático {record['id']} gravado fora do Git."
    if name == "handoff_check":
        try:
            return evidence.handoff_packet(args.get("checkpoint"), args.get("accept_stale", False),
                                           args.get("task"), args.get("goal"))["text"]
        except evidence.HandoffRefused as refused:
            return "RECUSADO: " + json.dumps(refused.report, ensure_ascii=False)
    if name == "handoff_accept":
        return json.dumps(evidence.accept(args.get("checkpoint"), args["last_proof"], args["next"]), ensure_ascii=False)
    if name == "memory_read":
        return store.format_results(memory.recall(args["query"], args.get("layer"), int(args.get("k", 8))), max_chars=1200)
    if name == "memory_write":
        if args.get("target"):
            return json.dumps(memory.propose(args["text"], args["target"], args.get("kind", "lesson")), ensure_ascii=False)
        return json.dumps(memory.remember(args["text"], args.get("kind", "note")), ensure_ascii=False)
    if name in ("run_verification", "verification_status"):
        return verification(name, args)
    if name == "propose_consolidation":
        report = dream.run(args.get("since_days"))
        return dream.render(report) + f"\nPasta: {report.get('folder')}"
    raise KeyError(name)


def verification(name, args):
    """Roda verify.py em subprocesso: saída isolada do servidor e mesmo comportamento da linha de comando."""
    import subprocess
    from .paths import ROOT, TOOLS
    script = TOOLS / "verify.py"
    if not script.is_file():
        raise FileNotFoundError(f"{script} ausente: reinstale o kit com setup_project.py")
    if name == "verification_status":
        argv = ["status"]
    elif args.get("plan"):
        argv = ["plan", "--stage", args.get("stage", "full")]
    else:
        argv = ["run", "--stage", args.get("stage", "full")] + (["--fail-fast"] if args.get("fail_fast") else [])
    result = subprocess.run([sys.executable, str(script), *argv], cwd=str(ROOT), capture_output=True, text=True,
                            env={**os.environ, "ROGP_GATE_CLIENT": "mcp"}, stdin=subprocess.DEVNULL)
    text = (result.stdout + ("\n" + result.stderr if result.stderr.strip() else "")).strip()
    if len(text) > 12000:
        text = text[:3000] + "\n…\n" + text[-8000:]
    return f"{text}\n(saída {result.returncode})"


def respond(message):
    method = message.get("method")
    if method == "initialize":
        requested = (message.get("params") or {}).get("protocolVersion")
        return {"protocolVersion": requested if requested in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "rogp-context", "version": VERSION},
                "instructions": "Busque contexto do projeto e do hub com search_context antes de abrir arquivos ao acaso; "
                                "monte pacotes com build_task_pack; registre checkpoints com evidência; "
                                "verifique frescor com handoff_check antes de retomar trabalho de outra sessão; "
                                "rode run_verification (portão local) antes de declarar o trabalho pronto."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        params = message.get("params") or {}
        try:
            text = call(params.get("name"), params.get("arguments") or {})
            return {"content": [{"type": "text", "text": text}], "isError": False}
        except KeyError as error:
            return {"content": [{"type": "text", "text": f"Ferramenta ou argumento ausente: {error}"}], "isError": True}
        except Exception as error:  # noqa: BLE001 — erro da ferramenta volta ao modelo
            return {"content": [{"type": "text", "text": f"{type(error).__name__}: {error}"}], "isError": True}
    raise LookupError(method)


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            stdout.flush()
            continue
        if "id" not in message:
            continue  # notificação (ex.: notifications/initialized)
        try:
            reply = {"jsonrpc": "2.0", "id": message["id"], "result": respond(message)}
        except LookupError:
            reply = {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Method not found"}}
        except Exception:  # noqa: BLE001
            reply = {"jsonrpc": "2.0", "id": message["id"],
                     "error": {"code": -32603, "message": traceback.format_exc(limit=2)}}
        stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0
