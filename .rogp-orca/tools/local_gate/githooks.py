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
    # Os hooks ficam no .git, compartilhado por todas as worktrees: cada branch pode estar numa revisão diferente
    # do kit. O manifesto rastreado da worktree (.consumer-kit.json) diz se a revisão dela tem o portão.
    support = env.SUPPORT.relative_to(env.ROOT).as_posix() if env.SUPPORT.is_relative_to(env.ROOT) else None
    in_support = env.TOOLS.relative_to(env.SUPPORT).as_posix()
    manifest = f"{support}/.consumer-kit.json" if support not in (None, ".") else ".consumer-kit.json"
    # Portão instalado e quebrado: o manifesto lista verify.py ou local_gate, ou o Git os rastreia, e o verify.py
    # não existe. Aí o hook reprova; o portão não pode ser pulado em silêncio.
    grep = "grep -qs -e '\"%s/verify.py\"' -e '\"%s/local_gate/' \"$r/%s\"" % (in_support, in_support, manifest)
    gated = " || ".join([grep,
                         f'[ -n "$(git -C "$r" ls-files -- "{tools}/verify.py" "{tools}/local_gate" | head -n 1)" ]'])
    # Kit de contexto numa revisão anterior ao portão (manifesto sem o portão, ou só a pasta de suporte).
    traces = [f'[ -e "$r/{manifest}" ]', *([f'[ -e "$r/{env.support_rel()}" ]'] if env.support_rel() else [])]
    old_kit = " || ".join(dict.fromkeys(traces))

    # Sem verify.py: `elif` (não `else if`, que o shellcheck reprova com SC1075 nos hooks versionados).
    def absent(fail):
        return (f'elif {gated}; then\n'
                f'  echo "rogp-gate: REPROVADO: o kit desta worktree inclui o portão, mas {tools}/verify.py não '
                f'existe. Reinstale com setup_project.py ou restaure o arquivo; o portão não foi executado." >&2\n'
                f'  {fail}\n'
                f'elif {old_kit}; then\n'
                f'  echo "rogp-gate: AVISO: esta branch tem o kit numa revisão sem o portão; portão NÃO executado. '
                f'Atualize o kit nesta branch: setup_project.py <projeto> --upgrade-from '
                f'<revision de {manifest}>." >&2\n'
                f'else\n'
                f'  echo "rogp-gate: AVISO: {tools}/verify.py ausente nesta worktree (branch anterior ao kit); '
                f'portão NÃO executado. Instale o kit nesta branch (setup_project.py)." >&2\n'
                f'fi\n')
    if name == "pre-commit":
        body = (f'r=$(git rev-parse --show-toplevel) || exit 1\n'
                f'if [ -f {verify} ]; then\n'
                f'  python3 {verify} --stage pre-commit || exit 1\n'
                + absent("exit 1"))
    elif name == "pre-push":
        body = ('rogp_refs=$(mktemp) || exit 1\n'
                'cat > "$rogp_refs"\n'
                'r=$(git rev-parse --show-toplevel) || { rm -f "$rogp_refs"; exit 1; }\n'
                f'if [ -f {verify} ]; then\n'
                f'  python3 {verify} --stage pre-push --remote "$1" < "$rogp_refs" || {{ rm -f "$rogp_refs"; exit 1; }}\n'
                + absent('rm -f "$rogp_refs"; exit 1')
                + 'exec < "$rogp_refs"\n'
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
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
            if block(name) in text:
                continue
            if START in text:
                # Bloco de uma versão anterior do kit (ex.: com `else if`, que o shellcheck reprova).
                pending.append(f"core.hooksPath={configured}: o bloco rogp-gate de {configured}/{name} é de uma "
                               f"versão anterior do kit; substitua-o pelo bloco atual (o kit não altera hooks "
                               f"versionados)")
            else:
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
            state = "desatualizado (bloco de versão anterior do kit)" if START in current else "ausente"
            pending.append(f"Hook Git do portão {state}: {name}")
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
