"""Consolidação ("dream"): relê sessões, checkpoints, git log, notas e evidências e
propõe lições, termos de glossário e correções do hub como diff revisável.

Nunca grava no canônico sozinho. A saída fica em `<git-path>/rogp-context/dream/<id>/`:
`PROPOSAL.md` (leitura humana, com fontes), `changes.patch` (aplicável com
`dream apply <id>`, inclusive numa branch nova para PR) e `hub-proposal.json`
(formato de proposta aceito por `profile.py proposal` no rogp-profiles).

Etapas, inspiradas em memória de agentes (CoALA, Generative Agents, LangMem,
sleep-time compute): coletar → extrair candidatos → deduplicar entre si →
deduplicar contra o canônico pelo índice → detectar conflito → pontuar por
frequência com decaimento exponencial (meia-vida configurável) → propor.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import unicodedata

from . import catalog as catalog_mod
from . import memory, transcripts
from .evidence import head, now_iso
from .paths import ROOT, SUPPORT, data_dir, git, rel
from .store import Index, keywords

HALF_LIFE_DAYS = 14
CORRECTION = re.compile(
    r"(^|[.!?\n]\s*)(n[ãa]o\s+(fa[çc]a|use|mude|crie|grave|coloque|invente|precisa)|errado|est[áa] errad|na verdade|"
    r"corrig|pare de|sempre\s|nunca\s|prefiro|prefira|lembre|evite|o certo [ée]|em vez de|"
    r"don'?t\s|never\s|always\s|actually[, ]|instead of|stop\s)", re.I)
COMMON_ACRONYMS = set("""ADR PR CI CD API URL JSON HTTP HTTPS MCP SQL CSS HTML PDF CLI VPS SSH DNS UI UX ID IDS OK TODO README
AGENTS CLAUDE GEMINI STATE MAP CONTEXT GLOSSARY BR PT EN USA UTF RAG LLM AI IA BM25 RRF YAML TOML JS TS GIT PNG JPG MP4 SVG""".split())
NEGATION = re.compile(r"\b(n[ãa]o|nunca|jamais|never|not|don'?t|sem)\b", re.I)


def _folder():
    path = data_dir() / "dream"
    path.mkdir(exist_ok=True)
    return path


def _state():
    path = _folder() / "state.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def _age_days(ts):
    try:
        when = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - when).total_seconds() / 86400)


def _decay(ts):
    return 0.5 ** (_age_days(ts) / HALF_LIFE_DAYS)


def _first_sentence(text, limit=90):
    sentence = re.split(r"(?<=[.!?])\s|\n", text.strip(), maxsplit=1)[0]
    return sentence[:limit].rstrip() + ("…" if len(sentence) > limit else "")


def _slug(text):
    words = keywords(text)[:6]
    plain = unicodedata.normalize("NFKD", "-".join(words).lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9-]", "", plain)[:60] or "licao"


def _jaccard(a, b):
    sa, sb = set(keywords(a)), set(keywords(b))
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


# ---------------------------------------------------------------- coleta
def collect(since: float):
    records = []
    for message in transcripts.user_messages(since):
        records.append({"origin": f"{message['client']}:{str(message['session'])[:12]}", "ts": message["ts"],
                        "text": memory.redact(message["text"]), "type": "user"})
    for note in memory.read_jsonl("notes.jsonl"):
        if _age_days(note["ts"]) * 86400 <= time.time() - since + 1:
            records.append({"origin": "nota", "ts": note["ts"], "text": note["text"], "type": "note",
                            "kind": note.get("kind")})
    log = git("log", f"--since=@{int(since)}", "--format=%h%x1f%cI%x1f%s%x1f%b%x1e").stdout
    for entry in log.split("\x1e"):
        parts = entry.strip().split("\x1f")
        if len(parts) >= 3:
            records.append({"origin": f"commit {parts[0]}", "ts": parts[1], "text": (parts[2] + "\n" + (parts[3] if len(parts) > 3 else "")).strip(),
                            "type": "commit"})
    from .evidence import candidates as checkpoint_files, parse_checkpoint
    for path in checkpoint_files():
        if path.stat().st_mtime < since:
            continue
        fields = parse_checkpoint(path)["fields"]
        text = "\n".join(f"{k}: {v}" for k, v in fields.items() if k in ("Etapa e resultado", "Bloqueio", "Próxima ação"))
        records.append({"origin": f"checkpoint {path.name}", "ts": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                        "text": text, "type": "checkpoint"})
    return records


# ---------------------------------------------------------------- candidatos
def lesson_candidates(records, inbox):
    found = []
    for record in records:
        if record["type"] == "note" and record.get("kind") in ("lesson", "preference", "decision", "procedure"):
            found.append({"text": record["text"], "sources": [record], "explicit": True, "target": "knowledge"})
        elif record["type"] == "user" and CORRECTION.search(record["text"]) and len(record["text"]) < 1200:
            found.append({"text": record["text"], "sources": [record], "explicit": False, "target": "knowledge"})
    for item in inbox:
        if item["target"] in ("knowledge", "procedure"):
            found.append({"text": item["text"], "sources": [{"origin": "inbox", "ts": item["ts"], "text": item["text"]}],
                          "explicit": True, "target": item["target"]})
    return found


def glossary_text():
    texts = []
    for name in ("GLOSSARY.md", "docs/GLOSSARY.md", "GLOSSARIO.md"):
        path = catalog_mod.locate(name)
        if path is not None and path.is_file():
            texts.append(path.read_text(encoding="utf-8"))
    return "\n".join(texts)


def glossary_path():
    for name in ("GLOSSARY.md", "docs/GLOSSARY.md", "GLOSSARIO.md"):
        path = catalog_mod.locate(name)
        if path is not None and path.is_file():
            return path
    return SUPPORT / "GLOSSARY.md"


TERM = re.compile(r"`([^`\n/\\=(){}<>$]{3,40})`|\b([A-Z][a-z]+(?:[A-Z][a-z0-9]+)+)\b|\b([A-Z]{2,6}[0-9]{0,2})\b")


def term_candidates(records, inbox, min_sources=3):
    known = glossary_text().lower()
    seen = {}
    for record in records:
        for match in TERM.finditer(record["text"]):
            term = next(g for g in match.groups() if g).strip()
            if term.upper() in COMMON_ACRONYMS or term.lower() in known or len(term.split()) > 4:
                continue
            if re.fullmatch(r"[\d.\-_ ]+|[a-f0-9]{7,40}|--?\w.*|\w+\.(py|md|json|sh|js|ts)", term):
                continue
            entry = seen.setdefault(term, {"term": term, "sources": [], "origins": set(), "types": set()})
            if record["origin"] not in entry["origins"]:
                sentence = next((s for s in re.split(r"(?<=[.!?])\s+|\n", record["text"]) if term in s), record["text"])
                entry["sources"].append({**record, "text": sentence.strip()[:300]})
                entry["origins"].add(record["origin"])
                entry["types"].add(record["type"])
    out = []
    for entry in seen.values():
        human = entry["types"] & {"user", "checkpoint", "note"}
        if len(entry["origins"]) >= min_sources and human:
            out.append({"term": entry["term"], "sources": entry["sources"], "explicit": False})
    for item in inbox:
        if item["target"] == "glossary":
            term, _, definition = item["text"].partition(":")
            if term.strip() and term.strip().lower() not in known:
                out.append({"term": term.strip(), "definition": definition.strip(),
                            "sources": [{"origin": "inbox", "ts": item["ts"], "text": item["text"]}], "explicit": True})
    return out


def merge_similar(items, threshold=0.6):
    merged = []
    for item in items:
        for group in merged:
            if _jaccard(group["text"], item["text"]) >= threshold:
                group["sources"] += item["sources"]
                group["explicit"] = group["explicit"] or item["explicit"]
                break
        else:
            merged.append(dict(item))
    return merged


def against_canonical(items, index):
    """Duplicado se o canônico já cobre o candidato; conflito se cobre com polaridade oposta."""
    kept, duplicates, conflicts = [], [], []
    for item in items:
        found = index.search(item["text"][:500], k=3, layers=["semantic", "procedural"], refresh=False)
        verdict = None
        words = set(keywords(item["text"]))
        for hit in found["results"]:
            covered = len(words & set(keywords(hit["text"]))) / len(words) if words else 0
            if covered >= 0.75:
                verdict = ("duplicate", hit["ref"], covered)
                break
            # Polaridade comparada frase a frase: um "não" em outra frase do trecho não é conflito.
            for sentence in re.split(r"(?<=[.!?;:])\s+|\n+", hit["text"]):
                overlap = len(words & set(keywords(sentence))) / len(words) if words else 0
                if overlap >= 0.5 and bool(NEGATION.search(item["text"])) != bool(NEGATION.search(sentence)):
                    verdict = ("conflict", hit["ref"], overlap)
                    break
            if verdict:
                break
        if verdict and verdict[0] == "duplicate":
            duplicates.append({**item, "existing": verdict[1], "coverage": round(verdict[2], 2)})
        elif verdict:
            conflicts.append({**item, "existing": verdict[1], "coverage": round(verdict[2], 2)})
            kept.append({**item, "conflict_with": verdict[1]})
        else:
            kept.append(item)
    return kept, duplicates, conflicts


def score(item):
    return round(sum(_decay(s.get("ts")) for s in item["sources"]), 2)


def stale_knowledge(records, days=90):
    folder = catalog_mod.locate("knowledge")
    if folder is None or not folder.is_dir():
        return []
    recent = " ".join(r["text"].lower() for r in records)
    out = []
    for path in sorted(folder.glob("*.md")):
        if "TEMPLATE" in path.name or "MODELO" in path.name:
            continue
        last = git("log", "-1", "--format=%cI", "--", rel(path)).stdout.strip()
        if last and _age_days(last) > days:
            title = catalog_mod.first_heading(path).lower()
            if path.stem.lower() not in recent and (not title or title not in recent):
                out.append({"path": rel(path), "last_change": last})
    return out


# ---------------------------------------------------------------- proposta
def _lesson_file(item, index):
    first = item["text"].strip()
    today = datetime.now(timezone.utc).date()
    procedure = index.search(first[:300], k=1, layers=["procedural"], refresh=False)["results"]
    sources = "; ".join(sorted({s["origin"] for s in item["sources"]}))
    lines = [
        f"# Lição: {_first_sentence(first)}", "",
        f"- Observação: {first}",
        f"- Fonte: {sources}",
        f"- Data: {today.isoformat()}",
        "- Escopo: este projeto; ampliar só com outra ocorrência confirmada",
        "- Evidência: " + " | ".join(f"{s['origin']} ({str(s.get('ts', ''))[:10]}): {s['text'][:160]}" for s in item["sources"][:4]),
        "- Contraexemplo: registrar na revisão, se houver",
        f"- Procedimento afetado: {procedure[0]['ref'] if procedure else 'nenhum identificado pelo índice'}",
        f"- Revisitar em: {(today + timedelta(days=90)).isoformat()}",
    ]
    if item.get("conflict_with"):
        lines.append(f"- Conflito a resolver: contradiz {item['conflict_with']}")
    return "\n".join(lines) + "\n"


def _diff(path: Path, old: str, new: str):
    name = rel(path)
    a = f"a/{name}" if old is not None else "/dev/null"
    return "".join(difflib.unified_diff((old or "").splitlines(True), new.splitlines(True), a, f"b/{name}"))


def run(since_days=None, min_sources=3, threshold=0.5, write=True):
    state = _state()
    if since_days is not None:
        since = time.time() - since_days * 86400
    else:
        since = state.get("last_run") or time.time() - 14 * 86400
    index = Index()
    index.refresh()
    records = collect(since)
    inbox = memory.read_jsonl("inbox.jsonl")
    lessons = merge_similar(lesson_candidates(records, inbox))
    lessons, duplicates, conflicts = against_canonical(lessons, index)
    lessons = [item for item in lessons if item["explicit"] or score(item) >= threshold or len(item["sources"]) >= 2]
    terms = term_candidates(records, inbox, min_sources)
    hub_items = [r for r in records if r.get("kind") == "hub"] + [
        {"origin": "inbox", "ts": i["ts"], "text": i["text"]} for i in inbox if i["target"] == "hub"]
    stale = stale_knowledge(records)
    proposal_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    patches = []
    knowledge = catalog_mod.locate("knowledge") or SUPPORT / "knowledge"
    lesson_paths = []
    for item in lessons:
        path = knowledge / f"LICAO-{proposal_id[:8]}-{_slug(item['text'])}.md"
        while path in lesson_paths:
            path = path.with_name(path.stem + "-b.md")
        lesson_paths.append(path)
        item["file"] = rel(path)
        item["score"] = score(item)
        patches.append(_diff(path, None, _lesson_file(item, index)))
    if terms:
        gpath = glossary_path()
        old = gpath.read_text(encoding="utf-8") if gpath.is_file() else ""
        rows = ["", f"## Termos propostos pela consolidação {proposal_id[:8]} (revisar antes do merge)", "",
                "| Termo | Definição proposta | Exemplo real e fonte |", "|---|---|---|"]
        for term in terms:
            example = term["sources"][0]
            definition = term.get("definition") or "definir na revisão (ver exemplo)"
            rows.append(f"| {term['term']} | {definition} | {example['text'][:160].replace('|', '/')} ({example['origin']}) |")
        new = old.rstrip("\n") + "\n" + "\n".join(rows) + "\n"
        patches.append(_diff(gpath, old if gpath.is_file() else None, new))
    hub_proposal = None
    if hub_items:
        hub_proposal = _hub_proposal(hub_items, index)
    report = {"id": proposal_id, "since": datetime.fromtimestamp(since, timezone.utc).isoformat(),
              "records": len(records), "lessons": lessons, "terms": terms, "duplicates": duplicates,
              "conflicts": conflicts, "hub": hub_proposal, "stale_knowledge": stale,
              "sources": {t: sum(1 for r in records if r["type"] == t) for t in ("user", "note", "commit", "checkpoint")}}
    if not write:
        return report
    folder = _folder() / proposal_id
    folder.mkdir()
    (folder / "changes.patch").write_text("".join(patches), encoding="utf-8")
    if hub_proposal:
        (folder / "hub-proposal.json").write_text(json.dumps(hub_proposal, ensure_ascii=False, indent=2) + "\n")
    (folder / "candidates.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    (folder / "PROPOSAL.md").write_text(render(report), encoding="utf-8")
    memory_inbox = data_dir() / "memory/inbox.jsonl"
    if memory_inbox.is_file():
        memory_inbox.rename(folder / "inbox-consumed.jsonl")
    (_folder() / "state.json").write_text(json.dumps({"last_run": time.time(), "last_id": proposal_id}) + "\n")
    report["folder"] = str(folder)
    return report


def _hub_proposal(items, index):
    """Proposta no formato `profile_proposal` 1.0 do rogp-profiles (`profile.py proposal submit`).

    Cada item vira um claim `observed`/`reported` em rascunho, com a consolidação
    como fonte `agent_proposal`. Prefixe o texto com o módulo (`offer: ...`) para
    escolher onde o claim entra; sem prefixo vai para `operations`.
    """
    meta = index.get_meta("hub_entity")
    bound = json.loads(meta) if meta else {}
    if not bound.get("id"):
        return {"error": "projeto sem entidade do hub vinculada; registre o vínculo antes de propor ao hub",
                "items": [i["text"] for i in items]}
    origin = git("config", "--get", "remote.origin.url").stdout.strip()
    origin = re.sub(r"^.*[:/]([^/:]+/[^/]+?)(\.git)?$", r"\1", origin) if origin else ROOT.name
    created = now_iso()
    commit = head()
    changes = []
    for item in items:
        text = item["text"].strip()
        module = "operations"
        match = re.match(r"\s*\[?(core|audience|offer|story|voice|visual|operations|trust|boundaries|channels|measurement)\]?\s*[:·-]\s*", text)
        if match:
            module, text = match.group(1), text[match.end():].strip()
        key = _slug(text).replace("-", "_")
        changes.append({"op": "add_claim", "module": module,
                        "reason": "Observado no projeto e proposto pela consolidação; confirmar a fonte antes de aprovar.",
                        "claim": {"key": f"{module}.{key or 'observacao'}", "kind": "observed", "value": text,
                                  "verification": "reported", "editorial_status": "draft", "sensitivity": "internal",
                                  "qualifiers": [f"Proposto a partir de {origin} em {created[:10]}."],
                                  "source_refs": ["consolidacao"], "supersedes": []},
                        "evidence": [{"origin": item["origin"], "ts": item.get("ts")}]})
    return {"schema_version": "1.0", "kind": "profile_proposal", "entity_id": bound["id"],
            "base_revision": bound["revision"], "created_at": created,
            "origin": {"project": origin, "commit": commit, "tool": "rogp_context dream"},
            "sources": [{"id": "consolidacao", "type": "agent_proposal",
                         "label": f"Consolidação de memória do projeto {origin}",
                         "locator": f"{origin}@{(commit or '')[:12]}", "sensitivity": "internal",
                         "captured_at": created}],
            "changes": changes}


def render(report):
    lines = [f"# Proposta de consolidação {report['id']}", "",
             f"Período desde {report['since'][:16]} · {report['records']} registros lidos "
             f"({', '.join(f'{k}: {v}' for k, v in report['sources'].items())}).",
             "Nada foi gravado no canônico. Revise, edite `changes.patch` se preciso e aplique com "
             f"`rogp_context.py dream apply {report['id']}` (ou `--branch` para abrir PR).", ""]
    lines.append(f"## Lições propostas ({len(report['lessons'])})")
    for item in report["lessons"]:
        flag = " · CONFLITO com " + item["conflict_with"] if item.get("conflict_with") else ""
        lines.append(f"- `{item['file']}` · pontuação {item['score']} · {len(item['sources'])} fonte(s){flag}: {_first_sentence(item['text'], 140)}")
    lines += ["", f"## Termos de glossário ({len(report['terms'])})"]
    for term in report["terms"]:
        lines.append(f"- **{term['term']}** · {len(term['sources'])} fonte(s): " + "; ".join(s["origin"] for s in term["sources"][:5]))
    lines += ["", f"## Já registrados no canônico ({len(report['duplicates'])})"]
    for item in report["duplicates"]:
        lines.append(f"- {_first_sentence(item['text'], 100)} → {item['existing']} (cobertura {item['coverage']})")
    lines += ["", f"## Conflitos ({len(report['conflicts'])})"]
    for item in report["conflicts"]:
        lines.append(f"- {_first_sentence(item['text'], 100)} ↔ {item['existing']}")
    hub = report.get("hub")
    lines += ["", "## Hub"]
    if not hub:
        lines.append("- Nenhuma correção para o hub.")
    elif hub.get("error"):
        lines.append(f"- {hub['error']}")
    else:
        lines.append(f"- {len(hub['changes'])} mudança(s) para {hub['entity_id']} sobre a revisão {hub['base_revision']} em `hub-proposal.json`."
                     " Envie ao hub com `python3 profile.py proposal submit --input hub-proposal.json`.")
    lines += ["", f"## Conhecimento sem uso recente ({len(report['stale_knowledge'])})"]
    for item in report["stale_knowledge"]:
        lines.append(f"- {item['path']} · última mudança {item['last_change'][:10]}: confirmar se continua válido ou arquivar")
    return "\n".join(lines) + "\n"


def listing():
    out = []
    for folder in sorted(_folder().iterdir()):
        if folder.is_dir() and (folder / "PROPOSAL.md").is_file():
            out.append({"id": folder.name, "applied": (folder / "APPLIED").is_file(), "path": str(folder)})
    return out


def apply(proposal_id, branch=None):
    folder = _folder() / proposal_id
    patch = folder / "changes.patch"
    if not patch.is_file():
        raise ValueError(f"Proposta inexistente: {proposal_id}")
    if not patch.read_text().strip():
        return {"applied": False, "reason": "a proposta não tem mudanças de arquivo"}
    if not branch:
        check = git("apply", "--check", str(patch))
        if check.returncode:
            raise ValueError("O patch não aplica sobre a árvore atual: " + check.stderr.strip())
        git("apply", str(patch), check=True)
        (folder / "APPLIED").write_text(now_iso() + "\n")
        return {"applied": True, "where": "árvore de trabalho atual; revise com git diff e faça commit"}
    work = data_dir() / f"dream-worktree-{proposal_id}"
    git("worktree", "add", "-b", branch, str(work), "HEAD", check=True)
    try:
        apply_result = subprocess.run(["git", "-C", str(work), "apply", str(patch)], capture_output=True, text=True)
        if apply_result.returncode:
            raise ValueError("O patch não aplica sobre HEAD: " + apply_result.stderr.strip())
        subprocess.run(["git", "-C", str(work), "add", "-A"], check=True)
        commit = subprocess.run(["git", "-C", str(work), "commit", "-m", f"Consolidação de memória {proposal_id}",
                                 "-m", "Gerado por rogp_context.py dream; revisar antes do merge."],
                                capture_output=True, text=True)
        if commit.returncode:
            raise ValueError("Commit falhou: " + commit.stderr.strip())
    finally:
        git("worktree", "remove", "--force", str(work))
        shutil.rmtree(work, ignore_errors=True)
    (folder / "APPLIED").write_text(f"{now_iso()} branch {branch}\n")
    return {"applied": True, "branch": branch, "next": f"git push -u origin {branch} e abra o PR"}


def packet(proposal_id=None, max_chars=24000):
    """Texto para um agente refinar a proposta (definições, escopo) em tempo ocioso."""
    folders = [f for f in sorted(_folder().iterdir()) if f.is_dir()]
    if not folders:
        raise ValueError("Nenhuma proposta. Rode `rogp_context.py dream` primeiro.")
    folder = _folder() / proposal_id if proposal_id else folders[-1]
    report = json.loads((folder / "candidates.json").read_text())
    lines = ["# Revisão da consolidação de memória", "",
             "Você é o revisor. Para cada lição e termo abaixo: confirme se é durável (vale além desta sessão),",
             "escreva a definição do termo com um exemplo real, aponte conflitos com o canônico citado e",
             f"edite `{folder / 'changes.patch'}`. Não aplique no canônico sem aprovação do dono.", ""]
    for item in report["lessons"]:
        lines.append(f"## Lição → {item['file']}")
        for source in item["sources"][:5]:
            lines.append(f"- {source['origin']} ({str(source.get('ts', ''))[:10]}): {source['text'][:600]}")
    for term in report["terms"]:
        lines.append(f"## Termo: {term['term']}")
        for source in term["sources"][:5]:
            lines.append(f"- {source['origin']}: {source['text'][:300]}")
    text = "\n".join(lines) + "\n"
    return text[:max_chars]
