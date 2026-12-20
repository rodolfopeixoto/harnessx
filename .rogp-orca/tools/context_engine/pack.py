"""Pacote de tarefa montado sob demanda dentro de um orçamento de tokens.

Ordem de prioridade: leituras obrigatórias do catálogo (inteiras ou por seção),
checkpoint ativo com frescor, índices de pastas (só títulos), trechos
recuperados do projeto e do hub pela busca híbrida, ferramentas. Cada trecho
leva a citação `arquivo:linha-inicial-final` ou `hub:<id>@r<rev>#<claim>`.

A contagem de tokens é estimada em bytes UTF-8 / 4 (sem tokenizador do
cliente); o limite é conservador para PT-BR e código.
"""
from __future__ import annotations

from . import catalog as catalog_mod
from .paths import ROOT, config, rel


def estimate(text: str) -> int:
    return (len(text.encode("utf-8")) + 3) // 4


class Budget:
    def __init__(self, tokens):
        self.limit = tokens
        self.used = 0
        self.parts = []
        self.skipped = []

    def add(self, text, required=False, label=""):
        cost = estimate(text)
        if self.used + cost > self.limit:
            if required:
                raise ValueError(f"Leitura obrigatória {label} ({cost} tokens) excede o orçamento de "
                                 f"{self.limit}. Aumente --budget ou use uma seção (#Título) no catálogo.")
            self.skipped.append(label)
            return False
        self.used += cost
        self.parts.append(text)
        return True


def build(task, goal="", budget_tokens=None, include_checkpoint=True, k=8, extra_query=None):
    cfg = config()
    catalog = catalog_mod.load()
    if task not in catalog["tasks"]:
        raise ValueError(f"Tarefa desconhecida: {task}. Disponíveis: {', '.join(sorted(catalog['tasks']))}")
    info = catalog["tasks"][task]
    budget = Budget(int(budget_tokens or info.get("budget_tokens") or cfg["pack_budget_tokens"]))
    header = [f"# Pacote de tarefa · {task}", ""]
    if goal:
        header.append(f"Objetivo: {goal}")
    if info.get("description"):
        header.append(f"Tarefa: {info['description']}")
    header.append("Fontes citadas como `arquivo:linhas`; abra o arquivo antes de alterar o que ele descreve.\n")
    budget.add("\n".join(header) + "\n", required=True, label="cabeçalho")

    included, tools, indexes = set(), [], []
    for key in info["resources"]:
        resource = catalog["resources"][key]
        for entry in resource.get("read", []):
            name, _, anchor = entry.partition("#")
            path = catalog_mod.locate(name)
            if path is None or not path.is_file():
                raise ValueError(f"Referência inválida no catálogo: {name}")
            text = path.read_text(encoding="utf-8")
            start, end = 1, len(text.splitlines())
            if anchor:
                found = catalog_mod.section(text, anchor)
                if not found:
                    raise ValueError(f"Seção inexistente: {entry}")
                start, end, text = found
            if (rel(path), anchor) in included:
                continue
            included.add((rel(path), anchor))
            budget.add(f"## {rel(path)}:{start}-{end}\n{text.rstrip()}\n\n", required=True, label=entry)
        indexes += resource.get("index", [])
        tools += resource.get("tools", [])

    if include_checkpoint:
        from . import evidence
        try:
            path = evidence.resolve()
            report = evidence.freshness(path)
            fields = evidence.parse_checkpoint(path)["fields"]
            lines = [f"## Checkpoint ativo · {report['checkpoint']} · frescor {report['status']}"]
            if report.get("detail"):
                lines.append(f"Atenção: {report['detail']}. Rode `rogp_context.py handoff check` antes de seguir a próxima ação.")
            for field in ("Etapa e resultado", "Verificação", "Bloqueio", "Próxima ação"):
                if fields.get(field):
                    lines.append(f"- {field}: {fields[field]}")
            budget.add("\n".join(lines) + "\n\n", label="checkpoint")
        except ValueError:
            pass

    for entry in dict.fromkeys(indexes):
        rows = catalog_mod.listing(entry)
        if rows:
            text = f"## Índice de {entry} (abra só o que a tarefa pedir)\n" + "\n".join(
                f"- {rel(path)} · {title}" for path, title in rows) + "\n\n"
            budget.add(text, label=f"índice {entry}")

    queries = [q for q in [goal, extra_query, *info.get("queries", [])] if q]
    hits_text, warnings = [], []
    if queries:
        from .store import Index
        index = Index()
        index.refresh()
        seen = set(included)
        for query in queries:
            found = index.search(query, k=k, refresh=False)
            warnings += found["warnings"]
            for item in found["results"]:
                key = (item["path"], item["lines"][0])
                if key in seen or (item["path"], "") in included or item.get("kind") == "catalog":
                    continue
                seen.add(key)
                block = f"### {item['ref']} · {item['heading']}\n{item['text'].strip()}\n\n"
                if budget.add(block, label=item["ref"]):
                    hits_text.append(item["ref"])
        if hits_text:
            budget.parts.insert(len(budget.parts) - len(hits_text), "## Contexto recuperado\n\n")
    if tools:
        lines = ["## Ferramentas da tarefa"]
        for entry in dict.fromkeys(tools):
            path = catalog_mod.locate(entry)
            lines.append(f"- {rel(path) if path else entry}")
        budget.add("\n".join(lines) + "\n\n", label="ferramentas")
    footer = f"---\nOrçamento: {budget.used}/{budget.limit} tokens estimados."
    if budget.skipped:
        footer += f" Fora do pacote por orçamento: {', '.join(budget.skipped[:12])}."
    for warning in dict.fromkeys(warnings):
        footer += f"\nAviso: {warning}"
    text = "".join(budget.parts) + footer + "\n"
    return {"text": text, "tokens": budget.used, "budget": budget.limit, "skipped": budget.skipped,
            "retrieved": hits_text, "warnings": list(dict.fromkeys(warnings)), "root": str(ROOT)}
