"""Limites do portão: vez na máquina, prazos e paralelismo (`queue` e `limits` do gate.json).

As variáveis ROGP_GATE_LOCK_DIR, ROGP_GATE_SLOTS e ROGP_GATE_JOBS valem mais que o gate.json: servem
para a política da máquina, igual em todos os projetos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

QUEUE_KEYS = ("dir", "slots", "progress_seconds")
LIMIT_KEYS = ("step_seconds", "total_seconds", "steps", "grace_seconds", "jobs")


def default_dir() -> Path:
    """Pasta da fila, única por usuário na máquina. Usa a pasta pessoal do cadastro do sistema, não HOME nem
    XDG_STATE_HOME: sessões com essas variáveis diferentes teriam filas separadas sem ninguém notar."""
    try:
        import pwd
        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        home = Path.home()
    return home / ".local/state/rogp-gate"


def cpus():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:  # macOS
        return os.cpu_count() or 1


@dataclass(frozen=True)
class Limits:
    dir: Path = field(default_factory=default_dir)
    slots: int = 1
    progress: float = 30
    step: float = 3600
    total: float = 7200
    steps: dict = field(default_factory=dict)
    grace: float = 10
    jobs: int = 1


def _section(config, name, keys):
    section = config.get(name, {})
    if not isinstance(section, dict):
        raise ValueError(f"gate.json: {name} deve ser um objeto")
    unknown = sorted(set(section) - set(keys))
    if unknown:
        raise ValueError(f"gate.json: {name} não tem {', '.join(unknown)} (use {', '.join(keys)})")
    return section


def _seconds(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1e7:
        raise ValueError(f"{name} deve ser um número de segundos maior que zero")
    return value


def _count(value, name):
    try:
        number = int(value) if isinstance(value, str) else value
    except ValueError:
        number = None
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError(f"{name} deve ser um inteiro maior que zero")
    return number


def load(config, environ=None) -> Limits:
    environ = os.environ if environ is None else environ
    queue = _section(config, "queue", QUEUE_KEYS)
    limits = _section(config, "limits", LIMIT_KEYS)

    def pick(variable, section, key, prefix, default):
        if environ.get(variable):
            return environ[variable], variable
        return section.get(key, default), f"gate.json: {prefix}.{key}"

    folder, source = pick("ROGP_GATE_LOCK_DIR", queue, "dir", "queue", str(default_dir()))
    if not isinstance(folder, str) or not Path(folder).expanduser().is_absolute():
        raise ValueError(f"{source} deve ser um caminho absoluto ou começar com ~")
    slots = _count(*pick("ROGP_GATE_SLOTS", queue, "slots", "queue", 1))
    # Metade dos núcleos, repartida entre as cargas simultâneas: sobra máquina para quem mais a usa.
    jobs = _count(*pick("ROGP_GATE_JOBS", limits, "jobs", "limits", max(1, cpus() // (2 * slots))))
    steps = limits.get("steps", {})
    if not isinstance(steps, dict):
        raise ValueError("gate.json: limits.steps deve ser um objeto {\"id do passo\": segundos}")
    return Limits(
        dir=Path(folder).expanduser(), slots=slots, jobs=jobs,
        progress=_seconds(queue.get("progress_seconds", Limits.progress), "gate.json: queue.progress_seconds"),
        step=_seconds(limits.get("step_seconds", Limits.step), "gate.json: limits.step_seconds"),
        total=_seconds(limits.get("total_seconds", Limits.total), "gate.json: limits.total_seconds"),
        grace=_seconds(limits.get("grace_seconds", Limits.grace), "gate.json: limits.grace_seconds"),
        steps={k: _seconds(v, f"gate.json: limits.steps[{k}]") for k, v in steps.items()})


def parallel_env(jobs):
    """Limite para as ferramentas que o leem do ambiente. Só entram variáveis que não atropelam uma escolha do
    projeto sobre testes: VITEST_MAX_WORKERS e PARALLEL_WORKERS (Rails) ficam de fora porque valem mais que a
    configuração e religariam o paralelismo de uma suíte declarada como serial. O projeto pode usar
    $ROGP_GATE_JOBS no próprio comando."""
    names = ("ROGP_GATE_JOBS", "GOMAXPROCS", "RAYON_NUM_THREADS", "CARGO_BUILD_JOBS", "RUST_TEST_THREADS",
             "PYTEST_XDIST_AUTO_NUM_WORKERS")
    return {name: str(jobs) for name in names}
