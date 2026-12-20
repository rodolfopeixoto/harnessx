"""Perfil do hub rogp-profiles vinculado ao projeto, indexado por afirmação (claim).

A entidade vem de `state/profile.json` (vínculo do kit) ou do mapa central
`project-bindings.json` via `resolve_project.py`. O índice guarda cada claim
com chave, valor, qualificações, fontes e a revisão da entidade, para citar
`hub:<id>@r<rev>#<claim>`.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from .chunking import Chunk
from .paths import ROOT, config, git, state_dir


def hub_dir(explicit=None):
    pinned = explicit or os.environ.get("ROGP_PROFILE_HUB")
    if pinned:
        hub = Path(pinned).expanduser().resolve()
    else:
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
        project = Path(common.stdout.strip()).parent if common.returncode == 0 else ROOT
        hub = project.parent / "rogp-profiles"
    return hub if (hub / "profile.py").is_file() else None


def resolution(hub=None):
    """Entidades do projeto: vínculo do kit, mapa central (schema 2.0) e pedidos explícitos.

    `resolve_project.py` sai com 0 quando há uma entidade, 2 quando o vínculo existe
    sem entidade única (multi_entity, no_profile, idea_under_evaluation,
    pending_owner_decision) e 1 sem registro. Em multi_entity o pedido indica a
    frente: `search/pack --entity ID` acrescenta a entidade ao índice desta worktree.
    """
    found = {"entities": [], "status": None, "reason": None, "origin": None}
    binding = state_dir() / "profile.json"
    if binding.is_file():
        try:
            data = json.loads(binding.read_text(encoding="utf-8"))
            found.update(entities=[data["id"]], status="bound", origin="state/profile.json",
                         task=data.get("task") or data.get("tarefa"))
            return found
        except (json.JSONDecodeError, KeyError):
            pass
    hub = hub or hub_dir()
    if hub and (hub / "resolve_project.py").is_file():
        result = subprocess.run([sys.executable, str(hub / "resolve_project.py"), "--project", str(ROOT)],
                                capture_output=True, text=True, timeout=30)
        try:
            resolved = json.loads(result.stdout)
        except json.JSONDecodeError:
            resolved = {}
        found.update(status=resolved.get("status") or ("bound" if resolved.get("entity_id") else None),
                     reason=resolved.get("reason"), origin="project-bindings.json")
        if resolved.get("entity_id"):
            found["entities"] = [resolved["entity_id"]]
        else:
            found["entities"] = list(resolved.get("related_entity_ids") or [])
    return found


def entity(hub=None):
    found = resolution(hub)
    if not found["entities"]:
        return None
    return {"id": found["entities"][0], "task": found.get("task"), "origin": found["origin"]}


def _inspect(hub, entity_id):
    result = subprocess.run([sys.executable, str(hub / "profile.py"), "inspect", "--id", entity_id],
                            capture_output=True, text=True, timeout=60, cwd=hub)
    return json.loads(result.stdout)


def claim_text(claim):
    value = claim.get("value")
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    parts = [f"{claim.get('key', claim.get('id'))}: {value}"]
    status = [claim.get(k) for k in ("kind", "verification", "editorial_status") if claim.get(k)]
    if status:
        parts.append("Estado: " + ", ".join(status))
    if claim.get("qualifiers"):
        parts.append("Qualificações: " + " ".join(claim["qualifiers"]))
    if claim.get("source_refs"):
        parts.append("Fontes: " + ", ".join(claim["source_refs"]))
    if claim.get("supersedes"):
        parts.append("Substitui: " + ", ".join(claim["supersedes"]))
    return "\n".join(parts)


# Versão do formato do índice do hub; mudar força a reindexação nos consumidores.
INDEX_FORMAT = "2"


def retired(claim, superseded=()):
    """Claim fora de vigor: aposentado, marcado como substituído ou citado em `supersedes` de outro."""
    return (claim.get("editorial_status") == "retired" or claim.get("verification") == "superseded"
            or claim.get("id") in superseded)


def corpus(hub, entity_id):
    """Trechos citáveis do perfil atual: claims dos módulos, README e sessão corrente.

    Claims aposentados ou substituídos vão para `hub:<id>/retired/<módulo>`: a busca os
    omite por padrão e, pedidos com `--include-retired`, eles perdem peso no ranking.
    """
    info = _inspect(hub, entity_id)
    revision = info["revision"]
    base = hub / "profiles" / info.get("module_paths_relative_to", entity_id)
    files = {}
    modules = {}
    for module, relative in sorted(info.get("available_module_paths", {}).items()):
        try:
            claims = json.loads((base / relative).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        modules[module] = [c for c in (claims if isinstance(claims, list) else []) if isinstance(c, dict)]
    superseded = {old for claims in modules.values() for claim in claims if not retired(claim)
                  for old in (claim.get("supersedes") or []) if isinstance(old, str)}
    for module, claims in modules.items():
        current, old = [], []
        for n, claim in enumerate(claims, 1):
            inactive = retired(claim, superseded)
            label = " (fora de vigor)" if inactive else ""
            chunk = Chunk(n, n, f"hub {entity_id} r{revision} › {module} › {claim.get('key', '')}{label}",
                          claim_text(claim))
            chunk.ref = f"hub:{entity_id}@r{revision}#{claim.get('id', n)}"
            (old if inactive else current).append(chunk)
        files[f"hub:{entity_id}/{module}"] = current
        if old:
            files[f"hub:{entity_id}/retired/{module}"] = old
    readme = base / "README.md"
    if readme.is_file():
        from .chunking import markdown
        chunks = markdown(readme.read_text(encoding="utf-8"), f"hub {entity_id} README")
        for chunk in chunks:
            chunk.ref = f"hub:{entity_id}@r{revision}/README.md:{chunk.start}-{chunk.end}"
        files[f"hub:{entity_id}/README.md"] = chunks
    current = base / "sessions/current.json"
    if current.is_file():
        data = json.loads(current.read_text(encoding="utf-8"))
        text = "\n".join(f"{k}: {data[k]}" for k in ("task", "goal", "next_action", "next_question",
                                                     "profile_revision", "checkpoint") if data.get(k))
        chunk = Chunk(1, 1, f"hub {entity_id} › sessão corrente", text)
        chunk.ref = f"hub:{entity_id}/sessions/current.json"
        files[f"hub:{entity_id}/sessions/current.json"] = [chunk]
    return revision, files


def requested(index):
    try:
        return json.loads(index.get_meta("hub_requested") or "[]")
    except json.JSONDecodeError:
        return []


def request(index, entity_id):
    """Acrescenta uma entidade pedida explicitamente (projeto multi_entity)."""
    wanted = requested(index)
    if entity_id not in wanted:
        index.set_meta("hub_requested", json.dumps(wanted + [entity_id]))
        index.set_meta("hub_key", "")


def refresh(index):
    hub = hub_dir()
    if not hub:
        return {"status": "hub indisponível (indique ROGP_PROFILE_HUB)"}
    try:
        found = resolution(hub)
    except (OSError, subprocess.TimeoutExpired):
        found = {"entities": [], "status": "falha ao resolver", "reason": None}
    entities = list(dict.fromkeys(found["entities"] + list(config().get("hub_entities", [])) + requested(index)))
    stored = index.get_meta("hub_key")
    if not entities:
        if stored:
            for (name,) in index.db.execute("SELECT path FROM files WHERE source='hub'").fetchall():
                index._delete(name)
            index.set_meta("hub_key", "")
        index.set_meta("hub_entity", json.dumps({"status": found.get("status"), "reason": found.get("reason")}))
        return {"status": found.get("status") or "projeto sem entidade vinculada", "reason": found.get("reason")}
    head = git("rev-parse", "HEAD", cwd=hub).stdout.strip()
    dirty = git("status", "--porcelain", "--", *("profiles/" + e for e in entities), cwd=hub).stdout
    key = f"v{INDEX_FORMAT}|{hub}|{','.join(entities)}|{head}|{hashlib.sha256(dirty.encode()).hexdigest()[:12]}"
    if stored == key:
        return {"status": "atual", "entities": entities}
    files, revisions, errors = {}, {}, []
    for entity_id in entities:
        try:
            revision, entity_files = corpus(hub, entity_id)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            errors.append(f"{entity_id}: {error}")
            continue
        revisions[entity_id] = revision
        files.update(entity_files)
    for (name,) in index.db.execute("SELECT path FROM files WHERE source='hub'").fetchall():
        if name not in files:
            index._delete(name)
    for name, chunks in files.items():
        digest = hashlib.sha256("\n".join(c.text for c in chunks).encode()).hexdigest()
        index.replace_virtual(name, "hub", chunks, digest)
    index.set_meta("hub_key", key if not errors else "")
    primary = entities[0]
    index.set_meta("hub_entity", json.dumps({"id": primary, "revision": revisions.get(primary), "commit": head,
                                             "entities": revisions, "status": found.get("status"),
                                             "origin": found.get("origin")}))
    return {"status": "indexado", "entities": revisions, "files": len(files), "errors": errors}
