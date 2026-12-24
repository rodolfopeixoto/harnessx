"""Setup do portão: ferramentas fixadas, hooks Git, configurações padrão de lint e pendências.

Chamado por `rogp_context.py setup` (e portanto por `setup_project.py`, pelo
`install_consumer.py` e pelo `autosetup` dos hooks post-merge/post-checkout/
post-rewrite) e por `verify.py setup`. Com `check=True` não altera nada e lista as
pendências: ferramenta ausente, hook ausente, config de lint ausente, GitHub
Actions presente, projeto sem testes automáticos, linguagem sem lint.
"""
from __future__ import annotations

import os

from . import defaults, dependencies, env, githooks, plan as planning, tools
from .detect import Project


def needed_tools(project, gate_plan=None):
    gate_plan = gate_plan or planning.build("full", project=project)
    names = set(gate_plan.required_tools())
    names |= set(planning.build("pre-commit", project=project).required_tools())
    return sorted(names)


def lint_defaults(project, check=False):
    """Configs padrão que faltam na raiz. Devolve (pendências, feitos)."""
    pending, done, created = [], [], []
    # Linguagem que um lint do projeto já cobre (gate.json, make lint, script lint) não recebe config padrão:
    # mesma regra do portão (plan.lint_coverage).
    covered = planning.lint_coverage(project)
    for name, (language, content, checker) in defaults.FILES.items():
        present = project.has(language) or (language == "javascript" and project.has("typescript"))
        if language == "go":
            present = "." in project.go_modules()
        if language == "javascript":
            needed = {lang for lang in ("javascript", "typescript") if project.has(lang)} or {"javascript"}
            if needed <= covered:
                continue
        elif language in covered:
            continue
        if not present:
            continue
        has_config = getattr(project, checker)()
        target = env.ROOT / name
        if has_config:
            current = target.read_text(encoding="utf-8") if target.is_file() and not target.is_symlink() else None
            pending += [f"{name} é o padrão antigo do kit: {why} (procedures/LOCAL_GATE.md#configs-padrão-antigas)"
                        for old, why in defaults.OUTDATED.get(name, []) if current == old]
            # Só a variante de decorators conta: o biome.json gravado antes ou depois do `git init` continua valendo.
            wanted = defaults.content(name, project)
            if current is not None and wanted != content and current in (content, defaults.without_vcs(content)):
                pending.append(f"{name} é o padrão do kit sem a variante deste projeto ({defaults.DECORATORS_WHY}); "
                               f"apague-o e rode `verify.py setup` (procedures/LOCAL_GATE.md#biome-com-decorators)")
            continue
        if check:
            pending.append(f"Lint de {language} sem configuração do projeto: o setup instala {name} (padrão do kit)")
            continue
        if target.is_symlink():
            pending.append(f"{name} é link simbólico; não alterado")
            continue
        wanted = defaults.content(name, project)
        target.write_text(wanted if env.is_git() else defaults.without_vcs(wanted), encoding="utf-8")
        created.append(name)
        done.append(f"Configuração padrão de lint instalada: {name}"
                    + (f" ({defaults.DECORATORS_WHY})" if wanted != content else ""))
    if created and env.scope() == "local" and env.is_git():
        env.exclude_locally(created)
    return pending, done


def run(check=False, log=print, install=True, deps=False, deps_pending=False):
    """`deps` instala as dependências do projeto que faltam. `deps_pending` as conta como pendência (verify.py);
    sem ele são aviso: o setup do kit e a propagação olham o kit, e node_modules é estado de cada worktree."""
    report = {"pending": [], "warnings": [], "done": []}
    if os.environ.get("ROGP_GATE", "").lower() in ("off", "0", "false"):
        report["warnings"].append("Portão local desligado por ROGP_GATE=off (uso só nos testes do kit): "
                                  "nada foi instalado nem conferido")
        return report
    try:
        project = Project()
        gate_plan = planning.build("full", project=project)
    except ValueError as error:
        report["pending"].append(f"Portão: {error}")
        return report
    # Antes dos hooks: um script `prepare` da instalação (husky, lefthook) pode reescrevê-los.
    absent = gate_plan.missing_deps
    if deps and not check:
        done, problems = dependencies.install(absent, log)
        report["done"] += done
        report["pending"] += problems
        absent = []
    report["pending" if deps_pending and check else "warnings"] += [item.message() for item in absent]
    try:
        names = needed_tools(project, gate_plan)
        if check or not install:
            missing = [n for n, ok in tools.status(names).items() if not ok]
            report["pending"] += [f"Ferramenta do portão ausente ou desatualizada: {n} (rode `verify.py tools install`)"
                                  for n in missing]
        else:
            problems = tools.ensure(names, log)
            report["pending"] += [f"Ferramenta do portão não instalada: {p}" for p in problems]
            if not problems:
                report["done"].append("Ferramentas do portão prontas: " + ", ".join(names))
    except tools.ToolError as error:
        report["pending"].append(f"Ferramentas do portão: {error}")
    pending, notes = githooks.install(check)
    report["pending"] += pending
    report["warnings" if check or not env.is_git() else "done"] += notes
    pending, done = lint_defaults(project, check)
    report["pending"] += pending
    report["done"] += done
    report["pending"] += gate_plan.pending
    missing_lint = [language for language in planning.LINTED
                    if project.has(language) and not _lint_planned(gate_plan, language)]
    report["pending"] += [f"Linguagem sem lint no portão: {language}" for language in missing_lint]
    return report


LINT_IDS = {
    "python": ("lint:python",), "javascript": ("lint:js",), "typescript": ("lint:js",), "go": ("lint:go",),
    "rust": ("lint:rust",), "ruby": ("lint:ruby",), "shell": ("lint:shell",), "yaml": ("lint:yaml",),
    "json": ("lint:json",), "toml": ("lint:toml",), "markdown": ("lint:markdown",),
    "docker": ("security:dockerfile",), "terraform": ("lint:terraform",),
}


def _lint_planned(gate_plan, language):
    if language in gate_plan.covered:
        return True
    ids = [s.id for s in gate_plan.steps]
    return any(i.startswith(prefix) for i in ids for prefix in LINT_IDS.get(language, ()))
