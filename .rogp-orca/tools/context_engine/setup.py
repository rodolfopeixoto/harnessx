"""Configuração automática: clientes (MCP e hooks), hooks do Git, portão local, embeddings e índice.

`setup` aplica; `setup --check` só diz o que falta (sai com 1 quando há pendência).
`autosetup` roda dos hooks post-merge/post-checkout/post-rewrite do Git, em
segundo plano: reaplica o registro dos clientes quando o kit mudou e atualiza o
índice. Embeddings faltando são aviso, não pendência: a busca segue em BM25.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import catalog, clients, embed
from .paths import ROOT, SUPPORT, TOOLS, data_dir, git, is_git, rel, tools_rel

MANIFEST = ".consumer-kit.json"

GIT_HOOKS = ("post-merge", "post-checkout", "post-rewrite")
HOOK_START = "# >>> rogp-context >>>"
HOOK_END = "# <<< rogp-context <<<"


def git_hook_block():
    # `|| :` no fim: sem o kit nesta worktree (branch anterior), o hook não pode sair com erro,
    # senão `git worktree add` e `git checkout` acusam falha.
    return (f"{HOOK_START}\n"
            f'r=$(git rev-parse --show-toplevel 2>/dev/null) && [ -f "$r/{tools_rel()}/rogp_context.py" ] && '
            f'(python3 "$r/{tools_rel()}/rogp_context.py" autosetup --quiet >/dev/null 2>&1 &) || :\n'
            f"{HOOK_END}\n")


def hooks_dir():
    """Pasta dos hooks do projeto. A rota da máquina (portão local) também usa core.hooksPath e encadeia esta pasta."""
    values = git("config", "--type=path", "--get-all", "core.hooksPath").stdout.splitlines()
    configured = next((v for v in reversed(values) if v and not (ROOT / v / "gitconfig").is_file()), None)
    if configured:
        return None, configured
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()) / "hooks", None


def git_hooks(check=False):
    if not is_git():
        return [], ["Projeto sem Git: hooks post-merge/post-checkout não se aplicam; rode `setup` após atualizar o kit."]
    folder, configured = hooks_dir()
    block = git_hook_block()
    pending, notes = [], []
    if folder is None:
        target = ROOT / configured
        for name in GIT_HOOKS:
            path = target / name
            if not path.is_file() or block not in path.read_text(encoding="utf-8"):
                pending.append(f"core.hooksPath={configured}: acrescente o bloco rogp-context em {configured}/{name}")
        if pending:
            notes.append("Bloco a acrescentar (o kit não altera hooks versionados do projeto):\n" + block)
        return pending, notes
    for name in GIT_HOOKS:
        path = folder / name
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if block in current:
            continue
        if check:
            pending.append(f"Hook Git ausente: {name}")
            continue
        import re
        cleaned = re.sub(rf"{re.escape(HOOK_START)}.*?{re.escape(HOOK_END)}\n?", "", current, flags=re.S)
        text = (cleaned if cleaned.strip() else "#!/bin/sh\n") .rstrip("\n") + "\n" + block
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
        notes.append(f"Hook Git instalado: {name}")
    return pending, notes


def kit_manifest():
    """Pendências do manifesto <suporte>/.consumer-kit.json: ausente, inválido ou divergente.

    O manifesto lista as cópias intactas do kit (caminho relativo ao suporte → sha256);
    portões do projeto o leem para saber quais arquivos ainda são do kit.
    """
    import hashlib
    path = SUPPORT / MANIFEST
    hint = "rode setup_project.py (versionado) ou catalog/install_consumer.py (local) para regravá-lo"
    if not path.is_file():
        return [f"Manifesto do kit ausente: {rel(path)}; {hint}"]
    try:
        listed = json.loads(path.read_text(encoding="utf-8"))["files"]
        if not isinstance(listed, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return [f"Manifesto do kit inválido: {rel(path)}; {hint}"]
    changed = []
    for name, digest in sorted(listed.items()):
        target = SUPPORT / name
        if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            changed.append(name)
    if changed:
        shown = ", ".join(changed[:8]) + (f" e mais {len(changed) - 8}" if len(changed) > 8 else "")
        return [f"Manifesto do kit diverge da instalação ({shown}); {hint}"]
    return []


def _runtime_ok():
    """O venv atual codifica de verdade? (pega venv quebrado ou com versões trocadas)."""
    try:
        embed.smoke_test()
        return True
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return False


def local_gate(check, log):
    """Portão local (testes, lint, tipos, segurança): ferramentas, hooks pre-commit/pre-push e pendências."""
    report: dict = {"pending": [], "warnings": [], "done": []}
    if os.environ.get("ROGP_GATE", "").lower() in ("off", "0", "false"):
        report["warnings"].append("Portão local desligado por ROGP_GATE=off (uso só nos testes do kit): "
                                  "nada foi instalado nem conferido")
        return report
    verify = TOOLS / "verify.py"
    if not verify.is_file():
        report["pending"].append("Portão local ausente: copie tools/verify.py e tools/engine.json do kit (setup_project.py)")
        return report
    # O motor do portão é o da máquina, em outro processo. `check` não instala nada, nem o motor.
    environment = {**os.environ, **({"ROGP_GATE_NO_INSTALL": "1"} if check else {})}
    done = subprocess.run([sys.executable, "-B", str(verify), "check" if check else "setup", "--kit", "--json"], cwd=ROOT,
                          env=environment, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    for line in done.stderr.splitlines():
        log(line)
    try:
        found = json.loads(done.stdout)
        return {key: found[key] for key in report}
    except (ValueError, KeyError):
        lines = done.stderr.strip().splitlines()
        report["pending"].append("Portão local: " + (lines[0] if lines else f"verify.py saiu com {done.returncode}"))
        return report


def run(check=False, embeddings="auto", register=True, hooks=True, index=True, log=print, scope=None, gate=True):
    report = {"pending": [], "warnings": [], "done": []}
    if scope and not check:
        clients.scope(scope)
    if register:
        report["warnings"] += [f"Arquivo rastreado não alterado no escopo local: {name} (registre por PR)"
                               for name in clients.skipped()]
        if check:
            report["pending"] += clients.check()
        else:
            changed = clients.write()
            report["done"] += [f"Cliente configurado: {name}" for name in changed]
    if hooks:
        pending, notes = git_hooks(check)
        report["pending"] += pending
        report["done" if not check else "warnings"] += notes
    if gate:
        gate_report = local_gate(check, log)
        for key in ("pending", "warnings", "done"):
            report[key] += gate_report[key]
    wanted = embeddings == "on" or (embeddings == "auto" and not os.environ.get("CI")
                                    and os.environ.get("ROGP_CONTEXT_EMBEDDINGS", "").lower() not in ("off", "0", "false"))
    state = embed.status()
    report["embeddings"] = "required" if wanted else "off"
    if not wanted:
        if not state["available"]:
            report["warnings"].append("Busca semântica desligada: " + state["reason"] + ". A busca usa BM25.")
    elif check:
        # Embeddings pedidos: ausência ou falha é pendência, não aviso.
        if not state["available"]:
            report["pending"].append("Embeddings: " + state["reason"])
        else:
            try:
                embed.smoke_test()
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
                report["pending"].append(f"Embeddings: {error}")
    elif not state["available"] or not _runtime_ok():
        result = embed.install(log)
        if result["installed"]:
            report["done"].append(f"Embeddings instalados e testados: {result['model']} ({', '.join(result['packages'])})")
            report["reexec"] = True
        else:
            report["pending"].append("Embeddings não instalados: " + result["reason"]
                                     + " (use --embeddings off para seguir só com BM25)")
    if check:
        report["pending"] += kit_manifest()
    checked = catalog.check()
    report["pending"] += [f"Catálogo: {p}" for p in checked["problems"]]
    report["warnings"] += [f"Catálogo: {w}" for w in checked["warnings"]]
    if index and check and wanted and not report["pending"]:
        from .store import Index
        stats = Index().stats()
        if stats["chunks"] and stats["vectors"] < stats["chunks"]:
            report["pending"].append(f"Índice com {stats['vectors']} de {stats['chunks']} trechos vetorizados; rode `rogp_context.py setup`")
    if index and not check and not report.get("reexec"):
        from .store import Index
        try:
            stats = Index().refresh(embed_vectors=embed.status()["available"])
        except Exception as error:  # noqa: BLE001 — falha do índice vira pendência com o motivo
            report["pending"].append(f"Falha ao indexar: {type(error).__name__}: {error}")
            return report
        vectors = stats.get("vectors") or {}
        if wanted:
            current = Index().stats()
            if not vectors.get("available", False):
                report["pending"].append("Índice sem vetores: " + vectors.get("reason", embed.status()["reason"]))
            elif current["vectors"] < current["chunks"]:
                report["pending"].append(f"Índice com {current['vectors']} de {current['chunks']} trechos vetorizados")
        report["done"].append(f"Índice: {stats['chunks']} trechos ({vectors.get('embedded', 0)} vetores novos) em {stats['seconds']} s")
        report["index"] = stats
    return report


def autosetup(quiet=True):
    """Chamado pelos hooks do Git; evita execuções simultâneas por worktree."""
    lock = data_dir() / "autosetup.lock"
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < 600:
            return {"skipped": "outra execução em andamento"}
        lock.write_text(str(os.getpid()))
        report = run(check=False, embeddings="off", log=(lambda *_: None) if quiet else print)
        (data_dir() / "autosetup.json").write_text(json.dumps({"at": time.time(), **report}, default=str, ensure_ascii=False) + "\n")
        return report
    finally:
        lock.unlink(missing_ok=True)
