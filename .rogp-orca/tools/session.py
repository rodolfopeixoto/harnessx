"""Vincule um perfil, prepare a próxima sessão e registre o checkpoint."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

SUPPORT = Path(__file__).resolve().parents[1]
ROOT = SUPPORT.parent if SUPPORT.name == ".rogp-orca" else SUPPORT
ROUTES = ("interview", "website", "system", "advertisement", "video", "image", "strategy")
AGENTS = ("claude", "codex", "antigravity", "gemini")
PACK_LIMIT = 32768


def engine_evidence():
    """Módulo de evidência do motor de contexto, quando instalado ao lado desta ferramenta."""
    if not (Path(__file__).parent / "context_engine/evidence.py").is_file():
        return None
    sys.path.insert(0, str(Path(__file__).parent))
    sys.dont_write_bytecode = True
    try:
        from context_engine import evidence
    except ImportError:
        return None
    return evidence


def identifier(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", value):
        raise argparse.ArgumentTypeError("Use um ID com letras minúsculas, números, hífen ou sublinhado.")
    return value


def project_path(path):
    candidate = ROOT / path
    if not candidate.is_relative_to(ROOT) or candidate.resolve() != candidate:
        raise ValueError(f"Caminho fora do projeto ou via link: {path}")
    return candidate


def support_path(path):
    return project_path(str((SUPPORT / path).relative_to(ROOT)))


def state_path(path):
    target = support_path(path)
    legacy = project_path(path)
    return legacy if legacy.exists() and (path == "STATE.md" or not target.exists()) else target


def run(*command, cwd=ROOT):
    result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE)
    if result.returncode:
        if "agent" in command and "launch" in command:
            raise ValueError("Falha ou resposta perdida ao abrir sessão. Confira o worktree antes de repetir.")
        raise ValueError(f"Falha ao executar {Path(command[0]).name}, código {result.returncode}.")
    return result.stdout


def shared_hub(explicit):
    pinned = explicit or os.environ.get("ROGP_PROFILE_HUB")
    if pinned:
        hub = Path(pinned).expanduser().resolve()
    else:
        git_dir = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=ROOT, capture_output=True, text=True,
        )
        project = Path(git_dir.stdout.strip()).parent if git_dir.returncode == 0 else ROOT
        hub = project.parent / "rogp-profiles"
    if not (hub / "profile.py").is_file():
        raise ValueError("Checkout do rogp-profiles indisponível. Indique --hub ou ROGP_PROFILE_HUB.")
    return hub


def profile_command(hub, *args):
    return json.loads(run(sys.executable, str(hub / "profile.py"), *args, cwd=hub))


def bind(args):
    hub = shared_hub(args.hub)
    target = state_path("state/profile.json")
    if target.exists():
        actual = json.loads(target.read_text(encoding="utf-8"))
        if actual != {"id": args.id, "task": args.tarefa} or args.criar:
            raise ValueError(f"Já existe um vínculo em {target}. Revise-o antes de substituir.")
        return {"vinculo": str(target), "perfil": args.id}
    if args.criar:
        profile_command(hub, "new", "--id", args.id, "--kind", args.tipo,
                        "--label", args.nome, "--language", "pt-BR")
    profile_command(hub, "status", "--id", args.id, "--task", args.tarefa)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as out:
        json.dump({"id": args.id, "task": args.tarefa}, out, ensure_ascii=False, indent=2)
        out.write("\n")
    return {"vinculo": str(target), "perfil": args.id}


def profile_context(args):
    if args.sem_perfil:
        return b""
    if args.profile_id:
        entity = args.profile_id
        task = args.tarefa_perfil
    else:
        binding = state_path("state/profile.json")
        if not binding.is_file():
            if args.tarefa_perfil or args.revisao_perfil:
                raise ValueError("A profile binding is required in state/profile.json for this request.")
            return b""
        selection = json.loads(binding.read_text(encoding="utf-8"))
        entity = selection["id"]
        task = args.tarefa_perfil or selection.get("task") or selection["tarefa"]
    hub = shared_hub(args.hub)
    with TemporaryDirectory(prefix="rogp-perfil-") as temp:
        output = Path(temp).resolve() / "profile.md"
        command = ["context", "--id", entity, "--task", task,
                   "--goal", args.objetivo, "--mode", "internal",
                   "--max-chars", "6000", "--output", str(output)]
        if args.revisao_perfil:
            command += ["--revision", str(args.revisao_perfil)]
        profile = profile_command(hub, *command)
        header = f"\n## Perfil {entity} · revisão {profile['revision']}\n"
        return header.encode("utf-8") + output.read_bytes()


def session_budget(tokens, window):
    limit = min(200000, window) if window else 200000
    target = min(150000, limit * 3 // 4)
    action = "sem_medicao"
    if tokens is not None:
        if tokens >= limit:
            action = "rotacao_necessaria"
        elif tokens >= target:
            action = "registrar_e_rotacionar"
        else:
            action = "continuar"
    return {"tokens_contexto": tokens, "alvo": target, "teto": limit, "acao": action}


def prepare(args):
    state = state_path(f"state/{args.retomar}.md") if args.retomar else state_path("STATE.md")
    if args.retomar and not state.exists() and (ROOT / "estado").is_dir():
        state = project_path(f"estado/{args.retomar}.md")
    checkpoint = str(state.relative_to(ROOT))
    command = [sys.executable, str(SUPPORT / "tools/task_context.py"),
               args.tarefa, "--limite", "26000"]
    if args.retomar:
        command += ["--estado", checkpoint]
    for option in ("estilo", "canal", "embalagem", "ep"):
        if value := getattr(args, option):
            command += [f"--{option}", value]
    context = run(*command)
    freshness = ""
    evidence = engine_evidence() if args.retomar else None
    if evidence:
        report = evidence.freshness(state)
        if report["status"] in ("velho", "divergente", "estranho") and not args.accept_stale:
            raise ValueError(f"Checkpoint {report['status']}: {report.get('detail', '')}. Atualize com "
                             "`rogp_context.py handoff prepare` ou repita com --accept-stale e registre o motivo.")
        freshness = (f"Frescor do checkpoint: {report['status']}"
                     + (f" ({report['detail']})" if report.get("detail") else "")
                     + (". Arquivos alterados depois: " + ", ".join(report["changed_after"][:15])
                        if report.get("changed_after") else "") + ".\n\n")
    if not args.retomar:
        with state.open("rb") as source:
            excerpt = source.read(4097)
        if len(excerpt) > 4096:
            excerpt = excerpt[:4096].rpartition(b"\n")[0]
        context += f"\n## {checkpoint} [inicio]\n".encode() + excerpt + b"\n"
    prompt = (
        f"# Sessão ROGP · {args.objetivo}\n\n"
        f"Leia AGENTS.md e retome a partir de {checkpoint}. Use o escopo abaixo. "
        "At each completed step, check the context meter if available. At the session budget target, "
        "record the verified result, artifact or receipt, profile ID and revision, and next action "
        "before starting another step. Resume that checkpoint on the same worktree.\n\n"
        + freshness
    ).encode("utf-8") + context + profile_context(args)
    if len(prompt) > PACK_LIMIT:
        raise ValueError(f"Pacote acima de {PACK_LIMIT} bytes. Reduza as referências da tarefa.")
    if not args.agente:
        sys.stdout.buffer.write(prompt)
        return None
    cli = os.environ.get("ORCA_CLI_COMMAND") or ("orca-ide" if sys.platform.startswith("linux") else "orca")
    command = [cli, "agent", "launch", "--agent", args.agente,
               "--worktree", f"path:{ROOT}", "--prompt", prompt.decode("utf-8"), "--json"]
    if args.modelo:
        command += ["--model", args.modelo]
    result = json.loads(run(*command))
    if not result.get("ok"):
        raise ValueError("O Orca não confirmou a abertura da sessão. Confira o worktree antes de repetir.")
    return result


def record(args):
    target = state_path(f"state/{args.id}.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    if args.artefato:
        if not project_path(args.artefato).exists():
            raise ValueError(f"Artefato indisponível: {args.artefato}")
    budget = session_budget(args.tokens_contexto, args.janela)
    if args.tokens_contexto is None:
        usage = "medição indisponível"
    else:
        usage = f"{args.tokens_contexto} tokens · {budget['acao']}"
    origin = (args.source_thread, args.source_turn, args.profile_id,
              args.profile_revision, args.profile_task)
    handoff = ""
    if any(value is not None for value in origin):
        if not all(origin) or args.profile_revision < 1:
            raise ValueError("Rotation requires a source session, turn and complete profile binding.")
        handoff = (
            f"**Sessão de origem** {args.source_thread}\n\n"
            f"**Turno de origem** {args.source_turn}\n\n"
            f"**Perfil** {args.profile_id} · {args.profile_revision} · {args.profile_task}\n\n"
        )
    content = (
        f"# {args.id}\n\n"
        f"**Etapa e resultado** {args.etapa}\n\n"
        f"**Artefato** {args.artefato or 'sem artefato'}\n\n"
        f"**Verificação** {args.verificacao}\n\n"
        f"**Bloqueio** {args.bloqueio or 'nenhum registrado'}\n\n"
        f"**Próxima ação** {args.proxima}\n\n"
        f"**Contexto** {usage}\n\n" + handoff
    )
    if len(content.encode("utf-8")) > 8192:
        raise ValueError("Reduza o checkpoint a 8192 bytes. Registre detalhes no artefato.")
    evidence = engine_evidence()
    if evidence:
        # Mesma evidência do motor de contexto: HEAD, diff, testes observados e sessão. O arquivo vai para o Git:
        # nada entra sem o filtro de segredos e de caminhos da máquina.
        from context_engine.privacy import clean
        content = clean(content)
        data = clean(evidence.collect("record"))
        content += "## Evidência\n\n```json\n" + json.dumps(data, ensure_ascii=False, indent=1) + "\n```\n"
    with target.open("x", encoding="utf-8") as out:
        out.write(content)
    return {"checkpoint": str(target), **budget}


def usage_args(p):
    p.add_argument("--context-tokens", "--tokens-contexto", dest="tokens_contexto", type=int, help="medição atual do contexto informada pelo cliente")
    p.add_argument("--window", "--janela", dest="janela", type=int, help="janela de contexto comprovada para o cliente")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="comando", required=True)
    form = commands.add_parser("bind", aliases=["vincular"])
    form.add_argument("id", type=identifier)
    form.add_argument("--task", "--tarefa", dest="tarefa", choices=ROUTES, required=True)
    form.add_argument("--hub")
    form.add_argument("--create", "--criar", dest="criar", action="store_true", help="criar perfil no checkout explícito do hub")
    form.add_argument("--kind", "--tipo", dest="tipo", choices=("business", "brand", "person", "persona", "product", "offer", "style"))
    form.add_argument("--nome")
    prep = commands.add_parser("prepare", aliases=["preparar"])
    prep.add_argument("tarefa", help="tarefa do catálogo state/contexts.json")
    prep.add_argument("--goal", "--objetivo", dest="objetivo", required=True)
    prep.add_argument("--resume", "--retomar", dest="retomar", type=identifier)
    prep.add_argument("--hub")
    prep.add_argument("--accept-stale", action="store_true",
                      help="retomar checkpoint velho, divergente ou estranho, com o motivo registrado")
    profile_choice = prep.add_mutually_exclusive_group()
    profile_choice.add_argument("--profile-id", type=identifier, help="use this entity for this session only")
    profile_choice.add_argument("--without-profile", "--sem-perfil", dest="sem_perfil", action="store_true")
    prep.add_argument("--profile-revision", "--revisao-perfil", dest="revisao_perfil", type=int)
    prep.add_argument("--profile-task", "--tarefa-perfil", dest="tarefa_perfil", choices=ROUTES)
    prep.add_argument("--style", "--estilo", dest="estilo", help="variante de contexto cadastrada")
    prep.add_argument("--channel", "--canal", dest="canal", help="canal para tarefas editoriais do Studio")
    prep.add_argument("--packaging", "--embalagem", dest="embalagem", help="embalagem aprovada para roteiro no Studio")
    prep.add_argument("--ep", help="episódio legado, conforme regras do Studio")
    prep.add_argument("--agent", "--agente", dest="agente", choices=AGENTS, help="abrir a sessão no Orca")
    prep.add_argument("--model", "--modelo", dest="modelo", help="ID de modelo aceito pelo executor escolhido")
    handoff = commands.add_parser("record", aliases=["registrar"])
    handoff.add_argument("id", type=identifier, help="identificador novo da etapa ou revisão")
    handoff.add_argument("--step", "--etapa", dest="etapa", required=True)
    handoff.add_argument("--artefato")
    handoff.add_argument("--verification", "--verificacao", dest="verificacao", required=True)
    handoff.add_argument("--next", "--proxima", dest="proxima", required=True)
    handoff.add_argument("--bloqueio")
    handoff.add_argument("--source-thread", type=identifier)
    handoff.add_argument("--source-turn", type=identifier)
    handoff.add_argument("--profile-id", type=identifier)
    handoff.add_argument("--profile-revision", type=int)
    handoff.add_argument("--profile-task", choices=ROUTES)
    usage_args(handoff)
    usage_args(commands.add_parser("budget", aliases=["orcamento"]))
    args = parser.parse_args()
    args.comando = {"bind": "vincular", "prepare": "preparar", "record": "registrar", "budget": "orcamento"}.get(args.comando, args.comando)
    if args.comando == "vincular" and args.criar and not (args.hub and args.tipo and args.nome):
        parser.error("--criar requer --hub, --tipo e --nome.")
    if args.comando == "preparar" and args.profile_id and not args.tarefa_perfil:
        parser.error("--profile-id requires --profile-task")
    if args.comando == "preparar" and args.modelo and not args.agente:
        parser.error("--modelo requer --agente.")
    if args.comando in ("registrar", "orcamento"):
        if (args.tokens_contexto is not None and args.tokens_contexto < 0) or (
            args.janela is not None and args.janela <= 0
        ):
            parser.error("Informe medidas positivas de contexto e janela.")
    operations = {"vincular": bind, "preparar": prepare, "registrar": record,
                  "orcamento": lambda values: session_budget(values.tokens_contexto, values.janela)}
    try:
        result = operations[args.comando](args)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False))
    except FileExistsError as exc:
        parser.exit(1, f"Já existe um checkpoint ou vínculo nesse caminho. Use uma nova revisão. {exc.filename}\n")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Sessão indisponível: {exc}\n")


if __name__ == "__main__":
    main()
