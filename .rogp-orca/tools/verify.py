#!/usr/bin/env python3
"""Portão local ROGP: testes, lint, tipos e segurança, sem GitHub Actions.

  python3 .rogp-orca/tools/verify.py                      # portão completo (o mesmo do pre-push)
  python3 .rogp-orca/tools/verify.py --stage pre-commit   # rápido: lint e segredos do que foi preparado
  python3 .rogp-orca/tools/verify.py plan                 # o que rodaria, sem executar
  python3 .rogp-orca/tools/verify.py check                # pendências (sai com 1 se houver)
  python3 .rogp-orca/tools/verify.py setup                # ferramentas fixadas, hooks Git e configs de lint
  python3 .rogp-orca/tools/verify.py status               # o último resultado vale para a árvore atual?
  python3 .rogp-orca/tools/verify.py heavy -- <comando>   # outra carga pesada, na mesma fila da máquina
  python3 .rogp-orca/tools/verify.py queue                # quem roda e quem espera a vez

Manual: procedures/LOCAL_GATE.md. Decisões: decisions/GATE-001-portao-local.md e GATE-006 (fila e prazos).
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    sys.dont_write_bytecode = True
    from local_gate.cli import main
    sys.exit(main())
