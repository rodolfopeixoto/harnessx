"""Dependências do projeto (node_modules, venv, gems, módulos Go e crates) que os passos do plano usam.

O portão confere antes das etapas. Falta alguma: para ali e diz o comando exato, com o lockfile congelado, em
vez de reprovar cada passo com "comando não encontrado". Só entra o que o plano usa: o texto dos comandos
(gate.json, Makefile, scripts do package.json) é seguido com `cd`, `-C` e `--prefix`, para achar em que pasta o
gerenciador roda. Um comando que instala as próprias dependências dispensa a pasta dele, e um script do projeto
não é lido por dentro: `deps.paths` no gate.json declara as pastas que ele usa.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from . import env, gitenv, process

NODE_LOCKS = ("pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb", "package-lock.json", "npm-shrinkwrap.json")
PYTHON_LOCKS = {"uv.lock": "uv sync --frozen", "poetry.lock": "POETRY_VIRTUALENVS_IN_PROJECT=true poetry install",
                "pdm.lock": "pdm sync", "Pipfile.lock": "PIPENV_VENV_IN_PROJECT=1 pipenv sync --dev"}
REQUIREMENTS = ("requirements.txt", "requirements-dev.txt")
FILES = {"node": NODE_LOCKS, "python": (*PYTHON_LOCKS, *REQUIREMENTS), "ruby": ("Gemfile.lock",)}
TITLES = {"node": "Node", "python": "Python", "ruby": "Ruby", "go": "Go", "rust": "Rust"}
MANAGERS = ("pnpm", "npm", "yarn", "bun")
INSTALLS = {"install", "i", "ci", "add", "clean-install", "install-test", "it"}
# Subcomandos que não usam node_modules (o audit lê o lockfile).
STANDALONE = {"audit", "config", "version", "view", "info", "outdated", "licenses", "ls", "list", "why", "pack",
              "publish", "dlx", "create", "init", "store", "cache", "login", "whoami", "help", "x"}
FOLDER_FLAGS = ("-C", "--dir", "--prefix", "--cwd")
VALUE_FLAGS = ("--filter", "-F", "--workspace", "--loglevel", "--reporter")
PYTHON_TOOLS = ("pytest", "mypy", "unittest")
WORDS_BEFORE = {"if", "then", "else", "elif", "do", "!", "{", "time", "exec", "env", "command"}


@dataclass
class Missing:
    ecosystem: str
    folder: str
    command: str
    # O portão instala sozinho: a raiz Node e o que o próprio Go e o Cargo já baixariam, conferido pelo lockfile.
    automatic: bool = False

    @property
    def id(self):
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", self.folder).strip("-")
        return f"deps:{self.ecosystem}" + (f"-{slug}" if slug else "")

    def shell(self):
        return self.command if self.folder == "." else f"cd {shlex.quote(self.folder)} && {self.command}"

    def message(self):
        text = (f"Dependências {TITLES[self.ecosystem]} ausentes em {self.folder}: rode `{self.shell()}` "
                f"(ou `python3 {env.tools_rel()}/verify.py setup --deps`, que instala todas as que faltam)")
        program = next(word for word in shlex.split(self.command) if "=" not in word)
        return text if shutil.which(program) else text + f". `{program}` não está no PATH: instale-o antes"


@dataclass
class Uses:
    """Pastas em que o plano usa cada gerenciador, e as que um comando do próprio plano instala."""
    used: set = field(default_factory=set)
    installed: set = field(default_factory=set)


# ------------------------------------------------------------------ leitura dos comandos
def _split(line):
    """Palavras e operadores de uma linha de shell. Aspas abertas (comando em várias linhas): divide por espaço."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        return list(lexer)
    except ValueError:
        return line.split()


def _enter(cwd, target):
    """Pasta depois de um `cd`, relativa à raiz. None quando depende de variável ou sai do projeto."""
    if cwd is None or not target or re.search(r"[$`*~]", target):
        return None
    path = Path(os.path.normpath(env.ROOT / cwd / target))
    return path.relative_to(env.ROOT).as_posix() if path.is_relative_to(env.ROOT) else None


def _commands(text, cwd="."):
    """Pares (pasta, argv) de cada comando simples do texto; a pasta segue `cd` e volta no fim do subshell."""
    outer = []
    for line in text.replace("\\\n", " ").splitlines():
        words = []
        for token in [*_split(line), ";"]:
            if token.startswith("#") and not words:
                break
            if not re.fullmatch(r"[();<>|&]+", token):
                words.append(token)
                continue
            if set(token) & set("<>"):
                continue
            while words and (words[0] in WORDS_BEFORE or re.match(r"^[A-Za-z_]\w*=", words[0])):
                words.pop(0)
            if words and words[0] == "cd":
                cwd = _enter(cwd, words[1] if len(words) > 1 else "")
            elif words:
                yield cwd, words
            words = []
            for char in token:
                if char == "(":
                    outer.append(cwd)
                elif char == ")" and outer:
                    cwd = outer.pop()


def _unit(folder, names):
    """Pasta mais próxima, de `folder` até a raiz, que tem um desses arquivos."""
    if folder is None:
        return None
    path = env.ROOT / folder
    while path.is_relative_to(env.ROOT):
        if any((path / name).is_file() for name in names):
            return path.relative_to(env.ROOT).as_posix()
        path = path.parent
    return None


def _package(folder):
    try:
        data = json.loads((env.ROOT / folder / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class Reader:
    def __init__(self, project):
        self.project = project
        self.uses = Uses()
        self.seen = set()
        self.makefiles = {}

    def _mark(self, ecosystem, folder, installs=False):
        unit = _unit(folder, FILES[ecosystem])
        if unit is not None:
            (self.uses.installed if installs else self.uses.used).add((ecosystem, unit))

    def text(self, text, cwd="."):
        for folder, argv in _commands(text, cwd):
            self.command(folder, argv)

    def command(self, cwd, argv):
        program = argv[0]
        base = os.path.basename(program)
        if base in ("make", "gmake"):
            return self.make(cwd, argv[1:])
        binary = next((a for a in argv[:2] if "node_modules/" in a), None)
        if binary:
            return self._mark("node", _enter(cwd, binary.split("node_modules/")[0] or "."))
        if program in MANAGERS:
            return self.node(cwd, argv)
        if program == "npx" and not {"-y", "--yes", "-p", "--package"} & set(argv):
            return self._mark("node", cwd)
        if program == "bundle" and len(argv) > 1:
            if argv[1] in ("install", "exec"):
                self._mark("ruby", cwd, installs=argv[1] == "install")
            return None
        if program in ("uv", "poetry", "pdm", "pipenv") and argv[1:2] and argv[1] in ("sync", "install", "run"):
            # `uv run` sincroniza o venv sozinho; os outros usam o venv que eles mesmos administram.
            return self._mark("python", cwd, installs=True)
        if base in ("pip", "pip3") or argv[1:3] == ["-m", "pip"]:
            return self._mark("python", cwd, installs=True)
        venv = re.match(r"^(.*?)\.?venv/bin/", program)
        if venv:
            return self._mark("python", _enter(cwd, venv.group(1) or "."))
        return None

    def node(self, cwd, argv):
        words, arguments = [], iter(argv[1:])
        for word in arguments:
            if word == "--":
                break
            flag, _, value = word.partition("=")
            if flag in FOLDER_FLAGS:
                cwd = _enter(cwd, value or next(arguments, ""))
            elif flag in VALUE_FLAGS:
                value or next(arguments, "")
            elif not word.startswith("-"):
                words.append(word)
        action = words[0] if words else ("install" if argv[0] == "yarn" else "")
        if action in INSTALLS:
            return self._mark("node", cwd, installs=True)
        if not action or action in STANDALONE:
            return None
        self._mark("node", cwd)
        name = words[1] if action in ("run", "run-script") and len(words) > 1 else action
        if cwd is not None:
            self.script(cwd, name)
        return None

    def script(self, cwd, name):
        """Script do package.json da pasta: pode instalar as dependências ou chamar outra pasta."""
        body = (_package(cwd).get("scripts") or {}).get(name)
        if isinstance(body, str) and ("script", cwd, name) not in self.seen:
            self.seen.add(("script", cwd, name))
            self.text(body, cwd)

    def make(self, cwd, arguments):
        targets, rest = [], iter(arguments)
        for word in rest:
            if word in ("-C", "--directory"):
                cwd = _enter(cwd, next(rest, ""))
            elif word in ("-f", "-j"):
                next(rest, "")
            elif not word.startswith("-") and "=" not in word:
                targets.append(word)
        if cwd is None:
            return
        if cwd not in self.makefiles:
            self.makefiles[cwd] = self.project.makefile(cwd)
        known, recipes, variables = self.makefiles[cwd]

        def expand(text):
            for _ in range(3):
                text = re.sub(r"\$[({](\w+)[)}]", lambda m: variables.get(m.group(1), m.group(0)), text)
            return text

        for target in targets or known[:1]:
            if target not in recipes or ("make", cwd, target) in self.seen:
                continue
            self.seen.add(("make", cwd, target))
            header, *lines = expand(recipes[target].replace("\\\n", " ")).split("\n")
            before, _, inline = header.partition(":")[2].partition("#")[0].partition(";")
            self.make(cwd, [word for word in before.split() if word in recipes])
            for line in [inline, *lines]:
                # Cada linha da receita é um shell novo, na pasta do Makefile.
                self.text(line.strip().lstrip("@-+"), cwd)


def uses(plan):
    reader = Reader(plan.project)
    for step in plan.steps:
        if step.phase in ("deps", "advisory") or step.builtin:
            continue
        if step.shell:
            reader.text(step.shell, step.cwd)
        elif step.argv:
            reader.command(step.cwd, list(step.argv))
            if step.argv[1:2] == ["-m"] and step.argv[2] in PYTHON_TOOLS or "unittest" in step.argv[:4]:
                # Passo Python montado pelo portão, com o interpretador do projeto (project.python()). Um
                # `python3 script.py` do gate.json não entra: pode só usar a biblioteca padrão.
                reader._mark("python", step.cwd)
    for name in (plan.project.config.get("deps") or {}).get("paths") or []:
        found = [e for e, files in FILES.items() if any((env.ROOT / str(name) / f).is_file() for f in files)]
        if not found:
            raise ValueError(f"gate.json: deps.paths: {name} não tem lockfile de Node, Python ou Ruby")
        reader.uses.used |= {(e, Path(name).as_posix()) for e in found}
    return reader.uses


# ------------------------------------------------------------------ o que falta em cada pasta
def _run(argv, folder, **extra):
    """(código, saída) de uma consulta sem rede; None quando o programa não existe."""
    found = shutil.which(argv[0])
    if not found:
        return None
    try:
        result = subprocess.run([found, *argv[1:]], cwd=env.ROOT / folder, capture_output=True, text=True,
                                env={**gitenv.clean(), **extra}, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.returncode, result.stdout + result.stderr


def node_installed(folder):
    """Há instalação de verdade? Uma pasta node_modules só com cache (`.cache`, `.vite`) não conta."""
    base = env.ROOT / folder
    if (base / ".pnp.cjs").is_file():
        return True
    try:
        names = [p.name for p in (base / "node_modules").iterdir()]
    except OSError:
        return False
    return any(not n.startswith(".") or n in (".modules.yaml", ".package-lock.json", ".yarn-integrity",
                                              ".yarn-state.yml") for n in names)


def _node(project, folder):
    package = _package(folder)
    declared = any(package.get(k) for k in ("dependencies", "devDependencies", "optionalDependencies", "workspaces"))
    if node_installed(folder) or not (declared or (env.ROOT / folder / "pnpm-workspace.yaml").is_file()):
        return None
    return Missing("node", folder, shlex.join(project.node_install(folder)), automatic=folder == ".")


def _requirements(path, seen=None):
    """Nomes de um requirements.txt (e dos `-r` dele). Linha com marcador de ambiente (`;`) fica de fora."""
    seen = set() if seen is None else seen
    if path in seen or not path.is_file():
        return []
    seen.add(path)
    names = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split(" #")[0].strip()
        nested = re.match(r"^(?:-r|--requirement)[ =]\s*(\S+)", line)
        if nested:
            names += _requirements(path.parent / nested.group(1), seen)
        match = re.match(r"^([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(?:$|[=<>!~@\\]| --)", line)
        if match and ";" not in line:
            names.append(match.group(1))
    return names


def _python(project, folder):
    base = env.ROOT / folder
    venv = next((v for v in (".venv", "venv") if (base / v / "bin/python").is_file()), None)
    for lock, command in PYTHON_LOCKS.items():
        if (base / lock).is_file():
            count = (base / lock).read_text(encoding="utf-8", errors="replace").count("[[package]]")
            empty = lock.endswith(".lock") and lock != "Pipfile.lock" and count < 2
            return None if venv or empty or os.environ.get("VIRTUAL_ENV") else Missing("python", folder, command)
    names = [n for f in REQUIREMENTS for n in _requirements(base / f)]
    if not names:
        return None
    code = ("import sys\nfrom importlib import metadata\nfor n in sys.argv[1:]:\n    try:\n        metadata.version(n)\n"
            "    except metadata.PackageNotFoundError:\n        sys.exit(1)\n")
    python = str(base / venv / "bin/python") if venv else "python3"
    result = _run([python, "-c", code, *names], folder)
    if result is None or result[0] == 0:
        return None
    files = " ".join(f"-r {f}" for f in REQUIREMENTS if (base / f).is_file())
    create = "" if venv else "python3 -m venv .venv && "
    return Missing("python", folder, f"{create}{venv or '.venv'}/bin/pip install {files}")


def _ruby(project, folder):
    result = _run(["bundle", "check"], folder, BUNDLE_FROZEN="true")
    if result is not None and result[0] == 0:
        return None
    return Missing("ruby", folder, "BUNDLE_FROZEN=true bundle install")


def _go(folder):
    if not re.search(r"(?m)^\s*require\b", (env.ROOT / folder / "go.mod").read_text(encoding="utf-8")):
        return None
    result = _run(["go", "list", "-deps", "-test", "./..."], folder, GOPROXY="off")
    # Outros erros (pacote que não compila) são do passo de testes, não de dependência ausente.
    if result is None or "GOPROXY=off" not in result[1]:
        return None
    return Missing("go", folder, "go mod download", automatic=True)


def _rust():
    if not (env.ROOT / "Cargo.lock").is_file():
        return None
    result = _run(["cargo", "metadata", "--offline", "--locked", "--format-version", "1"], ".")
    return None if result is None or result[0] == 0 else Missing("rust", ".", "cargo fetch --locked", automatic=True)


def missing(plan):
    """Dependências que o plano usa e que não estão instaladas."""
    project, found = plan.project, []
    needed = uses(plan)
    if project.package is not None and project.lockfile():
        # A raiz Node é sempre do plano: o próprio portão a instala (plan.deps_steps).
        needed.used.add(("node", "."))
        needed.installed.discard(("node", "."))
    checks = {"node": _node, "python": _python, "ruby": _ruby}
    for ecosystem, folder in sorted(needed.used - needed.installed):
        found.append(checks[ecosystem](project, folder))
    found += [_go(module) for module in project.go_modules()]
    if project.cargo():
        found.append(_rust())
    return [item for item in found if item]


def install(items, log=print):
    """Roda o comando de cada dependência ausente, com o lockfile congelado. Devolve (feitos, problemas)."""
    done, problems = [], []
    for item in items:
        log(f"Instalando dependências: {item.shell()}")
        try:
            result = process.run(["sh", "-c", item.command], cwd=env.ROOT / item.folder, env=gitenv.clean(), merge=True)
        except process.Expired as error:
            problems.append(f"Dependências não instaladas: `{item.shell()}`: {error}")
            continue
        if result.returncode:
            tail = "\n".join((result.stdout or "").rstrip().splitlines()[-15:])
            problems.append(f"Dependências não instaladas: `{item.shell()}` saiu com {result.returncode}\n{tail}")
        else:
            done.append(f"Dependências instaladas: {item.shell()}")
    return done, problems
