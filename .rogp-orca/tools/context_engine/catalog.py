"""Catálogo de tarefas: base (`state/contexts.json`) + catálogos por perfil (`state/catalog/*.json`).

Formato aceito em cada arquivo (as chaves em português do formato antigo também valem):

    {"profile": "software",
     "resources": {"id": {"read": ["procedures/X.md#Seção"], "index": ["decisions/"], "tools": ["tools/x.py"]}},
     "tasks": {"tarefa": {"description": "...", "resources": ["id"], "queries": ["busca no índice"]},
               "tarefa-antiga": ["id"]}}

`read` entra inteiro no pacote (ou só a seção após `#`), `index` vira uma lista
de arquivos com o primeiro título (divulgação progressiva) e `queries` puxa do
índice os trechos do projeto e do hub que a tarefa precisa.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from .chunking import HEADING
from .paths import ROOT, SUPPORT, state_dir

TEMPLATE_DIGESTS = json.loads((Path(__file__).with_name("templates.json")).read_text(encoding="utf-8"))
GLOBAL_FILES = ("GLOSSARY.md", "docs/CONTEXT.md", "docs/MAP.md", "STATE.md")
KEYS = {"recursos": "resources", "tarefas": "tasks", "leituras": "read", "ferramentas": "tools", "indices": "index"}


def _normalize(data):
    if isinstance(data, dict):
        return {KEYS.get(k, k): _normalize(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_normalize(v) for v in data]
    return data


def files():
    folder = state_dir()
    found = []
    if (folder / "contexts.json").is_file():
        found.append(folder / "contexts.json")
    found += sorted((folder / "catalog").glob("*.json")) if (folder / "catalog").is_dir() else []
    return found


def load():
    catalog = {"resources": {}, "tasks": {}, "origins": {}, "conflicts": []}
    for path in files():
        data = _normalize(json.loads(path.read_text(encoding="utf-8")))
        profile = data.get("profile") or ("base" if path.name == "contexts.json" else path.stem)
        for key, value in data.get("resources", {}).items():
            if key in catalog["resources"] and catalog["resources"][key] != value:
                catalog["conflicts"].append(f"Recurso {key} redefinido em {path.name}")
                continue
            catalog["resources"][key] = value
        for key, value in data.get("tasks", {}).items():
            task = {"resources": value} if isinstance(value, list) else dict(value)
            task.setdefault("description", "")
            task.setdefault("queries", [])
            task["profile"] = profile
            if key in catalog["tasks"] and catalog["tasks"][key]["resources"] != task["resources"]:
                catalog["conflicts"].append(f"Tarefa {key} redefinida em {path.name}")
                continue
            catalog["tasks"][key] = task
            catalog["origins"][key] = path.name
    for value in catalog["tasks"].values():
        value.setdefault("resources", [])
    return catalog


def locate(relative: str):
    """Caminho relativo ao suporte do kit, com retorno à raiz (layout migrado ou compacto)."""
    for base in (SUPPORT, ROOT):
        candidate = (base / relative)
        if candidate.exists():
            resolved = candidate.resolve()
            if not resolved.is_relative_to(ROOT.resolve()):
                raise ValueError(f"Referência fora do projeto: {relative}")
            return candidate
    return None


def section(text: str, heading: str):
    """Recorta a seção com o título indicado, até o próximo título de mesmo nível ou acima."""
    lines = text.splitlines()
    wanted = heading.strip().lower()
    for start, line in enumerate(lines):
        match = HEADING.match(line)
        if match and match.group(2).strip().lower() == wanted:
            level = len(match.group(1))
            end = len(lines)
            for index in range(start + 1, len(lines)):
                nxt = HEADING.match(lines[index])
                if nxt and len(nxt.group(1)) <= level:
                    end = index
                    break
            return start + 1, end, "\n".join(lines[start:end])
    return None


def is_template(path: Path):
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False
    return digest in TEMPLATE_DIGESTS.values()


def check(catalog=None):
    """Acusa referência ausente, vazia, só com o modelo do kit ou seção inexistente."""
    catalog = catalog or load()
    problems, warnings = list(catalog["conflicts"]), []
    used = set()
    for task, info in sorted(catalog["tasks"].items()):
        if not info["resources"]:
            problems.append(f"{task}: tarefa sem recursos")
        if not info.get("description") and info["profile"] != "base":
            warnings.append(f"{task}: tarefa sem descrição")
        for key in info["resources"]:
            used.add(key)
            if key not in catalog["resources"]:
                problems.append(f"{task}: recurso inexistente {key}")
    for key, resource in sorted(catalog["resources"].items()):
        for entry in resource.get("read", []):
            name, _, anchor = entry.partition("#")
            path = locate(name)
            if path is None or not path.is_file():
                problems.append(f"{key}: leitura inexistente {name}")
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            if not content.strip():
                problems.append(f"{key}: leitura vazia {name}")
            elif is_template(path) and name not in GLOBAL_FILES:
                warnings.append(f"{key}: {name} ainda é o modelo do kit; preencha com o conteúdo do projeto")
            if anchor and not section(content, anchor):
                problems.append(f"{key}: seção inexistente {name}#{anchor}")
        for entry in resource.get("index", []):
            path = locate(entry)
            if path is None or not path.is_dir():
                problems.append(f"{key}: índice inexistente {entry}")
            elif not any(p.suffix == ".md" for p in path.iterdir()):
                warnings.append(f"{key}: índice {entry} sem documentos .md")
        for entry in resource.get("tools", []):
            path = locate(entry)
            if path is None or not path.is_file():
                problems.append(f"{key}: ferramenta inexistente {entry}")
    for key in sorted(set(catalog["resources"]) - used):
        warnings.append(f"{key}: recurso sem tarefa")
    for name in GLOBAL_FILES:
        path = locate(name)
        if path is not None and path.is_file() and (is_template(path) or not path.read_text(encoding="utf-8").strip()):
            warnings.append(f"{name} ainda vazio ou igual ao modelo do kit")
    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "tasks": len(catalog["tasks"]), "files": [p.name for p in files()]}


def describe(catalog=None):
    catalog = catalog or load()
    rows = []
    described = {tuple(info["resources"]): task for task, info in sorted(catalog["tasks"].items())
                 if info.get("description")}
    for task, info in sorted(catalog["tasks"].items()):
        text = info.get("description", "")
        if not text and tuple(info["resources"]) in described:
            text = f"= {described[tuple(info['resources'])]}"
        rows.append({"task": task, "profile": info["profile"], "description": text})
    return rows


def first_heading(path: Path):
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for _, line in zip(range(30), stream, strict=False):
                match = HEADING.match(line)
                if match:
                    return match.group(2).strip()
    except OSError:
        pass
    return ""


def listing(entry: str, limit=60):
    path = locate(entry)
    if path is None or not path.is_dir():
        return []
    rows = []
    for item in sorted(path.iterdir()):
        if item.is_file() and item.suffix == ".md" and not re.search(r"TEMPLATE", item.name):
            rows.append((item, first_heading(item)))
    return rows[-limit:]
