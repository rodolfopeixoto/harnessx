"""A vez das cargas pesadas: uma fila por usuário na máquina, comum a todos os projetos (GATE-006).

Cada participante tem um arquivo `<ordem>.turn` na pasta da fila e segura um flock nele enquanto existir. O
arquivo diz quem é e se espera ou roda; o flock diz se está vivo. Quem morre, inclusive com SIGKILL, solta o
flock pelo sistema, e o próximo que olhar a fila apaga o arquivo. Não há PID a conferir nem trava velha a
remover à mão. Leitura e mudança de estado acontecem com `mutex.lock`, segurado por instantes.

A ordem é a de chegada. Quem espera e parou de olhar a fila (processo suspenso) perde a preferência até voltar.
O limite de cargas é o de quem quer entrar: com 1, só entra com a máquina livre.

O descritor do flock não passa para os comandos: um serviço que sobrasse deles seguraria a vez. Só o guardião
(process.py) o recebe, até encerrar os órfãos de um portão que morreu.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import time

from . import env, limits as limiting, process

TOKEN = "ROGP_GATE_TURN"
POLL = 0.5
STALE = 30  # segundos sem olhar a fila até perder a preferência


def duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes}min{rest:02d}s" if minutes < 60 else f"{minutes // 60}h{minutes % 60:02d}min"


@contextmanager
def _mutex(folder):
    fd = os.open(folder / "mutex.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _alive(path):
    """Alguém segura o flock deste arquivo? Só com o mutex: o teste segura a trava por um instante."""
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def _scan(folder):
    """Participantes vivos em ordem de chegada; apaga os arquivos dos mortos. Só com o mutex."""
    found = []
    for path in sorted(folder.glob("*.turn")):
        if not _alive(path):
            path.unlink(missing_ok=True)
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            seen = path.stat().st_mtime
        except (OSError, ValueError):
            entry, seen = {}, 0
        # Vivo e ilegível conta como rodando: na dúvida, ninguém entra por cima.
        found.append({"state": "running", "pid": None, "project": "?", "root": "?", "command": "?", "since": seen,
                      "waited": 0, **entry, "path": path, "seen": seen})
    return found


def _project():
    """Nome do repositório e, numa worktree, o nome dela."""
    common = env.git("rev-parse", "--path-format=absolute", "--git-common-dir")
    path = Path(common.stdout.strip()) if common.returncode == 0 and common.stdout.strip() else None
    name = path.parent.name if path is not None and path.name == ".git" else env.ROOT.name
    return name if name == env.ROOT.name else f"{name} ({env.ROOT.name})"


class _Turn:
    def __init__(self, folder, command):
        self.info = {"state": "waiting", "pid": os.getpid(), "project": _project(), "root": str(env.ROOT),
                     "command": command, "since": time.time(), "waited": 0}
        with _mutex(folder):
            last = max((int(p.stem) for p in folder.glob("*.turn") if p.stem.isdigit()), default=0)
            self.path = folder / f"{max(time.time_ns(), last + 1):020d}.turn"
            self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            self.write()

    def write(self):
        data = json.dumps(self.info, ensure_ascii=False).encode()
        os.ftruncate(self.fd, 0)
        os.pwrite(self.fd, data, 0)

    def leave(self):
        """Solta a vez. Apagar com o flock ainda preso evita que outro veja um arquivo morto no meio."""
        if self.fd is None:
            return
        self.path.unlink(missing_ok=True)
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)
        self.fd = None


def _inherited():
    """A vez de quem chamou este processo (hook dentro de um comando que já a tem) ainda vale?"""
    token = os.environ.get(TOKEN)
    if not token:
        return False
    path = Path(token)
    if not path.is_file():
        return False
    with _mutex(path.parent):
        return _alive(path)


def _describe(entry, now):
    verb = "há" if entry["state"] == "running" else "espera há"
    return f"{entry['project']}, PID {entry['pid']}, {entry['command']}, {verb} {duration(now - entry['since'])}"


def _wait(turn, settings, say):
    """Espera a vez. Devolve False quando ela já é de um processo pai."""
    started, told = time.monotonic(), None
    while True:
        with _mutex(settings.dir):
            entries = [e for e in _scan(settings.dir) if e["path"] != turn.path]
            now = time.time()
            running = [e for e in entries if e["state"] == "running"]
            ahead = [e for e in entries if e["state"] == "waiting" and e["path"].name < turn.path.name
                     and now - e["seen"] < STALE]
            if len(running) < settings.slots and not ahead:
                if not turn.path.exists():
                    raise OSError(f"{turn.path} foi apagado durante a espera; rode de novo")
                turn.info.update(state="running", since=now, waited=round(time.monotonic() - started, 1))
                turn.write()
                break
            os.utime(turn.fd)
        if told is None and {e["pid"] for e in running} & process.ancestors(os.getpid()):
            return False  # o pai tem a vez, mas o ambiente se perdeu no caminho (env -i)
        if told is None or time.monotonic() - told >= settings.progress:
            told = time.monotonic()
            say(f"Aguardando a vez há {duration(told - started)} · posição {len(ahead) + 1} na fila · rodando: "
                + ("; ".join(_describe(e, now) for e in running) or "ninguém, a vez está passando"))
        time.sleep(POLL)
    if told is not None:
        say(f"Vez obtida depois de {duration(time.monotonic() - started)} na fila.")
    return True


@contextmanager
def hold(command, settings, say, queued=True):
    """Roda o bloco com a vez, prioridade baixa e limite de paralelismo. Entrega os segundos de fila.

    `queued=False` (pre-commit) dispensa a fila e mantém o resto. Uma chamada aninhada usa a vez de quem chamou.
    """
    before = dict(os.environ)
    turn = None
    try:
        process.low_priority()
        if queued and not _inherited():
            try:
                settings.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                turn = _Turn(settings.dir, command)
                if not _wait(turn, settings, say):
                    turn.leave()
                    turn = None
            except OSError as error:
                raise OSError(f"fila do portão indisponível em {settings.dir}: {error}. Libere a pasta ou aponte "
                              "outra em ROGP_GATE_LOCK_DIR, a mesma para todos os projetos") from error
        if turn:
            os.environ[TOKEN] = str(turn.path)
        for name, value in limiting.parallel_env(settings.jobs).items():
            os.environ.setdefault(name, value)
        with process.guarded(settings.grace, turn.fd if turn else None):
            yield turn.info["waited"] if turn else 0
    finally:
        if turn:
            turn.leave()
        for name in set(os.environ) - set(before):
            del os.environ[name]
        os.environ.update(before)


def snapshot(settings):
    """Estado da fila para `verify.py queue`. Não cria a pasta."""
    entries = []
    if settings.dir.is_dir():
        with _mutex(settings.dir):
            entries = _scan(settings.dir)
    now = time.time()
    rows = [{**{k: e[k] for k in ("state", "pid", "project", "root", "command")},
             "seconds": round(now - e["since"], 1), "waited_seconds": e["waited"]} for e in entries]
    return {"dir": str(settings.dir), "slots": settings.slots,
            "running": [r for r in rows if r["state"] == "running"],
            "waiting": [r for r in rows if r["state"] == "waiting"]}


def render(state):
    lines = [f"Fila em {state['dir']} · até {state['slots']} carga(s) por vez"]
    for title, key in (("Rodando", "running"), ("Esperando", "waiting")):
        lines.append(f"{title}: {len(state[key])}" if state[key] else f"{title}: ninguém")
        for number, row in enumerate(state[key], 1):
            prefix = f"{number}." if key == "waiting" else "-"
            waited = f" (esperou {duration(row['waited_seconds'])})" if row["waited_seconds"] >= 1 else ""
            lines.append(f"  {prefix} {row['project']} · PID {row['pid']} · {row['command']} · "
                         f"{duration(row['seconds'])}{waited}")
    return "\n".join(lines)
