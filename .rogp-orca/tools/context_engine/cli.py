"""Interface de linha de comando do motor de contexto (mesmas operações do servidor MCP)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

from . import VERSION


def _print(data, as_json):
    if as_json or not isinstance(data, str):
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(data, end="" if data.endswith("\n") else "\n")


def build_parser():
    parser = argparse.ArgumentParser(prog="rogp_context.py", description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("search", help="busca híbrida no projeto e no hub")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=8)
    s.add_argument("--layer", choices=["episodic", "semantic", "procedural", "code"])
    s.add_argument("--source", choices=["project", "hub", "local"])
    s.add_argument("--mode", choices=["hybrid", "bm25", "vector"], default="hybrid")
    s.add_argument("--entity", help="inclui uma entidade do hub (projeto multi_entity)")
    s.add_argument("--include-retired", action="store_true",
                   help="inclui claims do hub aposentados ou substituídos, com peso menor")
    s.add_argument("--json", action="store_true")

    i = sub.add_parser("index", help="atualiza (ou reconstrói) o índice derivado")
    i.add_argument("--rebuild", action="store_true")
    i.add_argument("--stats", action="store_true")
    i.add_argument("--require-vectors", action="store_true", help="falha se algum trecho ficar sem vetor")

    sub.add_parser("tasks", help="lista as tarefas do catálogo")
    c = sub.add_parser("catalog", help="valida o catálogo de tarefas")
    c.add_argument("action", choices=["check"])
    c.add_argument("--json", action="store_true")

    p = sub.add_parser("pack", help="monta o pacote de uma tarefa dentro do orçamento")
    p.add_argument("task")
    p.add_argument("--goal", default="")
    p.add_argument("--budget", type=int, help="tokens estimados")
    p.add_argument("--entity")
    p.add_argument("--json", action="store_true")

    m = sub.add_parser("meter", help="mede o contexto da sessão pela telemetria do cliente")
    m.add_argument("--client", choices=["claude", "codex", "gemini", "antigravity"])
    m.add_argument("--transcript")
    m.add_argument("--session")

    k = sub.add_parser("checkpoint", help="registra checkpoint com evidência")
    k.add_argument("--id", help="publica em state/<id>.md (sem --id: automático, fora do Git)")
    k.add_argument("--step", "--etapa", dest="step")
    k.add_argument("--verification", "--verificacao", dest="verification")
    k.add_argument("--next", "--proxima", dest="next")
    k.add_argument("--artifact", "--artefato", dest="artifact")
    k.add_argument("--blocker", "--bloqueio", dest="blocker")
    k.add_argument("--client")
    k.add_argument("--profile", help="ID · revisão · tarefa do perfil usado")
    k.add_argument("--source-thread")
    k.add_argument("--source-turn")

    h = sub.add_parser("handoff", help="frescor, pacote e aceite de handoff")
    h.add_argument("action", choices=["check", "prepare", "accept"])
    h.add_argument("checkpoint", nargs="?")
    h.add_argument("--accept-stale", action="store_true", help="entrega mesmo velho/divergente, com aviso")
    h.add_argument("--task")
    h.add_argument("--goal")
    h.add_argument("--last-proof")
    h.add_argument("--next")
    h.add_argument("--json", action="store_true")

    r = sub.add_parser("memory", help="memória episódica, semântica e procedural")
    r.add_argument("action", choices=["read", "write", "propose"])
    r.add_argument("text")
    r.add_argument("--layer", choices=["episodic", "semantic", "procedural"])
    r.add_argument("--kind", default="note")
    r.add_argument("--target", choices=["glossary", "knowledge", "procedure", "hub"])
    r.add_argument("-k", type=int, default=8)

    d = sub.add_parser("dream", help="consolidação: propõe lições, termos e correções do hub")
    d.add_argument("action", nargs="?", default="run", choices=["run", "list", "show", "apply", "packet"])
    d.add_argument("id", nargs="?")
    d.add_argument("--since-days", type=float)
    d.add_argument("--min-sources", type=int, default=3)
    d.add_argument("--branch", help="aplica numa branch nova (para PR) em vez da árvore atual")
    d.add_argument("--dry-run", action="store_true")

    st = sub.add_parser("setup", help="registra MCP e hooks nos clientes, hooks do Git, embeddings e índice")
    st.add_argument("--check", action="store_true")
    st.add_argument("--embeddings", choices=["auto", "on", "off"], default="auto")
    st.add_argument("--no-clients", action="store_true")
    st.add_argument("--no-git-hooks", action="store_true")
    st.add_argument("--scope", choices=["project", "local"],
                    help="local: kit fora do Git; não altera arquivos rastreados e exclui os criados em .git/info/exclude")
    st.add_argument("--json", action="store_true")
    a = sub.add_parser("autosetup", help="chamado pelos hooks do Git")
    a.add_argument("--quiet", action="store_true")

    sub.add_parser("mcp", help="servidor MCP stdio")
    hk = sub.add_parser("hook", help="ponto de entrada dos hooks dos clientes")
    hk.add_argument("client", choices=["claude", "codex", "gemini", "antigravity"])
    hk.add_argument("event")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return dispatch(args)
    except (ValueError, OSError) as error:
        print(f"rogp_context: {error}", file=sys.stderr)
        return 1


def dispatch(args):
    command = args.command
    if command == "hook":
        from .hooks import main as hook_main
        return hook_main(args.client, args.event)
    if command == "mcp":
        from .mcp import serve
        return serve()
    if command == "search":
        from . import store
        index = store.Index()
        if args.entity:
            from . import hub
            hub.request(index, args.entity)
        found = index.search(args.query, k=args.k, layers=[args.layer] if args.layer else None,
                             sources=[args.source] if args.source else None, mode=args.mode,
                             include_retired=args.include_retired)
        _print(found if args.json else store.format_results(found), args.json)
        return 0
    if command == "index":
        from . import store
        if args.stats:
            _print(store.Index().stats(), True)
            return 0
        try:
            stats = store.rebuild() if args.rebuild else store.Index().refresh(
                progress=lambda done, total: print(f"\rVetores {done}/{total}", end="", file=sys.stderr))
        except Exception as error:  # noqa: BLE001 — falha do codificador vira mensagem e saída 1
            print(f"\nFalha ao indexar: {type(error).__name__}: {error}", file=sys.stderr)
            return 1
        print(file=sys.stderr)
        _print(stats, True)
        if args.require_vectors:
            current = store.Index().stats()
            if not current["embeddings"]["available"] or current["vectors"] < current["chunks"]:
                print(f"Vetores incompletos: {current['vectors']} de {current['chunks']} trechos "
                      f"({current['embeddings'].get('reason', 'embeddings disponíveis')})", file=sys.stderr)
                return 1
        return 0
    if command == "tasks":
        from . import catalog
        for row in catalog.describe():
            print(f"{row['task']:<28} [{row['profile']}] {row['description']}")
        return 0
    if command == "catalog":
        from . import catalog
        result = catalog.check()
        if args.json:
            _print(result, True)
        else:
            for problem in result["problems"]:
                print("Pendência:", problem)
            for warning in result["warnings"]:
                print("Aviso:", warning)
            print(f"{result['tasks']} tarefa(s) em {', '.join(result['files'])} · {len(result['problems'])} pendência(s)")
        return 0 if result["ok"] else 1
    if command == "pack":
        from . import pack
        if args.entity:
            from . import hub, store
            hub.request(store.Index(), args.entity)
        result = pack.build(args.task, args.goal, args.budget)
        _print(result if args.json else result["text"], args.json)
        if result["warnings"]:
            for warning in result["warnings"]:
                print("Aviso:", warning, file=sys.stderr)
        print(f"{result['tokens']}/{result['budget']} tokens estimados", file=sys.stderr)
        return 0
    if command == "meter":
        from . import meter
        _print(meter.measure(args.client, args.transcript, args.session), True)
        return 0
    if command == "checkpoint":
        from . import evidence
        narrative = {k: getattr(args, k) for k in ("step", "verification", "next", "artifact", "blocker", "profile",
                                                  "source_thread", "source_turn") if getattr(args, k)}
        if args.id:
            _print(evidence.publish(args.id, narrative, args.client), True)
        else:
            record = evidence.write_auto("manual", narrative, args.client)
            _print({"auto": record["id"], "head": record["evidence"].get("head")}, True)
        return 0
    if command == "handoff":
        from . import evidence
        if args.action == "accept":
            if not (args.last_proof and args.next):
                raise ValueError("Informe --last-proof e --next")
            receipt = evidence.accept(args.checkpoint, args.last_proof, args.next)
            _print(receipt, True)
            return 0 if receipt["accepted"] else 3
        if args.action == "check":
            report = evidence.freshness(evidence.resolve(args.checkpoint))
            _print(report, True)
            return 0 if report["status"] in ("fresco", "atualizavel", "sem_git", "sem_evidencia") else 3
        try:
            packet = evidence.handoff_packet(args.checkpoint, args.accept_stale, args.task, args.goal)
        except evidence.HandoffRefused as refused:
            print("Handoff recusado: " + json.dumps(refused.report, ensure_ascii=False, indent=2), file=sys.stderr)
            print("Atualize o checkpoint (`checkpoint --id <nova-revisão> ...`) ou use --accept-stale com justificativa.",
                  file=sys.stderr)
            return 3
        _print(packet if args.json else packet["text"], args.json)
        return 0
    if command == "memory":
        from . import memory, store
        if args.action == "read":
            print(store.format_results(memory.recall(args.text, args.layer, args.k)))
        elif args.action == "write":
            _print(memory.remember(args.text, args.kind), True)
        else:
            if not args.target:
                raise ValueError("Informe --target glossary|knowledge|procedure|hub")
            _print(memory.propose(args.text, args.target, args.kind), True)
        return 0
    if command == "dream":
        from . import dream
        if args.action == "list":
            _print(dream.listing(), True)
        elif args.action == "show":
            folders = dream.listing()
            target = args.id or (folders[-1]["id"] if folders else None)
            if not target:
                raise ValueError("Nenhuma proposta")
            print((dream._folder() / target / "PROPOSAL.md").read_text(encoding="utf-8"))
        elif args.action == "apply":
            if not args.id:
                raise ValueError("Informe o ID da proposta")
            _print(dream.apply(args.id, args.branch), True)
        elif args.action == "packet":
            print(dream.packet(args.id))
        else:
            report = dream.run(args.since_days, args.min_sources, write=not args.dry_run)
            print(dream.render(report))
            if report.get("folder"):
                print(f"Proposta em {report['folder']}")
        return 0
    if command == "setup":
        from . import setup
        report = setup.run(check=args.check, embeddings=args.embeddings, register=not args.no_clients,
                           hooks=not args.no_git_hooks, log=lambda m: print(m, file=sys.stderr),
                           scope=args.scope)
        if report.pop("reexec", False):
            # O processo atual não tem numpy: o índice com vetores é construído pelo Python do ambiente novo.
            from .embed import venv_python
            from .paths import TOOLS
            built = subprocess.run([str(venv_python()), str(TOOLS / "rogp_context.py"), "index", "--require-vectors"],
                                   capture_output=True, text=True)
            if built.returncode == 0:
                stats = json.loads(built.stdout)
                report["done"].append(f"Índice com vetores: {stats['chunks']} trechos, "
                                      f"{stats['vectors']['embedded']} vetores novos em {stats['seconds']} s")
            else:
                report["pending"].append("Falha ao indexar com vetores: " + (built.stderr or built.stdout).strip()[-400:])
        if args.json:
            _print(report, True)
        else:
            for line in report["done"]:
                print(line)
            for line in report["warnings"]:
                print("Aviso:", line)
            for line in report["pending"]:
                print("Pendência:", line)
            print(f"Contexto {VERSION} · {len(report['pending'])} pendência(s)")
        return 1 if report["pending"] else 0
    if command == "autosetup":
        from . import setup
        report = setup.autosetup(args.quiet)
        if not args.quiet:
            _print(report, True)
        return 0
    return 2
