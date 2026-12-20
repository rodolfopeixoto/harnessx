#!/usr/bin/env python3
"""Contexto dinâmico, medidor, checkpoint com evidência, handoff e memória do projeto.

Mesma interface para pessoas, hooks dos clientes e o servidor MCP. Exemplos:

  python3 .rogp-orca/tools/rogp_context.py search "como publicar no canal"
  python3 .rogp-orca/tools/rogp_context.py pack corrigir-bug --goal "Falha no login"
  python3 .rogp-orca/tools/rogp_context.py meter
  python3 .rogp-orca/tools/rogp_context.py checkpoint --step "..." --verification "..." --next "..."
  python3 .rogp-orca/tools/rogp_context.py handoff check
  python3 .rogp-orca/tools/rogp_context.py dream
  python3 .rogp-orca/tools/rogp_context.py setup --check
"""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def _reexec_in_runtime():
    """Usa o Python do ambiente de embeddings quando ele existe neste computador."""
    if os.environ.get("ROGP_CONTEXT_NO_VENV") or os.environ.get("ROGP_CONTEXT_EMBEDDINGS", "").lower() in ("off", "0", "false"):
        return
    home = os.environ.get("ROGP_CONTEXT_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "rogp-context")
    python = Path(home) / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not (Path(home) / "runtime.json").is_file() or not python.exists():
        return
    if Path(sys.prefix).resolve() == (Path(home) / "venv").resolve():
        return
    os.environ["ROGP_CONTEXT_NO_VENV"] = "1"
    os.execv(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]])


if __name__ == "__main__":
    _reexec_in_runtime()
    sys.path.insert(0, str(HERE))
    sys.dont_write_bytecode = True
    from context_engine.cli import main
    sys.exit(main())
