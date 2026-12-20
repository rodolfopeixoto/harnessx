"""Hooks Git do portão: pre-commit rápido e pre-push completo.

O bloco do kit vai logo depois da linha `#!` do hook, antes de qualquer `exit` do
projeto, e é reconhecido pelos marcadores. Com `core.hooksPath` configurado (hooks
versionados, Husky, lefthook), o kit não altera os arquivos do projeto: acusa
pendência e mostra o bloco a acrescentar. No pre-push, as linhas de referência
recebidas pela entrada padrão são guardadas e devolvidas ao resto do hook.
"""
from __future__ import annotations

from pathlib import Path
import re

from . import env

START = "# >>> rogp-gate >>>"
END = "# <<< rogp-gate <<<"
HOOKS = ("pre-commit", "pre-push")


def block(name):
    tools = env.tools_rel()
    verify = f'"$r/{tools}/verify.py"'
    # Os hooks são do repositório inteiro: uma worktree numa branch anterior ao kit, sem nenhum rastro dele,
    # não tem verify.py; aí o hook avisa e segue. Com o kit na worktree (pasta de suporte ou arquivo do kit
    # rastreado) e sem verify.py, o portão não pode ser pulado em silêncio: o hook reprova.
    traces = [f'"$r/{env.support_rel()}"'] if env.support_rel() else []
    kit_here = " || ".join([*(f"[ -e {t} ]" for t in traces),
                            f'[ -n "$(git -C "$r" ls-files -- "{tools}/verify.py" "{tools}/local_gate" | head -n 1)" ]'])
    missing = (f'if {kit_here}; then '
               f'echo "rogp-gate: REPROVADO: o kit está nesta worktree, mas {tools}/verify.py não existe. '
               f'Reinstale com setup_project.py ou restaure o arquivo; o portão não foi executado." >&2; {{fail}}; '
               f'else echo "rogp-gate: AVISO: {tools}/verify.py ausente nesta worktree (branch anterior ao kit); '
               f'portão NÃO executado. Instale o kit nesta branch (setup_project.py)." >&2; fi')
    if name == "pre-commit":
        body = (f'r=$(git rev-parse --show-toplevel) || exit 1\n'
                f'if [ -f {verify} ]; then python3 {verify} --stage pre-commit || exit 1; '
                f'else {missing.format(fail="exit 1")}; fi\n')
    elif name == "pre-push":
        cleanup = 'rm -f "$rogp_refs"; exit 1'
        body = ('rogp_refs=$(mktemp) || exit 1\n'
                'cat > "$rogp_refs"\n'
                f'r=$(git rev-parse --show-toplevel) || {{ rm -f "$rogp_refs"; exit 1; }}\n'
                f'if [ -f {verify} ]; then\n'
                f'  python3 {verify} --stage pre-push --remote "$1" < "$rogp_refs" || {{ rm -f "$rogp_refs"; exit 1; }}\n'
                f'else {missing.format(fail=cleanup)}; fi\n'
                'exec < "$rogp_refs"\n'
                'rm -f "$rogp_refs"\n')
    else:
        raise ValueError(name)
    return f"{START}\n{body}{END}\n"


def hooks_dir():
    configured = env.git("config", "--get", "core.hooksPath").stdout.strip()
    if configured:
        return None, configured
    path = env.git("rev-parse", "--path-format=absolute", "--git-path", "hooks").stdout.strip()
    return Path(path), None


def with_block(current, name):
    cleaned = re.sub(rf"{re.escape(START)}.*?{re.escape(END)}\n?", "", current, flags=re.S)
    if not cleaned.strip():
        cleaned = "#!/bin/sh\n"
    lines = cleaned.splitlines(keepends=True)
    if lines[0].startswith("#!"):
        return lines[0] + block(name) + "".join(lines[1:])
    return "#!/bin/sh\n" + block(name) + cleaned


def install(check=False):
    """Instala ou confere os dois hooks. Devolve (pendências, notas)."""
    if not env.is_git():
        return ["Projeto sem Git: os hooks pre-commit e pre-push do portão não se aplicam; rode verify.py à mão"], []
    folder, configured = hooks_dir()
    pending, notes = [], []
    if folder is None:
        base = env.ROOT / configured
        for name in HOOKS:
            path = base / name
            if not path.is_file() or block(name) not in path.read_text(encoding="utf-8"):
                pending.append(f"core.hooksPath={configured}: acrescente o bloco rogp-gate logo após o `#!` de "
                               f"{configured}/{name} (o kit não altera hooks versionados)")
        if pending:
            notes += [f"Bloco para {configured}/{name}:\n{block(name)}" for name in HOOKS]
        return pending, notes
    for name in HOOKS:
        path = folder / name
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        wanted = with_block(current, name)
        if current == wanted and path.stat().st_mode & 0o111:
            continue
        if check:
            pending.append(f"Hook Git do portão ausente ou desatualizado: {name}")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(wanted, encoding="utf-8")
        path.chmod(0o755)
        notes.append(f"Hook Git do portão instalado: {name}")
    return pending, notes


def pushed_ranges(lines, remote=None):
    """Interpreta a entrada do pre-push. Devolve (faixas para o gitleaks, problemas)."""
    zero = "0" * 40
    head = env.head()
    ranges, problems = [], []
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        local_ref, local_sha, _, remote_sha = parts
        if set(local_sha) == {"0"}:
            continue  # remoção de ref: nada a verificar
        commit = env.git("rev-parse", f"{local_sha}^{{commit}}").stdout.strip()
        if commit != head:
            problems.append(f"{local_ref} ({commit[:10]}) não é o HEAD desta árvore ({str(head)[:10]}): faça checkout "
                            f"da revisão enviada e envie de lá, para que o portão valide o que vai ser publicado")
            continue
        known = remote_sha != zero and env.git("cat-file", "-e", f"{remote_sha}^{{commit}}").returncode == 0
        if known:
            ranges.append(f"{remote_sha}..{commit}")
        else:
            named = remote and re.fullmatch(r"[\w.-]+", remote)
            ranges.append(f"{commit} --not --remotes={remote}" if named else f"{commit} --not --remotes")
    return ranges, problems
