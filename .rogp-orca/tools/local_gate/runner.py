"""Execução do plano: roda cada passo, guarda o log completo, resume e grava a evidência.

A evidência de cada rodada vai para `evidence.jsonl` do motor de contexto (tipo
`gate`), o mesmo arquivo que alimenta o bloco "## Evidência" dos checkpoints e o
campo "Verificação" quando o agente não escreve um. O último resultado também fica
em `<git-path>/rogp-context/gate/last.json`, usado pelos hooks dos agentes.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from . import env, githooks, gitenv, hostpaths, iac, plan as planning, process, tools

CHUNK = 400
TAIL_LINES = 60


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gate_dir() -> Path:
    path = env.data_dir() / "gate"
    path.mkdir(parents=True, exist_ok=True)
    return path


def fingerprint():
    """Impressão digital da árvore: diff contra HEAD + arquivos novos não ignorados (nomes e conteúdo)."""
    if not env.is_git():
        return None
    ignored = [":(exclude,glob)**/__pycache__/**"]
    support = env.support_rel()
    if support:
        ignored.append(f":(exclude,glob){support}/state/*.md")
    diff = env.git("diff", "HEAD", "--binary", "--", ".", *ignored).stdout
    untracked = env.git("ls-files", "--others", "--exclude-standard", "--", ".", *ignored).stdout
    names = [n for n in untracked.splitlines() if n and (env.ROOT / n).is_file()]
    hashes = env.git("hash-object", "--stdin-paths", input_text="\n".join(names) + "\n").stdout if names else ""
    return hashlib.sha256((diff + "\0" + untracked + "\0" + hashes).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ verificações internas
def _builtin(step, project, jobs):
    name = step.builtin
    if name == "no_tests":
        return 1, ("Nenhum teste automático encontrado. Regra ROGP: todo projeto tem testes automáticos.\n"
                   "Crie testes (pytest/unittest, script test do package.json, go test, cargo test, rspec) ou declare "
                   "o comando em .rogp-orca/gate.json: {\"tests\": {\"commands\": [\"...\"]}}.")
    if name == "missing":
        return 1, step.shell
    if name == "no_actions":
        return 1, ("GitHub Actions não é usado em projetos ROGP: tudo roda neste portão local.\n"
                   + "\n".join(f"- {f}" for f in step.files)
                   + "\nMigre o que cada workflow fazia (procedures/LOCAL_GATE.md#migrar-actions) e remova a pasta.")
    if name == "json":
        return _check_json(step.files)
    if name == "toml":
        return _check_toml(step.files)
    if name == "gofmt":
        return _run_capture(["gofmt", "-l", *step.files], expect_empty=True,
                            empty_message="Arquivos Go fora do gofmt (rode `gofmt -w`):")
    if name == "ruby_syntax":
        failures = []
        for name_ in step.files:
            code, output = _run_capture([*(step.argv or ["ruby", "-wc"]), name_], extra_env=step.env)
            if code or "warning" in output:
                failures.append(output.strip())
        return int(bool(failures)), "\n".join(failures) or f"{len(step.files)} arquivo(s) Ruby com sintaxe válida"
    if name == "rubocop":
        return _rubocop(step)
    if name == "secrets_worktree":
        return _secrets_worktree()
    if name == "sast":
        return _sast(step, project, jobs)
    if name == "osv":
        return _osv()
    if name == "govulncheck":
        return _govulncheck(step)
    if name == "host_paths":
        return hostpaths.scan(step.files, project.config)
    if name == "trivy_config":
        return iac.config_scan(project, gate_dir() / "trivy")
    raise ValueError(f"verificação interna desconhecida: {name}")


def resolve(argv, environment):
    """Executável pelo PATH com shutil.which, que pula pastas ilegíveis do PATH. Sem resolver, o
    subprocess levantaria PermissionError (não FileNotFoundError) ao passar por uma delas."""
    if os.sep in argv[0]:
        return argv
    found = shutil.which(argv[0], path=environment.get("PATH", os.defpath))
    if not found:
        raise FileNotFoundError(argv[0])
    return [found, *argv[1:]]


def _not_found(argv, error):
    detail = "" if isinstance(error, FileNotFoundError) else f" ({error.strerror or error})"
    return f"Comando não encontrado: {argv[0]}{detail}. Instale-o ou declare outro comando em gate.json."


def log_name(step_id):
    """Nome de arquivo do log de um passo: só [A-Za-z0-9_-] antes do `.log`, com hash curto do ID para IDs
    distintos nunca colidirem (`lint:go-tools/a` e `lint:go-tools_a`)."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", step_id).strip("_") or "passo"
    return f"{safe}-{hashlib.sha256(step_id.encode()).hexdigest()[:8]}.log"


# Como o RuboCop (e o Ruby) avisam que uma config pede algo que não está instalado.
MISSING_PLUGIN = re.compile(r"cannot load such file -- ([\w./-]+)|Failed to load plugin `([^`]+)`"
                            r"|Gem::MissingSpecError.*?'([\w.-]+)'|[Cc]ould not find (?:gem )?'([\w.-]+)'")

# Linha de pilha do Ruby: `<caminho>:<linha>:in '<método>'`. O caminho pode ter espaço (HOME "um caminho").
STACK_FRAME = re.compile(r"^\s*(from )?.+:\d+:in [`'<]")


def _rubocop(step):
    """RuboCop gerenciado em lotes. Uma config com plugin fora do lock reprova com o nome dele e a saída."""
    code, chunks = 0, []
    for start in range(0, len(step.files), CHUNK):
        batch_code, output = _run_capture([*step.argv, *step.files[start:start + CHUNK]], extra_env=step.env)
        chunks.append(output)
        code = code or batch_code
    output = "".join(chunks)
    missing = sorted({next(g for g in match.groups() if g) for match in MISSING_PLUGIN.finditer(output)})
    if code and missing:
        # A pilha de chamadas do Ruby não ajuda quem lê: fica só a mensagem do RuboCop.
        output = "\n".join(line for line in output.splitlines() if not STACK_FRAME.match(line)) + "\n"
        pinned = ", ".join(tools.RUBY.get("plugins", [])) or "nenhum"
        output += (f"\nO RuboCop do portão não tem {', '.join(missing)}, pedido por uma .rubocop.yml (require: ou "
                   f"plugins:). Plugins fixados no portão: {pinned}. O RuboCop parou nessa configuração, e os arquivos "
                   "que ela cobre não foram verificados. Para usar outro plugin, rode o RuboCop do projeto: ponha rubocop e o plugin no Gemfile, rode `bundle "
                   "install` e deixe `bundle` no PATH; ou tire o plugin da configuração.")
    return code, output


def _run_capture(argv, cwd=None, expect_empty=False, empty_message="", input_text=None, extra_env=None):
    environment = {**gitenv.clean(), **(extra_env or {})}
    try:
        result = process.run(resolve(argv, environment), cwd=str(cwd or env.ROOT), input_text=input_text,
                             env=environment)
    except OSError as error:
        return 127, _not_found(argv, error)
    output = (result.stdout or "") + (result.stderr or "")
    if expect_empty and result.returncode == 0 and result.stdout.strip():
        return 1, empty_message + "\n" + result.stdout
    return result.returncode, output


def _strip_jsonc(text):
    out, i, quote = [], 0, False
    while i < len(text):
        char = text[i]
        if quote:
            out.append(char)
            if char == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif char == '"':
                quote = False
        elif char == '"':
            quote = True
            out.append(char)
        elif text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        else:
            out.append(char)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def _check_json(files):
    from .detect import JSONC
    problems = []
    for name in files:
        try:
            text = (env.ROOT / name).read_text(encoding="utf-8")
            json.loads(_strip_jsonc(text) if JSONC.search(name) else text)
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{name}: {error}")
        except ValueError as error:
            problems.append(f"{name}:{getattr(error, 'lineno', '?')}: JSON inválido: {error}")
    return int(bool(problems)), "\n".join(problems) or f"{len(files)} arquivo(s) JSON válidos"


def _check_toml(files):
    try:
        import tomllib
    except ImportError:
        python = tools.venv_bin("python")
        if python.is_file():
            code = ("import sys, tomllib\nbad = 0\nfor n in sys.argv[1:]:\n    try:\n        tomllib.load(open(n, 'rb'))\n"
                    "    except Exception as e:\n        print(f'{n}: TOML inválido: {e}'); bad = 1\nsys.exit(bad)\n")
            return _run_capture([str(python), "-c", code, *files])
        return 1, "TOML sem verificador: Python < 3.11 e venv do portão ausente (rode `verify.py tools install`)"
    problems = []
    for name in files:
        try:
            with (env.ROOT / name).open("rb") as stream:
                tomllib.load(stream)
        except (OSError, ValueError) as error:
            problems.append(f"{name}: TOML inválido: {error}")
    return int(bool(problems)), "\n".join(problems) or f"{len(files)} arquivo(s) TOML válidos"


def _secrets_worktree():
    """Segredos em alterações ainda não commitadas e em arquivos novos (o histórico é outro passo)."""
    if not env.is_git():
        argv = [tools.path("gitleaks"), "dir", str(env.ROOT), "--redact", "--no-banner", "--exit-code", "1"]
        return _run_capture(argv)
    diff = env.git("diff", "HEAD", "--no-color", "-U0") if env.head() else env.git("diff", "--cached", "--no-color")
    parts = [diff.stdout]
    untracked = env.git("ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0")
    for name in untracked:
        path = env.ROOT / name
        if name and path.is_file() and path.stat().st_size < 5_000_000:
            try:
                parts.append(f"+++ b/{name}\n" + path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    text = "\n".join(parts)
    if not text.strip():
        return 0, "Sem alterações não commitadas nem arquivos novos"
    config = [a for name in (".gitleaks.toml",) if (env.ROOT / name).is_file() for a in ("--config", str(env.ROOT / name))]
    return _run_capture([tools.path("gitleaks"), "stdin", "--redact", "--no-banner", "--exit-code", "1",
                         "--log-level", "warn", *config], input_text=text)


def _sast(step, project, jobs):
    folder = tools.rules_dir()
    argv = [tools.path("opengrep"), "scan", "--error", "--disable-version-check", "--quiet", "--jobs", str(jobs),
            "--severity", "ERROR", "--severity", "WARNING"]
    for path in tools.rule_paths(step.files):
        argv += ["--config", path.relative_to(folder).as_posix()]
    patterns = list(project.config.get("exclude") or [])
    kit_code = env.kit_code_rel()
    if kit_code:
        patterns.append(kit_code)
    if not env.is_git():
        patterns += [path.relative_to(env.ROOT).as_posix() for path in env.cache_dirs() if path.is_relative_to(env.ROOT)]
    for pattern in patterns:
        argv += ["--exclude", pattern]
    argv.append(str(env.ROOT))
    # cwd nas regras: os IDs ficam curtos (python.flask.security...) em vez do caminho do cache.
    return _run_capture(argv, cwd=folder)


# O osv-scanner segue e sai com o código dos outros ecossistemas quando falta a base de um deles.
MISSING_DB = re.compile(r"could not load db for (\S+) ecosystem|no offline version of the OSV database", re.I)


def _osv_missing(output):
    """Ecossistemas cujos lockfiles ficaram sem auditoria por falta da base offline."""
    found = {match.group(1) or "?" for match in MISSING_DB.finditer(output)}
    return sorted(found - {"?"}) or sorted(found)


def _osv():
    """Base de vulnerabilidades local: baixa quando tem mais de 24 h ou falta a de algum ecossistema presente;
    senão usa o cache (offline). Lockfile sem auditoria reprova o passo, qualquer que seja o código de saída."""
    database = tools.osv_db_dir()
    zips = list(database.rglob("all.zip"))
    age = time.time() - min(p.stat().st_mtime for p in zips) if zips else None
    base = [tools.path("osv-scanner"), "scan", "source", "-r", "--offline-vulnerabilities", "--allow-no-lockfiles",
            "--verbosity", "warn"]
    config = env.ROOT / "osv-scanner.toml"
    if config.is_file():
        base += ["--config", str(config)]
    extra = {"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(database)}
    target = [str(env.ROOT)]

    def scan(download):
        return _run_capture(base + (["--download-offline-databases"] if download else []) + target, extra_env=extra)

    note = ""
    if age is None or age > 24 * 3600:
        # Baixa (ou atualiza) as bases de todos os ecossistemas presentes antes de valer o resultado.
        code, output = scan(True)
        if code not in (0, 1, 128) or _osv_missing(output):
            if not zips:
                return (code or 1), (output + "\nBase de vulnerabilidades indisponível: sem rede e sem cache em "
                                     + str(database))
            note = (f"\nAviso: base de vulnerabilidades não atualizada (sem rede?); usando cache de "
                    f"{int(age // 3600)} h em {database}.")
            code, output = scan(False)
    else:
        code, output = scan(False)
        if code not in (0, 1, 128) or _osv_missing(output):
            # Ecossistema novo (ex.: Gemfile.lock num projeto que só tinha npm): baixa a base que falta.
            code, output = scan(True)
    missing = _osv_missing(output)
    if missing:
        return (code if code not in (0, 128) else 1), (
            output + note + "\nLockfiles sem auditoria: falta a base offline de " + ", ".join(missing)
            + f" em {database} e o download falhou (sem rede?). O passo reprova até a base ser baixada.")
    return (0 if code == 128 else code), output + note


NETWORK = re.compile(r"(dial tcp|no such host|connection refused|i/o timeout|TLS handshake|network is unreachable|"
                     r"fetching vulnerabilities|vuln\.go\.dev)", re.I)


def _govulncheck(step):
    code, output = _run_capture([tools.path("govulncheck"), "./..."], cwd=env.ROOT / step.cwd)
    if code and code != 3 and NETWORK.search(output):
        return 0, (output + "\nAviso: govulncheck sem acesso à base vuln.go.dev; as dependências Go foram "
                   "auditadas offline pelo osv-scanner neste mesmo portão.")
    return code, output


# ------------------------------------------------------------------ execução
def _execute(step, project, verbose, jobs, sink):
    started = time.time()
    if step.builtin:
        code, output = _builtin(step, project, jobs)
    else:
        cwd = env.ROOT / step.cwd
        command_env = {**(os.environ if step.git_index else gitenv.clean()), **step.env}
        batches = [step.files[i:i + CHUNK] for i in range(0, len(step.files), CHUNK)] if step.files else [[]]
        code, chunks = 0, []
        for batch in batches:
            argv = ["sh", "-c", step.shell] if step.shell else [*step.argv, *batch]
            try:
                result = process.run(resolve(argv, command_env), cwd=str(cwd), env=command_env, merge=True, sink=sink)
                if verbose:
                    sys.stdout.write(result.stdout or "")
                chunks.append(result.stdout or "")
                if result.returncode not in step.ok_codes:
                    code = result.returncode or 1
            except OSError as error:
                chunks.append(_not_found(argv, error))
                code = 127
        output = "".join(chunks)
    return code, output, round(time.time() - started, 1)


def _tail(output, size=1500):
    """Últimas linhas da saída, começando numa palavra inteira."""
    text = "\n".join(output.rstrip().splitlines()[-15:])
    return text if len(text) <= size else re.sub(r"^\S*", "", text[-size:], count=1)


def _written(sink, fallback=""):
    """O que o passo já tinha escrito quando foi cortado."""
    try:
        return sink.read_text(encoding="utf-8", errors="replace") or fallback
    except OSError:
        return fallback


def _expired(step, limit, output):
    where = (f'limits.steps["{step.id}"] ou limits.step_seconds' if limit.kind == "do passo"
             else "limits.total_seconds")
    ending = "" if not output or output.endswith("\n") else "\n"
    return (f"{output}{ending}Prazo {limit.kind} vencido: {limit.seconds:g}s ({where} no gate.json). O passo foi "
            "encerrado com todos os processos dele; a saída acima vai até esse ponto.")


def _save_log(path, text):
    """Grava o log do passo. Falhou: devolve o motivo, que reprova só esse passo."""
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        return f"Log do passo não gravado em {path}: {error}"
    return None


def run(plan, fail_fast=False, verbose=False, install=True, quiet=False, out=None, record=True, waited=0):
    """Roda o plano dentro do prazo total. `waited` são os segundos de fila, que não contam no prazo."""
    with process.deadline("total", plan.limits.total) as total:
        return _run(plan, fail_fast, verbose, install, quiet, out, record, waited, total)


def _run(plan, fail_fast, verbose, install, quiet, out, record, waited, total):
    out = out or sys.stdout

    def say(text=""):
        if not quiet:
            print(text, file=out, flush=True)

    project, limits = plan.project, plan.limits
    stamp = time.strftime("%Y%m%dT%H%M%S")
    logs = gate_dir() / "runs" / stamp
    logs.mkdir(parents=True, exist_ok=True)
    for old in sorted((gate_dir() / "runs").iterdir())[:-20]:
        shutil.rmtree(old, ignore_errors=True)
    missing = {}
    providers = plan.required_tools()
    state = tools.status(providers)
    # Faltam dependências que o portão não instala: nada mais vai rodar, então não baixa ferramentas agora.
    blocked = any(s.phase == "deps" and s.builtin for s in plan.steps)
    if install and not blocked and not all(state.values()):
        say("Instalando ferramentas fixadas do portão (tools-lock.json)…")
        for problem in tools.ensure([p for p, ok in state.items() if not ok], log=lambda m: say("  " + m)):
            missing[problem.split(":", 1)[0]] = problem
    else:
        missing = {p: f"{p}: não instalado (rode `verify.py tools install`)" for p, ok in state.items() if not ok}
    say(f"Portão local · estágio {plan.stage} · {env.ROOT}")
    unknown = sorted(set(limits.steps) - {step.id for step in plan.steps})
    if unknown and plan.stage != "pre-commit":
        plan.notes.append(f"limits.steps do gate.json cita passo que não está neste plano: {', '.join(unknown)}")
    results, failed, stopped, over = [], False, False, False
    current = None
    for step in plan.ordered():
        if step.phase != "deps" and not stopped and not over and any(r["status"] == "falhou" for r in results
                                                        if r["phase"] == "deps"):
            stopped = True
            say("\nDependências do projeto ausentes: nenhuma outra etapa rodou. Instale-as e rode o portão de novo.")
        if stopped or over:
            results.append({"id": step.id, "phase": step.phase, "status": "não executado", "seconds": 0})
            continue
        if current != step.phase:
            current = step.phase
            say(f"\n== {planning.PHASE_TITLES[step.phase]}")
        if failed and fail_fast:
            results.append({"id": step.id, "phase": step.phase, "status": "não executado", "seconds": 0})
            continue
        absent = [missing[t] for t in step.tools if t in missing]
        if absent:
            code, output, seconds = 1, "Ferramenta indisponível: " + "; ".join(absent), 0.0
        else:
            sink, started = logs / f"{log_name(step.id)}.parcial", time.time()
            try:
                with process.deadline("do passo", limits.steps.get(step.id, limits.step)):
                    code, output, seconds = _execute(step, project, verbose, limits.jobs, sink)
            except process.Expired as error:
                over = error.limit is total
                code, seconds = process.TIMEOUT_CODE, round(time.time() - started, 1)
                output = _expired(step, error.limit, _written(sink, error.output))
            except process.Interrupted as error:
                _save_log(logs / log_name(step.id), f"$ {step.describe()}\n(cwd {step.cwd})\n\n{_written(sink)}\n"
                                                    f"Interrompido por {error}.")
                sink.unlink(missing_ok=True)
                say(f"\nPortão INTERROMPIDO por {error} em {step.id}, sem resultado · logs em {logs}")
                raise
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                # Um passo que quebra reprova sozinho; os seguintes (inclusive segurança) ainda rodam.
                code, output, seconds = 1, f"Erro ao executar o passo: {error}", 0.0
            sink.unlink(missing_ok=True)
        problem = _save_log(logs / log_name(step.id), f"$ {step.describe()}\n(cwd {step.cwd})\n\n{output}")
        if problem:
            code, output = code or 1, output.rstrip() + "\n" + problem
        ok = code == 0
        advisory = step.phase == "advisory"
        failed |= not ok and not advisory
        mark = "ok    " if ok else ("AVISO " if advisory else "FALHOU")
        say(f"  {mark} {step.id:<28} {step.label} ({seconds}s)")
        if not ok and not verbose:
            lines = output.rstrip().splitlines()
            shown = lines[-TAIL_LINES:]
            if len(lines) > TAIL_LINES:
                say(f"         … {len(lines) - TAIL_LINES} linha(s) antes; log completo em {logs}")
            for line in shown:
                say("         " + line)
        warning = [line for line in output.splitlines() if line.startswith("Aviso:")]
        for line in warning if ok else []:
            say("         " + line)
        results.append({"id": step.id, "phase": step.phase,
                        "status": "ok" if ok else ("aviso" if advisory else "falhou"), "exit": code,
                        "seconds": seconds, "origin": step.origin, "command": step.describe()[:300],
                        "tail": "" if ok else _tail(output)})
    # No fim: a instalação de dependências desta rodada pode ter reescrito os hooks.
    hooks = [f"{reason}; rode `python3 {env.tools_rel()}/verify.py hooks install`" for reason in githooks.unreached()]
    for reason in hooks:
        say(f"Aviso: {reason}")
    for note in plan.notes:
        say(f"Nota: {note}")
    for pending in plan.pending:
        say(f"Pendência: {pending}")
    failures = [r["id"] for r in results if r["status"] == "falhou"]
    warnings = [r["id"] for r in results if r["status"] == "aviso"]
    if over:
        say(f"\nPrazo total de {limits.total:g}s vencido: o resto do portão não rodou.")
    exit_code = 1 if failures else 0
    summary = (f"{len([r for r in results if r['status'] == 'ok'])} ok, {len(failures)} falha(s)"
               + (f": {', '.join(failures)}" if failures else "")
               + (f"; aviso(s): {', '.join(warnings)}" if warnings else "")
               + (f"; prazo total de {limits.total:g}s vencido" if over else ""))
    say(f"\nPortão {'APROVADO' if not exit_code else 'REPROVADO'} · {summary} · logs em {logs}")
    report = {"ts": now_iso(), "kind": "gate", "stage": plan.stage, "exit": exit_code, "summary": summary,
              "command": f"python3 {env.tools_rel()}/verify.py --stage {plan.stage}", "head": env.head(),
              "fingerprint": fingerprint(), "steps": results, "pending": plan.pending, "notes": plan.notes,
              "warnings": hooks, "queue_seconds": waited,
              "logs": str(logs), "client": os.environ.get("ROGP_GATE_CLIENT")}
    if record:
        _record(report)
    return report


def _clean(text):
    """Filtro de segredos e caminhos do motor de contexto: a evidência alimenta checkpoints versionados."""
    try:
        from context_engine.privacy import clean
    except ImportError:
        return ""
    return clean(text, root=env.ROOT)


def _record(report):
    (gate_dir() / "last.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if report["stage"] != "pre-commit":
        (gate_dir() / "last-full.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n",
                                                   encoding="utf-8")
    entry = {k: report[k] for k in ("ts", "kind", "command", "exit", "head", "client", "stage", "summary",
                                     "fingerprint")}
    failed = [s for s in report["steps"] if s["status"] == "falhou"]
    if failed:
        # O filtro vem antes do corte, que poderia partir um caminho ao meio.
        entry["tail"] = "\n".join(f"{s['id']}: {_clean(s['tail'])[-200:]}" for s in failed)[-600:]
    with (env.data_dir() / "evidence.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def last(full=True):
    path = gate_dir() / ("last-full.json" if full else "last.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
