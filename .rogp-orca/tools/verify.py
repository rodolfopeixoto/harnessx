#!/usr/bin/env python3
"""Lançador do portão local ROGP: acha, confere e executa o motor ativo desta máquina.

  python3 .rogp-orca/tools/verify.py                      # portão completo (o mesmo do pre-push)
  python3 .rogp-orca/tools/verify.py --stage pre-commit   # rápido: lint e segredos do que foi preparado
  python3 .rogp-orca/tools/verify.py plan | check | setup | status | queue
  python3 .rogp-orca/tools/verify.py heavy -- <comando>   # outra carga pesada, na mesma fila da máquina
  python3 .rogp-orca/tools/verify.py machine status       # versão ativa e versões instaladas
  python3 .rogp-orca/tools/verify.py machine install      # instala a versão fixada (ou a da máquina, se mais nova)
  python3 .rogp-orca/tools/verify.py machine rollback     # volta à versão anterior
  python3 .rogp-orca/tools/verify.py machine projects DIR # o que cada hook de cada worktree executa

O motor (`local_gate`) não fica no projeto: há uma instalação por usuário, com versões lado a lado, e todas as
worktrees usam a ativa. Este arquivo só lê o ponteiro, confere o sha256 da versão e troca de processo para ela.
Manual: procedures/LOCAL_GATE.md. Decisão: decisions/GATE-007-motor-unico.md.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

LAUNCHER = 1  # protocolo entre o lançador e o motor; o da máquina só é trocado por um igual ou mais novo
PACKAGE = "local_gate"
SOURCE = "https://github.com/rodolfopeixoto/rogp-templates.git"
SOURCE_PATH = f"base/tools/{PACKAGE}"
ENGINE_ID = re.compile(r"[0-9]+(?:\.[0-9]+)+-[0-9a-f]{16}")
OWN = ("status", "install", "activate", "rollback")


class EngineError(Exception):
    """Motor ausente, corrompido ou impossível de instalar."""


def home() -> Path:
    """Instalação única por usuário. Usa a pasta pessoal do cadastro do sistema, não HOME: sessões com HOME
    diferente teriam motores diferentes sem ninguém notar."""
    override = os.environ.get("ROGP_GATE_ENGINE_HOME")
    if override:
        return Path(override).absolute()
    try:
        import pwd
        base = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        base = Path.home()
    return base / ".local/share/rogp-gate"


def read_package(folder: Path, bytecode=False) -> dict[str, bytes]:
    """Conteúdo do motor. Link simbólico é recusado: o conteúdo não estaria sob a conferência. `bytecode` inclui
    __pycache__: numa versão instalada ele não existe, e o Python executaria um .pyc plantado."""
    files = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            raise EngineError(f"link simbólico dentro do motor: {path}")
        if path.is_file() and (bytecode or "__pycache__" not in path.relative_to(folder).parts):
            files[name] = path.read_bytes()
    return files


def digest(files: dict[str, bytes]) -> str:
    listing = "".join(f"{name}\0{sha256(data).hexdigest()}\n" for name, data in sorted(files.items()))
    return sha256(listing.encode()).hexdigest()


def package_version(files: dict[str, bytes]) -> str:
    found = re.search(rb'(?m)^VERSION = "([0-9]+(?:\.[0-9]+)+)"', files.get("__init__.py", b""))
    if not found:
        raise EngineError("o motor não declara a própria versão")
    return found.group(1).decode()


def state(root: Path) -> dict:
    """Ponteiro da versão ativa. Sem arquivo: {}. Ilegível: erro, nunca "sem motor"."""
    path = root / "active.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise EngineError(f"ponteiro da versão ativa ilegível ({path}): {error}") from error
    names = [data.get("active"), *data.get("previous", [])] if isinstance(data, dict) else [None]
    if not all(isinstance(name, str) and ENGINE_ID.fullmatch(name) for name in names):
        raise EngineError(f"ponteiro da versão ativa inválido: {path}")
    return data


def installed(root: Path) -> list[str]:
    folder = root / "versions"
    return sorted(p.name for p in folder.iterdir() if ENGINE_ID.fullmatch(p.name)) if folder.is_dir() else []


def verified(root: Path, engine: str) -> Path:
    """Pasta da versão, depois de conferir todos os arquivos contra o identificador dela."""
    folder = root / "versions" / engine
    if not (folder / PACKAGE).is_dir():
        raise EngineError(f"a versão {engine} não está instalada em {root}")
    files = read_package(folder / PACKAGE, bytecode=True)
    if digest(files)[:16] != engine.rsplit("-", 1)[1]:
        raise EngineError(f"motor corrompido: {folder} {_difference(folder, files)}")
    return folder


def _difference(folder, files):
    try:
        listed = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return "não confere com o sha256 da versão"
    current = {name: sha256(data).hexdigest() for name, data in files.items()}
    names = sorted(n for n in set(listed) | set(current) if listed.get(n) != current.get(n))
    return f"tem arquivo alterado, a mais ou a menos: {', '.join(names[:5])}" if names else "não confere com o sha256"


@contextmanager
def locked(root: Path):
    import fcntl
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "lock", "a", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def replace(path: Path, data: bytes, mode=0o644):
    """Escrita atômica: quem lê vê o arquivo antigo ou o novo, nunca um pedaço."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def store(root: Path, files: dict[str, bytes]) -> str:
    """Grava uma versão ao lado das outras. A pasta aparece pronta, por rename, e nunca é editada depois."""
    engine = f"{package_version(files)}-{digest(files)[:16]}"
    versions = root / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    final = versions / engine
    try:
        verified(root, engine)
        return engine
    except EngineError:
        pass
    stage = Path(tempfile.mkdtemp(dir=versions, prefix=".nova-"))
    try:
        for name, data in files.items():
            path = stage / PACKAGE / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o444)
        listed = {name: sha256(data).hexdigest() for name, data in sorted(files.items())}
        (stage / "manifest.json").write_text(json.dumps({"id": engine, "digest": digest(files), "files": listed},
                                                        indent=2) + "\n", encoding="utf-8")
        stage.chmod(0o755)
        if final.exists():
            # Corrompida: sai do caminho inteira. Quem já a executa segue com os arquivos que abriu.
            final.rename(versions / f".corrompida-{engine}-{os.getpid()}-{os.urandom(3).hex()}")
        stage.rename(final)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    for folder in (final / PACKAGE, *(p for p in (final / PACKAGE).rglob("*") if p.is_dir())):
        folder.chmod(0o555)
    verified(root, engine)
    return engine


def activate(root: Path, engine: str):
    """Troca atômica do ponteiro. Execuções em andamento não o leem de novo."""
    verified(root, engine)
    try:
        current = state(root)
    except EngineError:
        current = {}  # ponteiro estragado: esta ativação o conserta, sem a lista de versões anteriores
    if current.get("active") == engine:
        return
    history = [name for name in [current.get("active"), *current.get("previous", [])] if name and name != engine]
    _point(root, engine, history)


def rollback(root: Path) -> str:
    history = state(root).get("previous", [])
    if not history:
        raise EngineError("não há versão anterior registrada")
    verified(root, history[0])
    _point(root, history[0], history[1:])
    return history[0]


def _point(root, engine, history):
    replace(root / "active.json", (json.dumps({"active": engine, "previous": history}, indent=2) + "\n").encode())


# ------------------------------------------------------------------ instalação a partir da versão fixada
def pin(folder: Path) -> dict | None:
    """`engine.json` ao lado do lançador: versão do kit e sha256 do motor inteiro."""
    try:
        data = json.loads((folder / "engine.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise EngineError(f"engine.json ilegível em {folder}: {error}") from error
    if (not isinstance(data, dict) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", str(data.get("kit")))
            or not re.fullmatch(r"[0-9a-f]{64}", str(data.get("digest")))):
        raise EngineError(f"engine.json inválido em {folder}: esperado `kit` (vX.Y.Z) e `digest` (sha256)")
    return data


def _release(wanted):
    return tuple(int(part) for part in wanted["kit"][1:].split("."))


def _plain_env():
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LC_ALL": "C"}


def fetch(wanted: dict) -> dict[str, bytes]:
    """Baixa a tag fixada pelo Git. O conteúdo ainda não é confiável: quem chama confere o sha256."""
    source = os.environ.get("ROGP_GATE_SOURCE") or SOURCE
    environment = {**_plain_env(), "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -oBatchMode=yes"}
    with tempfile.TemporaryDirectory(prefix="rogp-gate-") as work:
        def git(*args):
            return subprocess.run(["git", "-C", work, "-c", "core.hooksPath=/dev/null", *args], env=environment,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=180, check=True).stdout
        try:
            git("init", "-q")
            git("fetch", "-q", "--depth", "1", "--no-tags", source, f"refs/tags/{wanted['kit']}")
            bundle = git("archive", "--format=tar", "FETCH_HEAD", SOURCE_PATH)
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise EngineError(f"não foi possível baixar {wanted['kit']} de {source}: "
                              f"{detail[-1] if detail else error}") from error
        except (OSError, subprocess.TimeoutExpired) as error:
            raise EngineError(f"não foi possível baixar {wanted['kit']} de {source}: {error}") from error
    files = {}
    with tarfile.open(fileobj=io.BytesIO(bundle)) as archive:
        for entry in archive:
            stream = archive.extractfile(entry) if entry.isfile() else None
            if stream and entry.name.startswith(SOURCE_PATH + "/"):
                files[entry.name[len(SOURCE_PATH) + 1:]] = stream.read()
    return files


def install(root: Path, folders: list[Path], log) -> str:
    """Instala e ativa a versão fixada: do checkout do kit ao lado do lançador, ou baixada da tag."""
    wanted, folder = next(((found, f) for f in folders if (found := pin(f))), (None, None))
    # O projeto não é atualizado a cada versão do motor: a que ele fixa não pode rebaixar a máquina. Um checkout do kit,
    # com o motor ao lado, continua mandando na própria versão.
    machine = pin(root / "bin")
    if wanted and machine and not (folder / PACKAGE / "cli.py").is_file() and _release(machine) > _release(wanted):
        wanted, folder = machine, root / "bin"
    if wanted is None or folder is None:
        raise EngineError("nenhum engine.json aqui diz qual versão instalar; rode o comando num checkout do kit "
                          "rogp-templates: python3 base/tools/verify.py machine install")
    beside = folder / PACKAGE
    files = read_package(beside) if (beside / "cli.py").is_file() else _stored(root, wanted)
    if digest(files) != wanted["digest"]:
        log(f"rogp-gate: instalando o motor {wanted['kit']} em {root}")
        files = fetch(wanted)
        if digest(files) != wanted["digest"]:
            raise EngineError(f"o motor baixado de {wanted['kit']} não confere com o sha256 fixado em engine.json "
                              f"(esperado {wanted['digest'][:16]}, veio {digest(files)[:16]}); nada foi instalado")
    with locked(root):
        engine = store(root, files)
        activate(root, engine)
        replace(root / "bin/engine.json", (json.dumps(wanted, indent=2) + "\n").encode())
    return engine


def _stored(root, wanted):
    """Conteúdo da versão fixada, se ela já está instalada e íntegra: dispensa a rede."""
    for engine in installed(root):
        if engine.endswith("-" + wanted["digest"][:16]):
            try:
                return read_package(verified(root, engine) / PACKAGE)
            except EngineError:
                pass
    return {}


# ------------------------------------------------------------------ execução
def toplevel(folder: Path, inherit=False):
    """Raiz da worktree. Num hook (`inherit`) vale o GIT_DIR que o Git passou."""
    try:
        found = subprocess.run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"], capture_output=True,
                               text=True, env=None if inherit else _plain_env())
    except OSError:
        return None
    return Path(found.stdout.strip()).resolve() if found.returncode == 0 and found.stdout.strip() else None


def project_of(me: Path, root: Path, args: list[str]) -> Path | None:
    override = os.environ.get("ROGP_GATE_ROOT")
    if override:
        return Path(override).resolve()
    if me.is_relative_to(root.resolve()):
        return toplevel(Path.cwd(), inherit=args[:1] == ["hook"]) or (None if args[:1] == ["hook"] else Path.cwd())
    support = me.parent.parent
    return toplevel(me.parent) or (support.parent if support.name == ".rogp-orca" else support)


def command(folder: Path, project, args):
    return [sys.executable, "-B", str(folder / PACKAGE), *(["--root", str(project)] if project else []), *args]


def chosen(root: Path) -> str | None:
    """Versão desta execução. Um portão em andamento fixa a sua para os comandos que ele mesmo dispara."""
    held = os.environ.get("ROGP_GATE_ENGINE", "")
    if ENGINE_ID.fullmatch(held) and (root / "versions" / held).is_dir():
        return held
    return state(root).get("active")


def refresh(root: Path, project):
    """O motor ativo grava o lançador e os hooks da máquina."""
    engine = state(root)["active"]
    done = subprocess.run(command(verified(root, engine), project, ["machine", "refresh"]),
                          env={**os.environ, "ROGP_GATE_ENGINE": engine})
    if done.returncode:
        raise EngineError("o motor foi ativado, mas não conseguiu gravar o lançador e os hooks da máquina")


def manage(action, rest, root, folders, project):
    """Comandos que precisam funcionar mesmo com o motor ativo ausente ou corrompido."""
    if action == "status":
        current, code = state(root), 0
        print(f"Motor do portão em {root}")
        for engine in installed(root):
            try:
                verified(root, engine)
                note = "íntegro"
            except EngineError as error:
                note, code = f"CORROMPIDO ({error})", 1
            mark = "ativa   " if engine == current.get("active") else "        "
            print(f"  {mark} {engine}  {note}")
        if current.get("active") not in installed(root):
            print("  nenhuma versão ativa instalada: rode `machine install`")
            code = 1
        print(f"Anterior (rollback): {(current.get('previous') or ['nenhuma'])[0]}")
        return code
    if action == "install":
        engine = install(root, folders, _log)
    elif action == "activate":
        if len(rest) != 1 or not ENGINE_ID.fullmatch(rest[0]):
            raise EngineError(f"informe uma versão instalada: {', '.join(installed(root)) or 'nenhuma'}")
        engine = rest[0]
        with locked(root):
            activate(root, engine)
    else:
        with locked(root):
            engine = rollback(root)
    refresh(root, project)
    print(f"Motor ativo: {engine}")
    return 0


def _log(message):
    print(message, file=sys.stderr, flush=True)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    me = Path(__file__).resolve()
    if args[:1] == ["--for"]:  # um hook antigo chamou o verify.py da worktree: a raiz é a dele
        me, args = Path(args[1]).resolve(), args[2:]
    root = home()
    project = project_of(me, root, args)
    folders = [me.parent]
    if project:
        folders += [project / ".rogp-orca/tools", project / "base/tools", project / "tools"]
    folders.append(root / "bin")
    try:
        if args[:1] == ["machine"] and args[1:2] and args[1] in OWN:
            return manage(args[1], args[2:], root, folders, project)
        engine = chosen(root)
        if engine is None:
            if os.environ.get("ROGP_GATE_NO_INSTALL"):
                raise EngineError(f"motor não instalado em {root}")
            engine = install(root, folders, _log)
            refresh(root, project)
        folder = verified(root, engine)
    except (EngineError, OSError) as error:
        _log(f"rogp-gate: REPROVADO: {error}. O portão não foi executado.\n"
             "Conserte com `verify.py machine install` (reinstala a versão fixada) ou `verify.py machine rollback` "
             "(volta à anterior). Manual: procedures/LOCAL_GATE.md#motor-único-da-máquina")
        return 1
    # O caminho é o da versão, não o do ponteiro: trocar a ativa não muda esta execução nem as filhas dela.
    os.environ["ROGP_GATE_ENGINE"] = engine
    sys.stdout.flush()
    argv = command(folder, project, args)
    os.execv(argv[0], argv)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
