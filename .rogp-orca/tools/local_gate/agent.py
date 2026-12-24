"""Integração com os hooks dos agentes: verificação antes de declarar o trabalho pronto.

No fim do turno (Stop, AfterAgent), se a árvore tem alterações ou commits ainda
não enviados e o último portão completo não aprovou exatamente este estado (HEAD e
impressão digital da árvore), o hook pede ao agente para rodar `verify.py` e
corrigir as falhas. O pedido sai uma vez por estado e por sessão, e nunca quando o
cliente já está continuando por causa de um hook, para não entrar em laço.
"""
from __future__ import annotations

import os

from . import env, runner


def changed():
    """Há trabalho a verificar? Alterações locais ou commits que nenhum remoto tem."""
    if not env.is_git() or not env.head():
        return False
    ignored = [":(exclude,glob)**/__pycache__/**"]
    support = env.support_rel()
    if support:
        ignored.append(f":(exclude,glob){support}/state/*.md")
    if env.git("status", "--porcelain", "--", ".", *ignored).stdout.strip():
        return True
    remotes = env.git("remote").stdout.split()
    if not remotes:
        return False
    ahead = env.git("rev-list", "--count", "HEAD", "--not", "--remotes").stdout.strip()
    return ahead.isdigit() and int(ahead) > 0


def installed():
    return (env.TOOLS / "verify.py").is_file()


def state_key():
    return f"{env.head()}:{runner.fingerprint()}"


def request(entry):
    """Mensagem para o agente, ou None. `entry` é o estado da sessão no hook (evita repetir o pedido)."""
    if os.environ.get("ROGP_GATE", "").lower() in ("off", "0", "false") or not installed() or not changed():
        return None
    key = state_key()
    last = runner.last(full=True)
    if last and last.get("exit") == 0 and f"{last.get('head')}:{last.get('fingerprint')}" == key:
        return None
    if entry.get("gate_requested") == key:
        return None
    entry["gate_requested"] = key
    command = f"python3 {env.tools_rel()}/verify.py"
    text = (f"[rogp-gate] Há alterações que o portão local ainda não aprovou. Antes de declarar o trabalho pronto, "
            f"rode `{command}` (testes, lint, tipos e segurança), corrija o que falhar e rode de novo até aprovar. "
            "O resultado entra sozinho na evidência do checkpoint. Não use --no-verify nem GitHub Actions.")
    if last and f"{last.get('head')}:{last.get('fingerprint')}" == key and last.get("exit"):
        text += f" Última rodada neste mesmo estado reprovou: {last.get('summary')}."
    return text


def orientation():
    if not installed():
        return None
    return (f"[rogp-gate] Verificação local obrigatória: `python3 {env.tools_rel()}/verify.py` roda testes, lint, "
            "tipos e segurança; os hooks pre-commit e pre-push a repetem. Rode antes de dizer que terminou. O portão "
            "entra sozinho na fila da máquina: não o envolva em `flock`. Outra carga pesada (build, E2E, Lighthouse) "
            f"vai por `python3 {env.tools_rel()}/verify.py heavy -- <comando>`; `verify.py queue` mostra a fila.")
