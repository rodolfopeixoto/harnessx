"""Linha de comando do portão local (`verify.py`)."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import VERSION, env, githooks, iac, plan as planning, provision, runner, tools
from .detect import Project

COMMANDS = ("run", "plan", "check", "setup", "tools", "hooks", "status", "image")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="verify.py",
        description="Portão local: testes, lint, tipos e segurança, nesta ordem. Sem subcomando, roda o portão completo.")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command")

    r = sub.add_parser("run", help="roda o portão (padrão)")
    r.add_argument("--stage", choices=planning.STAGES, default="full",
                   help="full: tudo; pre-push: tudo + segredos dos commits enviados; pre-commit: lint e segredos do que "
                        "foi preparado")
    r.add_argument("--remote", help="nome do remoto (passado pelo hook pre-push)")
    r.add_argument("--fail-fast", action="store_true", help="para no primeiro passo que falhar")
    r.add_argument("--verbose", action="store_true", help="mostra a saída de todos os passos")
    r.add_argument("--no-install", action="store_true", help="não instala ferramentas ausentes (falha no passo)")
    r.add_argument("--json", action="store_true", help="relatório em JSON no fim")

    p = sub.add_parser("plan", help="mostra os passos que rodariam, sem executar")
    p.add_argument("--stage", choices=planning.STAGES, default="full")
    p.add_argument("--json", action="store_true")

    c = sub.add_parser("check", help="pendências do portão, sem alterar nada (sai com 1 se houver)")
    c.add_argument("--json", action="store_true")
    s = sub.add_parser("setup", help="instala ferramentas, hooks Git e configs padrão de lint")
    s.add_argument("--check", action="store_true")
    s.add_argument("--deps", action="store_true",
                   help="instala também as dependências do projeto que faltam, com o lockfile congelado")
    s.add_argument("--json", action="store_true")

    t = sub.add_parser("tools", help="ferramentas fixadas em tools-lock.json")
    t.add_argument("action", choices=["install", "check", "list"])
    t.add_argument("--all", action="store_true", help="todas, não só as que este projeto usa")

    h = sub.add_parser("hooks", help="hooks Git pre-commit e pre-push")
    h.add_argument("action", choices=["install", "check"])

    sub.add_parser("status", help="último resultado do portão completo")

    i = sub.add_parser("image", help="release, fora do portão: vulnerabilidades, segredos e configuração de uma imagem "
                                     "construída localmente (Trivy), com SBOM CycloneDX")
    i.add_argument("image", help="nome de imagem local (Docker ou Podman), tarball do `docker save` ou pasta/tarball OCI")
    i.add_argument("--sbom", help="arquivo do SBOM CycloneDX (padrão: sbom-<imagem>.cdx.json na pasta atual)")
    i.add_argument("--platform", help="plataforma de uma imagem multiplataforma (os/arch)")
    return parser


def _print_report(report, as_json):
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    for line in report["done"]:
        print(line)
    for line in report["warnings"]:
        print("Aviso:", line)
    for line in report["pending"]:
        print("Pendência:", line)
    print(f"Portão {VERSION} · {len(report['pending'])} pendência(s)")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version")):
        argv = ["run", *argv]
    args = build_parser().parse_args(argv)
    try:
        return dispatch(args)
    except (ValueError, OSError, tools.ToolError) as error:
        print(f"verify: {error}", file=sys.stderr)
        return 2


def dispatch(args):
    if args.command == "run":
        refs = None
        if args.stage == "pre-push":
            lines = [] if sys.stdin.isatty() else sys.stdin.read().splitlines()
            lines = lines or githooks.framework_refs()
            refs, problems = githooks.pushed_ranges(lines, args.remote or os.environ.get("PRE_COMMIT_REMOTE_NAME"))
            if problems:
                for problem in problems:
                    print("rogp-gate:", problem, file=sys.stderr)
                return 1
            if not refs:
                print("rogp-gate: nada a enviar além de remoções; portão não necessário")
                return 0
            dirty = env.git("status", "--porcelain", "--untracked-files=no").stdout.strip()
            if dirty:
                print("rogp-gate: há alterações não commitadas em arquivos rastreados; o portão validaria outra árvore. "
                      "Faça commit ou guarde as alterações antes do push.", file=sys.stderr)
                return 1
        gate_plan = planning.build(args.stage, refs)
        report = runner.run(gate_plan, fail_fast=args.fail_fast, verbose=args.verbose, install=not args.no_install,
                            quiet=False, out=sys.stderr if args.json else sys.stdout)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return report["exit"]
    if args.command == "plan":
        gate_plan = planning.build(args.stage)
        rows = [{"id": s.id, "phase": s.phase, "label": s.label, "command": s.describe(),
                 "argv": list(s.argv) if s.argv else None, "cwd": s.cwd,
                 "origin": s.origin, "tools": list(s.tools)} for s in gate_plan.ordered()]
        if args.json:
            print(json.dumps({"stage": args.stage, "project": gate_plan.project.summary(), "steps": rows,
                              "pending": gate_plan.pending, "notes": gate_plan.notes}, ensure_ascii=False, indent=2))
        else:
            current = None
            for row in rows:
                if row["phase"] != current:
                    current = row["phase"]
                    print(f"== {planning.PHASE_TITLES[current]}")
                print(f"  {row['id']:<28} [{row['origin']}] {row['command']}" + (f" (em {row['cwd']})" if row["cwd"] != "." else ""))
            for note in gate_plan.notes:
                print("Nota:", note)
            for pending in gate_plan.pending:
                print("Pendência:", pending)
        return 0
    if args.command in ("check", "setup"):
        check = args.command == "check" or args.check
        report = provision.run(check=check, log=lambda m: print(m, file=sys.stderr), deps_pending=True,
                               deps=args.command == "setup" and args.deps)
        _print_report(report, args.json)
        return 1 if report["pending"] else 0
    if args.command == "tools":
        names = (sorted([*tools.LOCK["binaries"], "venv", "rules", "ruby", *tools.LOCK["go"]]) if args.all
                 else provision.needed_tools(Project()))
        if args.action == "list":
            print("\n".join(tools.describe()))
            print(f"Em {tools.home()} · plataforma {tools.platform_key()}")
            return 0
        if args.action == "install":
            problems = tools.ensure(names, log=lambda m: print(m, file=sys.stderr))
            for problem in problems:
                print("Pendência:", problem)
            print(f"{len(names) - len(problems)} de {len(names)} prontas em {tools.home()}")
            return 1 if problems else 0
        state = tools.status(names)
        for name, ok in state.items():
            print(f"{'ok      ' if ok else 'ausente '} {name}")
        return 0 if all(state.values()) else 1
    if args.command == "hooks":
        pending, notes = githooks.install(check=args.action == "check")
        for line in notes:
            print(line)
        for line in pending:
            print("Pendência:", line)
        return 1 if pending else 0
    if args.command == "image":
        return iac.scan_image(args.image, sbom=args.sbom, platform=args.platform,
                              log=lambda m: print(m, file=sys.stderr), out=print)
    if args.command == "status":
        last = runner.last(full=True)
        if not last:
            print("O portão completo ainda não rodou nesta worktree.")
            return 1
        current = f"{env.head()}:{runner.fingerprint()}"
        fresh = f"{last.get('head')}:{last.get('fingerprint')}" == current
        shallow = env.is_git() and env.shallow()
        print(json.dumps({**{k: last[k] for k in ("ts", "stage", "exit", "summary", "head", "logs")},
                          "current_tree": fresh, "shallow": shallow}, ensure_ascii=False, indent=2))
        if shallow:
            print(env.SHALLOW, file=sys.stderr)
        return 0 if last["exit"] == 0 and fresh and not shallow else 1
    return 2
