"""lefthook, husky e pre-commit: o portão é registrado na config da ferramenta, não no hook que ela gera.

Essas ferramentas reescrevem os hooks do Git (`lefthook install`, e o próprio lefthook a cada mudança da config),
e o bloco do kit sumia sem aviso. Na config, versionada com o projeto, o registro sobrevive:

- lefthook: `extends` com `local_gate/lefthook.json`, que traz os comandos e faz o hook reprovar sem o lefthook;
- husky: o bloco do kit em `.husky/pre-commit` e `.husky/pre-push`, que são os arquivos do projeto;
- pre-commit: um `repo: local` no início de `.pre-commit-config.yaml`.

Config que o kit não sabe editar com segurança (TOML, JSON, `extends` numa linha só) não é tocada: vira
pendência, com o trecho a acrescentar.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

from . import env, gitenv

HOOKS = ("pre-commit", "pre-push")
LEFTHOOK_FILES = tuple(f"{folder}{name}.{ext}" for folder, name in (("", "lefthook"), ("", ".lefthook"),
                                                                  (".config/", "lefthook"))
                       for ext in ("yml", "yaml", "json", "jsonc", "toml"))
FRAMEWORK_FILE = ".pre-commit-config.yaml"


def effective_dir():
    """Pasta de onde o Git executa os hooks nesta worktree (respeita core.hooksPath)."""
    return Path(env.git("rev-parse", "--path-format=absolute", "--git-path", "hooks").stdout.strip())


def hooks_path():
    return env.git("config", "--get", "core.hooksPath").stdout.strip()


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _without_comments(text):
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def detect():
    """Ferramenta de hooks do projeto, ou None."""
    configured = hooks_path()
    if configured.split("/")[0] == ".husky":
        return Husky()
    lefthook = next((n for n in LEFTHOOK_FILES if (env.ROOT / n).is_file()), None)
    if lefthook:
        return Lefthook(lefthook)
    if (env.ROOT / FRAMEWORK_FILE).is_file():
        return Framework()
    # .husky sem husky no package.json é sobra: nada a instalaria.
    if not configured and (env.ROOT / ".husky").is_dir() and '"husky"' in _read(env.ROOT / "package.json"):
        return Husky()
    return None


class Manager:
    name = ""
    file = ""
    call = re.compile("$^")

    def registered(self, hook):
        """O config já chama o portão neste hook? Vale também um registro escrito à mão."""
        text = _without_comments(_read(env.ROOT / self.file))
        return f"--stage {hook}" in text and "verify.py" in text

    def calls(self, text):
        """O hook gerado chama a ferramenta?"""
        return bool(self.call.search(text))

    def snippet(self):
        raise NotImplementedError

    def register(self):
        """Edita a config. Devolve os arquivos alterados, ou None quando o kit não sabe editá-la."""
        raise NotImplementedError

    def binary(self):
        local = env.ROOT / "node_modules/.bin" / self.name
        return str(local) if local.is_file() else shutil.which(self.name)

    def activation(self):
        """argv que instala os hooks da ferramenta, ou None sem ela na máquina."""
        return None

    def activate(self):
        argv = self.activation()
        if not argv:
            return False
        try:
            return subprocess.run(argv, cwd=env.ROOT, env=gitenv.clean(), capture_output=True, text=True,
                                  timeout=120).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def _local_scope_blocks(name):
    """No escopo local o kit não altera arquivo rastreado do projeto."""
    return env.scope() == "local" and env.git("ls-files", "--error-unmatch", "--", name).returncode == 0


class Lefthook(Manager):
    name = "lefthook"
    call = re.compile("lefthook")
    LOCAL = "lefthook-local.yml"

    def __init__(self, file):
        self.file = file

    @property
    def entry(self):
        return f"{env.tools_rel()}/local_gate/lefthook.json"

    def registered(self, hook):
        return super().registered(hook) or any(
            self.entry in _without_comments(_read(env.ROOT / name)) for name in (self.file, self.LOCAL))

    def snippet(self):
        return f"extends:\n  - {self.entry}\n"

    def register(self):
        name = self.file
        if _local_scope_blocks(name):
            name = self.LOCAL
            if _local_scope_blocks(name):
                return None
        path = env.ROOT / name
        if path.suffix not in (".yml", ".yaml") or path.is_symlink():
            return None
        text = _read(path)
        existing = re.search(r"(?m)^extends[ \t]*:[ \t]*(#.*)?\n", text)
        if existing:
            item = re.match(r"(?:[ \t]*(?:#.*)?\n)*([ \t]*)- ", text[existing.end():])
            if not item:
                return None
            text = text[:existing.end()] + f"{item.group(1)}- {self.entry}\n" + text[existing.end():]
        elif re.search(r"(?m)^(extends|[\"']extends[\"'])[ \t]*:|^(\.\.\.|\{)", text):
            return None
        else:
            text += ("" if text.endswith("\n") or not text else "\n") + ("\n" if text else "")
            text += "# Portão local ROGP (rogp-gate): pre-commit e pre-push.\n" + self.snippet()
        path.write_text(text, encoding="utf-8")
        if name == self.LOCAL:
            env.exclude_locally([name])
        return [name]

    def activation(self):
        binary = self.binary()
        return [binary, "install"] if binary else None


class Framework(Manager):
    name = "pre-commit"
    file = FRAMEWORK_FILE
    call = re.compile(r"pre-commit\.com|pre_commit")

    def items(self, indent="  "):
        verify = f"python3 {env.tools_rel()}/verify.py"
        lines = ["- repo: local", "  hooks:"]
        for hook in HOOKS:
            lines += [f"    - id: rogp-gate-{hook}", f"      name: portão local ROGP ({hook})",
                      f"      entry: {verify} --stage {hook}", "      language: system", "      pass_filenames: false",
                      "      always_run: true", f"      stages: [{hook}]"]
        return "".join(f"{indent}{line}\n" for line in lines)

    def snippet(self):
        return "repos:\n" + self.items()

    def register(self):
        path = env.ROOT / self.file
        text = _read(path)
        start = re.search(r"(?m)^repos[ \t]*:[ \t]*(#.*)?\n", text)
        item = re.match(r"(?:[ \t]*(?:#.*)?\n)*([ \t]*)- ", text[start.end():]) if start else None
        if not item or path.is_symlink() or _local_scope_blocks(self.file):
            return None
        path.write_text(text[:start.end()] + self.items(item.group(1)) + text[start.end():], encoding="utf-8")
        return [self.file]

    def activation(self):
        binary = self.binary()
        return [binary, "install", "--hook-type", "pre-commit", "--hook-type", "pre-push"] if binary else None


class Husky(Manager):
    name = "husky"
    file = ".husky"

    def registered(self, hook):
        from . import githooks
        return githooks.block(hook) in _read(env.ROOT / self.file / hook)

    def calls(self, text):
        # Husky 9: core.hooksPath=.husky/_, e cada hook gerado carrega `h`, que roda o arquivo de .husky/.
        return bool(re.search(r"\$\{0%/\*\}/h\b|\$0\"?\)/h\b|husky\.sh", text))

    def snippet(self):
        from . import githooks
        return "\n".join(f"# {self.file}/{hook}\n{githooks.block(hook)}" for hook in HOOKS)

    def register(self):
        from . import githooks
        names = [f"{self.file}/{hook}" for hook in HOOKS]
        if any(_local_scope_blocks(n) or (env.ROOT / n).is_symlink() for n in names):
            return None
        changed = []
        for hook, name in zip(HOOKS, names, strict=True):
            path = env.ROOT / name
            current = _read(path)
            wanted = githooks.with_block(current, hook)
            if wanted != current:
                fresh = not path.exists()
                path.write_text(wanted, encoding="utf-8")
                if fresh or hooks_path().rstrip("/") == self.file:
                    path.chmod(0o755)  # até o husky 8 o Git executa este arquivo diretamente
                changed.append(name)
        return changed

    def activation(self):
        local = env.ROOT / "node_modules/.bin/husky"
        if not local.is_file():
            return None
        try:
            version = json.loads(_read(env.ROOT / "node_modules/husky/package.json"))["version"]
            return [str(local)] if int(version.split(".")[0]) >= 9 else [str(local), "install"]
        except (ValueError, KeyError):
            return None
