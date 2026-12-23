"""Checkpoint a partir de evidência, frescor do handoff e aceite pelo sucessor.

O checkpoint não depende só do texto do agente: o motor grava HEAD, branch,
upstream, arquivos alterados, impressão digital do diff, comandos de teste e
build observados pelos hooks, medição de contexto e IDs de sessão. O sucessor
recebe o checkpoint só depois da verificação de frescor contra o HEAD atual.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time

from .paths import ROOT, config, data_dir, git, is_git, rel, state_dir, walk_files

TEST = re.compile(r"(\bpytest\b|\bunittest\b|\b(npm|pnpm|yarn|bun)\s+(run\s+)?test|\bgo\s+test\b|\bcargo\s+test\b|"
                  r"\bmake\s+(test|check)\b|\brspec\b|\bphpunit\b|\bjest\b|\bvitest\b|\bmvn\s+(test|verify)\b|"
                  r"\bgradle\w*\s+test\b|\bctest\b|\btox\b|\bnox\b|\bdeno\s+test\b|\bmix\s+test\b|playwright\s+test)")
BUILD = re.compile(r"(\b(npm|pnpm|yarn|bun)\s+(run\s+)?(build|lint|typecheck|check)\b|\bcargo\s+(build|clippy|check)\b|"
                   r"\bgo\s+(build|vet)\b|\bmake\b|\btsc\b|\beslint\b|\bruff\b|\bmypy\b|\bflake8\b|\bshellcheck\b|"
                   r"setup_project\.py\b.*--check|\bprofile\.py\s+check\b)")
FIELDS = ("Etapa e resultado", "Artefato", "Verificação", "Bloqueio", "Próxima ação", "Contexto")
SKIP_STATE = re.compile(r"(TEMPLATE|MODELO|README)", re.I)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log_path():
    return data_dir() / "evidence.jsonl"


# Programas que só leem, escrevem ou mostram texto: citar `pytest` neles não executa nada.
PASSIVE = {"cat", "echo", "printf", "tee", "git", "grep", "egrep", "fgrep", "rg", "sed", "awk", "head", "tail",
           "less", "more", "ls", "cp", "mv", "rm", "mkdir", "touch", "true", ":", "export", "cd", "wc", "sort",
           "diff", "find", "which", "type", "man", "jq", "orca", "gh"}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SEGMENT = re.compile(r"(\|\||&&|[;|&\n()])")
PIPEFAIL = re.compile(r"pipefail|PIPESTATUS")
# Sinais de falha na saída de um comando de teste/build cujo código de saída o pipe escondeu.
FAILURE = re.compile(r"\b[1-9]\d* (failed|failing|errors?)\b|\bFAILED\b|\bFAIL\b|ERR!|ELIFECYCLE|"
                     r"Command failed|exit(ed with)? code [1-9]|error TS\d+|Traceback \(most recent")
PREFIX = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+|(?:sudo|env|time|nice|command|exec)\s+|timeout\s+\S+\s+)+")


def _strip_heredocs(command: str):
    """Remove o corpo dos heredocs: o texto que um comando grava não é o que ele executa."""
    lines, kept, ending = command.split("\n"), [], []
    for line in lines:
        if ending:
            if line.strip() == ending[0]:
                ending.pop(0)
            continue
        kept.append(line)
        ending += [match.group(2) for match in HEREDOC.finditer(line)]
    return "\n".join(kept)


def _mask_quoted_separators(command: str):
    """Separadores dentro de aspas pertencem ao argumento, não dividem o comando."""
    out, quote = [], None
    for char in command:
        if quote:
            if char == quote:
                quote = None
            elif char in ";|&()":
                char = " "
        elif char in "'\"":
            quote = char
        out.append(char)
    return "".join(out)


# `sh -c '...'`: o script entre aspas é o que roda; vira um subshell para ser analisado.
SHELL_C = re.compile(r"""(?<![\w-])(?:sh|bash|zsh|dash)\s+-[a-z]*c[a-z]*\s+(?:'([^']*)'|"((?:[^"\\]|\\.)*)")""")
# Texto entre aspas é argumento (código de `python3 -c`, `node -e`, mensagem, nome de arquivo), não executor.
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\\\]|\\\\.)*\"")


def analyze_command(command: str):
    """(tipo, piped): teste ou build só quando um segmento de fato executa a ferramenta;
    piped quando a saída desse segmento segue por `|`, que devolve o código do último comando."""
    kinds, piped = set(), False
    # Redirecionamentos como 2>&1 e &> não separam comandos.
    unwrapped = SHELL_C.sub(lambda m: " ( " + (m.group(1) if m.group(1) is not None else m.group(2)) + " ) ",
                            _strip_heredocs(command))
    unredirected = re.sub(r"\d*[<>]&(\d+|-)?|&>>?", " ", _mask_quoted_separators(unwrapped))
    parts = SEGMENT.split(unredirected)
    for position in range(0, len(parts), 2):
        segment = PREFIX.sub("", QUOTED.sub("''", parts[position]).strip())
        if not segment or segment.split()[0].rsplit("/", 1)[-1] in PASSIVE:
            continue
        kind = "test" if TEST.search(segment) else "build" if BUILD.search(segment) else None
        if kind:
            kinds.add(kind)
            piped = piped or (position + 1 < len(parts) and parts[position + 1] == "|")
    return ("test" if "test" in kinds else "build" if kinds else None), piped


def classify_command(command: str):
    return analyze_command(command)[0]


def tail_lines(text, size=8000):
    """Fim de uma saída longa, a partir de uma palavra inteira."""
    if len(text) <= size:
        return text
    return re.sub(r"^\S*", "", text[-size:], count=1)


def record_command(command, exit_code, client=None, output_tail=None, session=None):
    """Registra comando de teste/build observado por um hook (outros comandos são ignorados)."""
    kind, piped = analyze_command(command or "")
    if not kind:
        return None
    from .privacy import clean
    command = clean(command)
    # Filtra antes de cortar: um corte no meio do caminho deixaria o resto dele irreconhecível para o filtro.
    output_tail = clean(tail_lines(output_tail)) if output_tail else output_tail
    entry = {"ts": now_iso(), "kind": kind, "command": command.strip()[:400], "exit": exit_code,
             "head": head(), "client": client, "session": session}
    if piped and not PIPEFAIL.search(command) and not exit_code:
        # Sem pipefail, o 0 é do último comando do pipe (tail, tee...), não do teste ou build.
        entry["exit_reported"] = exit_code
        entry["exit"] = 1 if FAILURE.search(output_tail or "") else None
    if output_tail:
        entry["tail"] = output_tail[-600:]
    with _log_path().open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def commands(since=None, limit=8):
    path = _log_path()
    if not path.is_file():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if since and entry.get("ts", "") < since:
            continue
        entries.append(entry)
    return entries[-limit:]


def head():
    result = git("rev-parse", "HEAD")
    return result.stdout.strip() if result.returncode == 0 else None


def ignored_specs():
    """Checkpoints publicados e bytecode não contam como alteração do trabalho."""
    specs = [":(exclude,glob)**/__pycache__/**"]
    folder = state_dir()
    if folder.is_relative_to(ROOT):
        specs.append(f":(exclude,glob){rel(folder)}/*.md")
    return specs


def folder_fingerprint():
    """Sem Git: hash do conteúdo dos arquivos do projeto, fora state/*.md, bytecode e o cache do motor."""
    folder = state_dir()
    state = rel(folder) + "/" if folder.is_relative_to(ROOT) else None
    # Reaproveita o hash de arquivo com mesmo tamanho e mtime: os hooks chamam isto a cada turno.
    memo_path = data_dir() / "folder-digests.json"
    try:
        memo = json.loads(memo_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        memo = {}
    fresh, digest = {}, hashlib.sha256()
    for name in walk_files():
        if state and name.startswith(state) and "/" not in name[len(state):] and name.endswith(".md"):
            continue
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            continue
        try:
            info = path.stat()
            known = memo.get(name)
            if known and known[:2] == [info.st_size, info.st_mtime_ns]:
                content = known[2]
            else:
                content = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        fresh[name] = [info.st_size, info.st_mtime_ns, content]
        digest.update(f"{name}\0{content}\n".encode())
    if fresh != memo:
        memo_path.write_text(json.dumps(fresh), encoding="utf-8")
    return digest.hexdigest()[:16]


def worktree_fingerprint():
    if not is_git():
        return folder_fingerprint()
    diff = git("diff", "HEAD", "--binary", "--", ".", *ignored_specs()).stdout
    untracked = git("ls-files", "--others", "--exclude-standard", "--", ".", *ignored_specs()).stdout
    return hashlib.sha256((diff + "\0" + untracked).encode()).hexdigest()[:16]


def git_state():
    if not is_git():
        return {"git": False, "fingerprint": folder_fingerprint()}
    branch = git("branch", "--show-current").stdout.strip() or "(detached)"
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    state = {"git": True, "branch": branch, "head": head(),
             "head_subject": git("log", "-1", "--format=%s").stdout.strip()}
    if upstream.returncode == 0:
        counts = git("rev-list", "--left-right", "--count", "HEAD...@{upstream}").stdout.split()
        if len(counts) == 2:
            state["upstream"] = {"ref": upstream.stdout.strip(), "ahead": int(counts[0]), "behind": int(counts[1])}
    status = [line for line in git("status", "--porcelain=v1").stdout.splitlines() if line.strip()]
    state["dirty"] = status[:40]
    state["dirty_count"] = len(status)
    state["diffstat"] = git("diff", "HEAD", "--shortstat").stdout.strip()
    state["fingerprint"] = worktree_fingerprint()
    state["recent_commits"] = git("log", "-5", "--format=%h %s").stdout.splitlines()
    return state


def session_ids(client=None, session=None):
    ids = {"client": client, "session": session}
    for key in ("ORCA_AGENT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        if os.environ.get(key):
            ids[key.lower()] = os.environ[key]
    return {k: v for k, v in ids.items() if v}


def collect(reason, client=None, session=None, transcript=None):
    from . import meter
    previous = latest_auto()
    since = previous.get("evidence", {}).get("created_at") if previous else None
    evidence = {"schema": 1, "created_at": now_iso(), "reason": reason, **git_state(),
                "commands": commands(since=None, limit=8), "commands_since_previous": len(commands(since, 1000)) if since else None,
                "session": session_ids(client, session)}
    try:
        evidence["meter"] = {k: v for k, v in meter.measure(client, transcript, session).items()
                             if k in ("client", "tokens", "window", "action", "percent_of_limit")}
    except (OSError, ValueError):
        evidence["meter"] = None
    return evidence


# ------------------------------------------------------------------ checkpoints automáticos
def auto_dir():
    path = data_dir() / "checkpoints"
    path.mkdir(exist_ok=True)
    return path


def latest_auto():
    pointer = auto_dir() / "latest.json"
    if pointer.is_file():
        try:
            return json.loads(pointer.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
    return None


def write_auto(reason, narrative=None, client=None, session=None, transcript=None, min_interval=0):
    """Checkpoint automático fora do Git, chamado pelos hooks (PreCompact, Stop, limiar)."""
    previous = latest_auto()
    evidence = collect(reason, client, session, transcript)
    if previous and min_interval:
        old = previous.get("evidence", {})
        same = old.get("head") == evidence.get("head") and old.get("fingerprint") == evidence.get("fingerprint")
        age = time.time() - previous.get("epoch", 0)
        if same and age < min_interval and not narrative:
            return previous
    inherited = (previous or {}).get("narrative", {})
    record = {"id": f"auto-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{reason}",
              "epoch": time.time(), "evidence": evidence,
              "narrative": {**inherited, **(narrative or {})}}
    from .privacy import clean
    record["evidence"], record["narrative"] = clean(record["evidence"]), clean(record["narrative"])
    target = auto_dir() / f"{record['id']}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (auto_dir() / f"{record['id']}.md").write_text(render(record), encoding="utf-8")
    (auto_dir() / "latest.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Retém os 60 mais recentes; o histórico durável é o checkpoint publicado em state/.
    for old in sorted(auto_dir().glob("auto-*.json"))[:-60]:
        old.unlink(missing_ok=True)
        old.with_suffix(".md").unlink(missing_ok=True)
    return record


def render(record, title=None):
    # O checkpoint publicado vai para o Git: sem segredos e sem caminhos da máquina.
    from .privacy import clean
    narrative = clean(record.get("narrative", {}))
    evidence = clean(record.get("evidence", {}))
    lines = [f"# {title or record['id']}", ""]
    meter = evidence.get("meter") or {}
    usage = f"{meter.get('tokens')} tokens · {meter.get('action')} ({meter.get('client')})" if meter.get("tokens") is not None else "medição indisponível"
    values = {
        "Etapa e resultado": narrative.get("step") or "não informado pelo agente (checkpoint automático)",
        "Artefato": narrative.get("artifact") or "sem artefato",
        "Verificação": narrative.get("verification") or _last_proof(evidence) or "nenhuma verificação registrada",
        "Bloqueio": narrative.get("blocker") or "nenhum registrado",
        "Próxima ação": narrative.get("next") or "não informada; confirme com o dono da frente",
        "Contexto": usage,
    }
    for field in FIELDS:
        lines += [f"**{field}** {values[field]}", ""]
    for key, label in (("source_thread", "Sessão de origem"), ("source_turn", "Turno de origem")):
        if narrative.get(key):
            lines += [f"**{label}** {narrative[key]}", ""]
    if narrative.get("profile"):
        lines += [f"**Perfil** {narrative['profile']}", ""]
    lines += ["## Evidência", "", "```json", json.dumps(evidence, ensure_ascii=False, indent=1), "```", ""]
    return "\n".join(lines)


def _last_proof(evidence):
    for entry in reversed(evidence.get("commands") or []):
        if entry.get("exit") is None:
            status = "terminou com código de saída desconhecido (pipe sem pipefail)"
        else:
            status = "passou" if entry.get("exit") == 0 else f"falhou (código {entry.get('exit')})"
        return f"`{entry['command']}` {status} em {entry['ts']} no commit {str(entry.get('head'))[:10]}"
    return None


def publish(checkpoint_id, narrative, client=None, session=None):
    """Checkpoint canônico em state/<id>.md: texto do agente + evidência coletada."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", checkpoint_id):
        raise ValueError("Use um ID com letras minúsculas, números, hífen ou sublinhado.")
    for key in ("step", "verification", "next"):
        if not (narrative.get(key) or "").strip():
            raise ValueError(f"Informe --{key} no checkpoint publicado.")
    record = write_auto("publish", narrative, client, session)
    target = state_dir() / f"{checkpoint_id}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as out:
        out.write(render(record, checkpoint_id))
    return {"checkpoint": rel(target), "auto": record["id"], "head": record["evidence"].get("head")}


# ------------------------------------------------------------------ leitura e frescor
def parse_checkpoint(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    fields = dict(re.findall(r"^\*\*([^*]+)\*\* ([^\n]+)$", text, re.M))
    evidence = None
    match = re.search(r"## Evid[eê]ncia\s+```json\n(.*?)\n```", text, re.S)
    if match:
        try:
            evidence = json.loads(match.group(1))
        except json.JSONDecodeError:
            evidence = None
    return {"path": path, "text": text, "fields": fields, "evidence": evidence}


def _utc(stamp):
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def recorded_at(path: Path):
    """Data do checkpoint pelo conteúdo: evidência registrada, depois o commit que o versionou.

    O mtime só entra quando não há nenhuma das duas: num clone novo todos os arquivos têm
    o mesmo mtime arbitrário, e a ordem por ele não diz qual checkpoint é o ativo.
    """
    stamp = _utc((parse_checkpoint(path)["evidence"] or {}).get("created_at"))
    if not stamp and is_git():
        stamp = _utc(git("log", "-1", "--format=%cI", "--", str(path)).stdout.strip())
    return stamp or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _order(path: Path):
    # Empate: o publicado vence o automático gravado no mesmo instante; depois, o nome.
    return recorded_at(path), path.parent == state_dir(), path.name


def candidates():
    found = []
    folder = state_dir()
    if folder.is_dir():
        found += [p for p in folder.glob("*.md") if not SKIP_STATE.search(p.name)]
    found += list(auto_dir().glob("auto-*.md"))
    return sorted(found, key=_order)


def state_pointer():
    """Checkpoint publicado que o STATE.md declara ativo (primeiro link para state/<id>.md existente)."""
    folder = state_dir()
    if not folder.is_dir():
        return None
    entry = folder.parent / "STATE.md"
    if not entry.is_file():
        return None
    for name in re.findall(r"state/([A-Za-z0-9][A-Za-z0-9_-]*)\.md", entry.read_text(encoding="utf-8", errors="replace")):
        path = folder / f"{name}.md"
        if path.is_file() and not SKIP_STATE.search(path.name):
            return path
    return None


def resolve(reference=None):
    if reference:
        for path in (Path(reference), ROOT / reference, state_dir() / f"{reference}.md",
                     auto_dir() / f"{reference}.md"):
            if path.is_file():
                return path
        raise ValueError(f"Checkpoint não encontrado: {reference}")
    found = candidates()
    if not found:
        raise ValueError("Nenhum checkpoint em state/ nem automático. Rode `rogp_context.py checkpoint`.")
    pointed = state_pointer()
    if pointed:
        # O ponteiro escolhe entre os publicados; um automático posterior a ele continua
        # sendo o estado vivo deste worktree.
        later = [p for p in found if p.parent != state_dir() and _order(p) > _order(pointed)]
        return later[-1] if later else pointed
    return found[-1]


def freshness(path: Path):
    checkpoint = parse_checkpoint(path)
    evidence = checkpoint["evidence"] or {}
    report = {"checkpoint": rel(path), "has_evidence": bool(checkpoint["evidence"])}
    commit, created = evidence.get("head"), evidence.get("created_at")
    if not commit and is_git():
        logged = git("log", "-1", "--format=%H %cI", "--", rel(path)).stdout.split()
        if logged:
            commit, created = logged[0], logged[1]
    if not created:
        created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(created.replace("Z", "+00:00"))).total_seconds() / 3600
    except ValueError:
        age = None
    current = head()
    report.update(checkpoint_commit=commit, head=current, created_at=created,
                  age_hours=round(age, 1) if age is not None else None)
    if not is_git():
        # Sem Git: frescor pela impressão digital do conteúdo e pela idade, com os mesmos status.
        recorded = evidence.get("fingerprint")
        if not recorded:
            report.update(status="sem_evidencia", detail="pasta sem Git e checkpoint sem impressão digital dos arquivos")
        elif recorded == folder_fingerprint():
            report["status"] = "fresco"
        else:
            report.update(status="atualizavel", detail="arquivos do projeto mudaram depois do checkpoint (pasta sem Git)")
        return _age(report, age)
    if not current:
        report["status"] = "sem_git"
        return report
    if not commit:
        report.update(status="sem_evidencia", detail="checkpoint sem commit registrado nem histórico Git")
        return report
    if git("cat-file", "-e", f"{commit}^{{commit}}").returncode:
        report.update(status="estranho", detail="o commit do checkpoint não existe neste repositório")
        return report
    descends = commit != current and git("merge-base", "--is-ancestor", commit, current).returncode == 0
    # Commits que só versionam checkpoints publicados (state/*.md) não mudam o trabalho:
    # o checkpoint continua valendo como se o HEAD fosse o commit registrado.
    work_changed = git("diff", "--name-only", commit, current, "--", ".", *ignored_specs()).stdout.splitlines() if descends else []
    if commit == current or (descends and not work_changed):
        same = evidence.get("fingerprint") in (None, worktree_fingerprint()) if checkpoint["evidence"] else True
        report["status"] = "fresco" if same else "atualizavel"
        if commit != current:
            report["state_only_commits"] = len(git("rev-list", f"{commit}..{current}").stdout.split())
        if not same:
            report["changed_after"] = [line[3:] for line in git("status", "--porcelain=v1", "--", ".", *ignored_specs()).stdout.splitlines()][:30]
            report["detail"] = "alterações locais diferentes das registradas"
    elif descends:
        report["status"] = "atualizavel"
        report["commits_after"] = git("log", "--format=%h %s", f"{commit}..{current}").stdout.splitlines()[:20]
        report["changed_after"] = work_changed[:40]
        report["detail"] = f"{len(report['commits_after'])} commit(s) depois do checkpoint"
    else:
        report.update(status="divergente", detail="o HEAD atual não descende do commit do checkpoint (rebase, outra branch ou reset)")
    return _age(report, age)


def _age(report, age):
    limit = float(config()["stale_hours"])
    if age is not None and age > limit and report["status"] != "fresco":
        report["status"] = "velho"
        report["detail"] = (report.get("detail", "") + f"; {age:.0f} h desde o registro (limite {limit:.0f} h)").strip("; ")
    return report


def handoff_packet(reference=None, accept_stale=False, task=None, goal=None, budget_tokens=None):
    path = resolve(reference)
    report = freshness(path)
    status = report["status"]
    if status in ("velho", "divergente", "estranho") and not accept_stale:
        raise HandoffRefused(report)
    checkpoint = parse_checkpoint(path)
    parts = [f"# Handoff · {report['checkpoint']}", "",
             f"Frescor: **{status}** · commit do checkpoint {str(report.get('checkpoint_commit'))[:10]} · "
             f"HEAD {str(report.get('head'))[:10]} · idade {report.get('age_hours')} h"]
    if report.get("detail"):
        parts.append(f"Detalhe: {report['detail']}")
    refreshed = None
    if status in ("atualizavel", "sem_evidencia", "velho", "divergente"):
        refreshed = write_auto("handoff-refresh")
        parts += ["", "## Estado atual (evidência regenerada agora)", "",
                  f"- Branch {refreshed['evidence'].get('branch')} · HEAD {str(refreshed['evidence'].get('head'))[:10]} "
                  f"{refreshed['evidence'].get('head_subject', '')}",
                  f"- Alterações locais: {refreshed['evidence'].get('dirty_count', 0)} · {refreshed['evidence'].get('diffstat') or 'sem diff'}"]
        for line in report.get("commits_after", [])[:10]:
            parts.append(f"- Commit posterior: {line}")
        if report.get("changed_after"):
            parts.append("- Arquivos mudados depois: " + ", ".join(report["changed_after"][:20]))
        proof = _last_proof(refreshed["evidence"])
        if proof:
            parts.append(f"- Última prova observada: {proof}")
        parts.append("- A próxima ação abaixo foi escrita antes dessas mudanças: confirme-a antes de executar.")
    parts += ["", "## Checkpoint", "", re.sub(r"## Evid[eê]ncia\s+```json\n.*?\n```", "", checkpoint["text"], flags=re.S).strip()]
    tools = "python3 " + rel(Path(__file__).resolve().parents[1] / "rogp_context.py")
    parts += ["", "## Validação do sucessor", "",
              "Antes de agir, confirme que entendeu a última prova e a próxima ação:",
              f"`{tools} handoff accept {path.stem} --last-proof \"<última prova>\" --next \"<próxima ação>\"`"]
    if task:
        from . import pack
        parts += ["", pack.build(task, goal or checkpoint["fields"].get("Próxima ação", ""), budget_tokens,
                                 include_checkpoint=False)["text"]]
    return {"text": "\n".join(parts) + "\n", "freshness": report,
            "refreshed": refreshed["id"] if refreshed else None}


class HandoffRefused(Exception):
    def __init__(self, report):
        super().__init__(report.get("detail") or report["status"])
        self.report = report


def _tokens(text):
    from .store import keywords
    return set(keywords(text or ""))


def overlap(answer, expected):
    expected_words = _tokens(expected)
    if not expected_words:
        return 0.0
    return len(_tokens(answer) & expected_words) / len(expected_words)


def accept(reference, last_proof, next_action, threshold=0.5):
    path = resolve(reference)
    checkpoint = parse_checkpoint(path)
    fields = checkpoint["fields"]
    proof_sources = [fields.get("Verificação", "")]
    if checkpoint["evidence"]:
        proof_sources.append(_last_proof(checkpoint["evidence"]) or "")
    proof_score = max(overlap(last_proof, source) for source in proof_sources)
    next_score = overlap(next_action, fields.get("Próxima ação", ""))
    ok = proof_score >= threshold and next_score >= threshold
    receipt = {"checkpoint": rel(path), "accepted": ok, "proof_score": round(proof_score, 2),
               "next_score": round(next_score, 2), "threshold": threshold, "at": now_iso(),
               "session": session_ids()}
    if ok:
        folder = data_dir() / "handoffs"
        folder.mkdir(exist_ok=True)
        (folder / f"{path.stem}.accepted.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    else:
        receipt["expected"] = {"Verificação": fields.get("Verificação"), "Próxima ação": fields.get("Próxima ação")}
    return receipt


def survival_summary(max_chars=3000):
    """O que precisa sobreviver à compactação: objetivo, prova, mudanças e próxima ação."""
    record = latest_auto()
    path = None
    try:
        path = resolve()
    except ValueError:
        pass
    lines = ["Preserve no resumo da compactação, literalmente quando possível:"]
    if path:
        fields = parse_checkpoint(path)["fields"]
        lines.append(f"- Checkpoint ativo: {rel(path)}")
        for field in ("Etapa e resultado", "Verificação", "Bloqueio", "Próxima ação"):
            if fields.get(field):
                lines.append(f"- {field}: {fields[field]}")
    if record:
        evidence = record["evidence"]
        lines.append(f"- Branch {evidence.get('branch')} · HEAD {str(evidence.get('head'))[:10]} · "
                     f"{evidence.get('dirty_count', 0)} arquivo(s) alterado(s): {', '.join(entry[3:] for entry in evidence.get('dirty', [])[:12])}")
        proof = _last_proof(evidence)
        if proof:
            lines.append(f"- Última prova observada: {proof}")
    lines += ["- Decisões tomadas nesta sessão, com o arquivo onde foram registradas.",
              "- Erros ainda abertos e o comando exato que os reproduz.",
              "- Descarte saídas de ferramentas já resumidas; mantenha caminhos de arquivo e IDs."]
    text = "\n".join(lines)
    return text[:max_chars]
