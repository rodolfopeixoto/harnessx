"""Hooks Git do portão: pre-commit rápido e pre-push completo.

O bloco do kit vai logo depois da linha `#!` do hook, antes de qualquer `exit` do
projeto, e é reconhecido pelos marcadores. Com lefthook, husky ou pre-commit, o portão
entra na config da ferramenta (hookmanagers), que reescreveria o hook. Com outro
`core.hooksPath` (hooks versionados), o kit não altera os arquivos do projeto: acusa
pendência e mostra o bloco a acrescentar. No pre-push, as linhas de referência
recebidas pela entrada padrão são guardadas e devolvidas ao resto do hook.
"""
from __future__ import annotations

import os
from pathlib import Path
import re

from . import env, hookmanagers

START = "# >>> rogp-gate >>>"
END = "# <<< rogp-gate <<<"
HOOKS = hookmanagers.HOOKS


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


def without_block(text):
    return re.sub(rf"{re.escape(START)}.*?{re.escape(END)}\n?", "", text, flags=re.S)


def with_block(current, name):
    cleaned = without_block(current)
    if not cleaned.strip():
        cleaned = "#!/bin/sh\n"
    lines = cleaned.splitlines(keepends=True)
    if lines[0].startswith("#!"):
        return lines[0] + block(name) + "".join(lines[1:])
    return "#!/bin/sh\n" + block(name) + cleaned


def install(check=False):
    """Instala ou confere os dois hooks. Devolve (pendências, notas)."""
    if not env.is_git():
        # Nada a corrigir nesta pasta: é aviso, não pendência.
        return [], ["Projeto sem Git: os hooks pre-commit e pre-push do portão não se aplicam; rode verify.py à mão"]
    folder, configured = hooks_dir()
    pending, notes = [], []
    manager = hookmanagers.detect()
    # Hooks versionados que já têm o bloco (.githooks chamando o lefthook): registrar de novo rodaria duas vezes.
    versioned = folder is None and all(START in _text(hookmanagers.effective_dir() / name) for name in HOOKS)
    if manager and (manager.name == "husky" or not versioned):
        pending, notes, active = _managed(manager, check)
        if active or folder is None:
            return pending, notes
        # Sem a ferramenta na máquina, ou config que o kit não edita: o bloco no hook protege até lá.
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


def _managed(manager, check):
    """Registro na config da ferramenta de hooks. Devolve (pendências, notas, a ferramenta roda o portão?)."""
    pending, notes = [], []
    absent = [name for name in HOOKS if not manager.registered(name)]
    if absent and check:
        pending.append(f"{manager.file} ({manager.name}) não registra o portão em {', '.join(absent)}: "
                       "rode `verify.py hooks install`")
        return pending, notes, True
    if absent:
        changed = manager.register()
        if changed is None:
            pending.append(f"{manager.file} ({manager.name}) não registra o portão, e o kit não altera este arquivo: "
                           "acrescente o trecho à mão")
            notes.append(f"Trecho para {manager.file}:\n{manager.snippet()}")
            return pending, notes, False
        notes.append(f"Portão registrado em {', '.join(changed)} ({manager.name}): versione a mudança")
    folder = hookmanagers.effective_dir()
    if not check:
        if not hookmanagers.hooks_path():
            _drop_blocks(manager, folder)
        # Só ativa a ferramenta onde não há outro hook: ela renomearia ou encadearia o do projeto.
        if unreached(manager) and all(_empty(folder / name) or manager.calls(_text(folder / name)) for name in HOOKS):
            if manager.activate():
                notes.append(f"Hooks do {manager.name} instalados")
    lost = unreached(manager)
    if lost and (check or hookmanagers.hooks_path()):
        how = f"instale os hooks do {manager.name} nesta worktree"
        pending += [f"{reason}; {how}" for reason in lost]
        return pending, notes, True
    return pending, notes, not lost


def _text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _empty(path):
    return not re.sub(r"^#!.*\n?", "", _text(path)).strip()


def _drop_blocks(manager, folder):
    """Tira o bloco de um hook que já chama a ferramenta registrada: o portão rodaria duas vezes. O pre-commit
    guarda o hook anterior em `<hook>.legacy` e o executa junto."""
    for name in HOOKS:
        for path in (folder / name, folder / f"{name}.legacy"):
            text = _text(path)
            if START not in text:
                continue
            rest = without_block(text)
            if manager.calls(rest) or path.suffix == ".legacy":
                path.write_text(rest, encoding="utf-8")


def unreached(manager=None):
    """Hooks que o Git executa nesta worktree e que não chegam ao portão, com o motivo."""
    if not env.is_git():
        return []
    manager = manager or hookmanagers.detect()
    folder, problems = hookmanagers.effective_dir(), []
    for name in HOOKS:
        path = folder / name
        text = _text(path)
        if not text or not os.access(path, os.X_OK):
            problems.append(f"o hook {name} não chama o portão: {path} não existe ou não é executável")
        elif START in text or "verify.py" in text:
            continue
        elif not manager:
            problems.append(f"o hook {name} não chama o portão: outra ferramenta reescreveu {path}")
        elif not manager.calls(text):
            problems.append(f"o hook {name} não chama o portão nem o {manager.name}: {path}")
        elif not manager.registered(name):
            problems.append(f"o hook {name} não chama o portão: {manager.file} ({manager.name}) não o registra")
    return problems


def framework_refs():
    """Linha do pre-push refeita das variáveis do pre-commit (framework), que consome a entrada padrão do hook.
    Ele só informa a primeira referência enviada; sem revisão de origem, o push é de um histórico novo."""
    if not os.environ.get("PRE_COMMIT"):
        return []
    local = os.environ.get("PRE_COMMIT_TO_REF") or env.head()
    remote = os.environ.get("PRE_COMMIT_FROM_REF") or "0" * 40
    return [f"{os.environ.get('PRE_COMMIT_LOCAL_BRANCH') or 'HEAD'} {local} "
            f"{os.environ.get('PRE_COMMIT_REMOTE_BRANCH') or 'HEAD'} {remote}"] if local else []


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
