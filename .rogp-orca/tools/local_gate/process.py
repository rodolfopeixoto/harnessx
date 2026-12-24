"""Processos do portão: cada comando num grupo próprio, com prazo, sinais e limpeza de órfãos.

Todo comando roda numa sessão nova. Quando o prazo vence, ou chega Ctrl-C, TERM ou HUP, o grupo inteiro
recebe TERM e, depois da tolerância, KILL, junto com os descendentes que tenham saído do grupo.

SIGKILL não pode ser tratado por quem o recebe. Para esse caso há um guardião: um processo pequeno, em outra
sessão, ligado ao portão por um pipe. Se o portão morre, o pipe fecha e o guardião encerra o comando em
andamento. Ele também segura o descritor da vez (turns.py) até terminar, para a próxima carga não começar
junto com os órfãos da anterior. É este mesmo arquivo, executado como script: por isso não importa nada do pacote.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import signal
import subprocess
import sys
import tempfile
import time

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
TIMEOUT_CODE = 124


class Limit:
    """Prazo em andamento."""

    def __init__(self, kind, seconds):
        self.kind, self.seconds, self.at = kind, seconds, time.monotonic() + seconds

    def expired(self):
        return time.monotonic() >= self.at


class Expired(Exception):
    def __init__(self, limit, output=""):
        super().__init__(f"prazo {limit.kind} de {limit.seconds:g}s vencido")
        self.limit, self.output = limit, output


class Interrupted(BaseException):
    """Sinal recebido. Não herda de Exception para nenhum `except` de passo o engolir."""

    def __init__(self, signum):
        super().__init__(signal.Signals(signum).name)
        self.signum = signum


_limits: list = []
_guard = None
_grace = 10.0
_busy = 0            # maior que zero: trecho que não pode ser cortado por um sinal
_pending = None      # sinal recebido nesse trecho
_interrupted = False


@contextmanager
def deadline(kind, seconds):
    limit = Limit(kind, seconds)
    _limits.append(limit)
    try:
        yield limit
    finally:
        _limits.remove(limit)


# ------------------------------------------------------------------ sinais
def _on_signal(signum, _frame):
    global _pending, _interrupted
    if _interrupted:
        return  # já está encerrando: um segundo Ctrl-C não pode interromper a limpeza
    if _busy:
        _pending = _pending or signum
        return
    _interrupted = True
    raise Interrupted(signum)


@contextmanager
def _uncut():
    """Adia o sinal até o fim do trecho."""
    global _busy, _pending
    _busy += 1
    try:
        yield
    finally:
        _busy -= 1
        if not _busy and _pending:
            signum, _pending = _pending, None
            _on_signal(signum, None)


@contextmanager
def signals():
    """Ctrl-C, TERM e HUP viram Interrupted. Sinal ignorado por quem chamou (nohup) continua ignorado."""
    global _interrupted, _pending
    previous = {}
    for signum in SIGNALS:
        if signal.getsignal(signum) != signal.SIG_IGN:
            previous[signum] = signal.signal(signum, _on_signal)
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        _interrupted, _pending = False, None


# ------------------------------------------------------------------ encerramento
def table():
    """{pid: (pai, grupo, início)} de todos os processos; vazio quando não há `ps`."""
    # Um -o por coluna: no ps do macOS, o que vem depois do primeiro `=` é título.
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid=", "-o", "lstart="],
                                capture_output=True, text=True, errors="replace", timeout=10,
                                env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in listed.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and all(p.isdigit() for p in parts[:3]):
            found[int(parts[0])] = (int(parts[1]), int(parts[2]), parts[3])
    return found


def ancestors(pid):
    processes, found = table(), set()
    while pid in processes and pid not in found:
        found.add(pid)
        pid = processes[pid][0]
    return found


def _strays(leader):
    """Descendentes de `leader` fora do grupo dele, com a hora de início (um PID pode ser reaproveitado)."""
    processes = table()
    family, grew = {leader}, True
    while grew:
        children = {pid for pid, (parent, _, _) in processes.items() if parent in family}
        grew = not children <= family
        family |= children
    return {pid: processes[pid][2] for pid in family if pid in processes and processes[pid][1] != leader}


def _still(strays):
    if not strays:
        return {}
    processes = table()
    return {pid: start for pid, start in strays.items() if pid in processes and processes[pid][2] == start}


def _group_alive(group):
    try:
        os.killpg(group, 0)
        return True
    except OSError:  # ESRCH, ou EPERM no macOS quando só restam zumbis
        return False


def _send(group, strays, signum):
    try:
        os.killpg(group, signum)
    except OSError:
        pass
    for pid in strays:
        try:
            os.kill(pid, signum)
        except OSError:
            pass


def terminate(group, grace, reap=lambda: None):
    """TERM no grupo e nos descendentes que saíram dele; depois da tolerância, KILL no que sobrou."""
    strays = _strays(group)
    _send(group, strays, signal.SIGTERM)
    _send(group, strays, signal.SIGCONT)  # processo parado só trata o TERM depois de continuar
    end = time.monotonic() + grace
    while time.monotonic() < end:
        reap()
        if not _group_alive(group):
            strays = _still(strays)
            if not strays:
                return
            time.sleep(0.2)
        time.sleep(0.05)
    strays = _still({**strays, **_strays(group)})
    _send(group, strays, signal.SIGKILL)
    end = time.monotonic() + 5
    while time.monotonic() < end:
        reap()
        if not _group_alive(group):
            return
        time.sleep(0.05)


# ------------------------------------------------------------------ guardião
class _Guard:
    def __init__(self, grace, fd):
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", os.path.abspath(__file__), str(grace)], stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.sep, start_new_session=True,
            pass_fds=() if fd is None else (fd,))

    def watch(self, group):
        try:
            os.write(self.process.stdin.fileno(), f"{group}\n".encode())
        except OSError:
            pass  # guardião morto: o portão segue, só sem a proteção contra SIGKILL

    def close(self):
        self.watch(0)
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


@contextmanager
def guarded(grace, fd=None):
    """Liga o guardião e a tolerância. `fd` é o descritor da vez, que o guardião segura junto com o portão."""
    global _guard, _grace
    before = _guard, _grace
    with _uncut():
        _guard, _grace = _Guard(grace, fd), grace
        mine = _guard
    try:
        yield
    finally:
        with _uncut():
            _guard, _grace = before
            mine.close()


def _guardian(grace):
    for signum in SIGNALS:
        signal.signal(signum, signal.SIG_IGN)
    group, pending = 0, b""
    while True:
        data = os.read(0, 4096)
        if not data:
            break
        *lines, pending = (pending + data).split(b"\n")
        if lines:
            group = int(lines[-1])
    if group:
        terminate(group, grace)


# ------------------------------------------------------------------ prioridade
def low_priority():
    """CPU (nice 10) e, no Linux com `ionice`, disco no nível mais baixo do best-effort. Vale para este processo
    e os filhos. Não acumula numa chamada aninhada."""
    try:
        if os.getpriority(os.PRIO_PROCESS, 0) < 10:
            os.setpriority(os.PRIO_PROCESS, 0, 10)
    except OSError:
        pass
    if sys.platform.startswith("linux"):
        pid = str(os.getpid())
        try:
            current = subprocess.run(["ionice", "-p", pid], capture_output=True, text=True, timeout=10).stdout
            if not current.startswith("idle"):  # quem chamou já pediu menos ainda
                subprocess.run(["ionice", "-c", "2", "-n", "7", "-p", pid], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass


def _session_nice(pid):
    """Com autogroup, o Linux reparte a CPU por sessão e ignora o nice entre sessões: a nova precisa do dela."""
    try:
        nice = os.getpriority(os.PRIO_PROCESS, 0)
        if nice > 0:
            with open(f"/proc/{pid}/autogroup", "w", encoding="ascii") as stream:
                stream.write(str(nice))
    except OSError:
        pass


# ------------------------------------------------------------------ execução
def _open_sink(sink):
    if sink is not None:
        try:
            return open(sink, "ab+")
        except OSError:
            pass  # quem grava o log do passo relata a falha
    return tempfile.TemporaryFile()


def _read(stream, start=0):
    if stream is None:
        return ""
    stream.seek(start)
    return stream.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


def run(argv, cwd=None, env=None, input_text=None, merge=False, sink=None, inherit=False):
    """Como subprocess.run com texto, num grupo próprio e dentro dos prazos ativos (Expired quando vencem).

    A saída vai para arquivo, não para pipe: um neto que segura a saída não prende o portão, e o que já saiu
    fica guardado. `merge` junta stderr em stdout, `sink` é o arquivo que recebe essa saída, e `inherit` usa a
    entrada e a saída de quem chamou.
    """
    limit = min(_limits, key=lambda item: item.at, default=None)
    if limit and limit.expired():
        raise Expired(limit)
    out = err = source = None
    start = 0
    try:
        if not inherit:
            out = _open_sink(sink)
            start = out.seek(0, os.SEEK_END)
            err = None if merge else tempfile.TemporaryFile()
        if input_text is not None:
            source = tempfile.TemporaryFile()
            source.write(input_text.encode("utf-8", errors="surrogateescape"))
            source.seek(0)
        # A sessão nova não tem terminal: ler do terminal de quem chamou daria erro.
        stdin = source or (None if inherit and not _tty(0) else subprocess.DEVNULL)
        child = None
        try:
            with _uncut():
                child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=out,
                                         stderr=subprocess.STDOUT if merge else err, start_new_session=True)
                if _guard:
                    _guard.watch(child.pid)
                _session_nice(child.pid)
            child.wait(None if limit is None else max(0.0, limit.at - time.monotonic()))
            with _uncut():
                _sweep(child.pid)
        except subprocess.TimeoutExpired:
            with _uncut():
                terminate(child.pid, _grace, child.poll)
            raise Expired(limit, _read(out, start) + _read(err)) from None
        except BaseException:
            if child is not None:
                with _uncut():
                    terminate(child.pid, _grace, child.poll)
            raise
        finally:
            if _guard and child is not None:
                _guard.watch(0)
        return subprocess.CompletedProcess(argv, child.returncode, _read(out, start), _read(err))
    finally:
        for stream in (out, err, source):
            if stream is not None:
                stream.close()


def _tty(fd):
    try:
        return os.isatty(fd)
    except OSError:
        return False


def _sweep(group):
    """O comando terminou: o que ele deixou em segundo plano no grupo tem 1 s para sair sozinho."""
    end = time.monotonic() + 1
    while _group_alive(group):
        if time.monotonic() >= end:
            terminate(group, min(_grace, 5))
            return
        time.sleep(0.02)


if __name__ == "__main__":
    _guardian(float(sys.argv[1]))
