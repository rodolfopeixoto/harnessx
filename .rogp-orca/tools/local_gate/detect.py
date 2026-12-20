"""O que o projeto usa: linguagens, gerenciador de pacotes, scripts, alvos do Makefile e configs de lint.

A detecção olha só arquivos do Git (rastreados e novos não ignorados) e nunca o
código do kit (`.rogp-orca/tools/`), que tem o próprio portão.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re

from . import env

EXTENSIONS = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".go": "go", ".rs": "rust", ".rb": "ruby", ".rake": "ruby",
    ".sh": "shell", ".bash": "shell",
    ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".md": "markdown", ".markdown": "markdown",
    ".toml": "toml", ".tf": "terraform", ".html": "html",
}
SHEBANG = re.compile(rb"^#!\s*(?:/usr/bin/env\s+)?(?:/\S*/)?(sh|bash|dash|ksh|zsh|python3?|node|ruby)\b")
# JSON com comentários por convenção do ecossistema (tsconfig, VS Code, devcontainer).
JSONC = re.compile(r"(^|/)(tsconfig[^/]*\.json|jsconfig[^/]*\.json|\.vscode/[^/]+\.json|"
                   r"\.devcontainer/[^/]+\.json|devcontainer\.json|\.eslintrc\.json|biome\.jsonc?|"
                   r"turbo\.json|\.babelrc)$")
LINT_TOOLS = {
    "python": ("ruff", "flake8", "pylint", "pyflakes"),
    "javascript": ("eslint", "biome", "oxlint", "standard", "xo"),
    "typescript": ("eslint", "biome", "oxlint", "tsc", "xo"),
    "go": ("golangci-lint", "go vet", "staticcheck", "gofmt"),
    "rust": ("clippy",),
    "ruby": ("rubocop", "standardrb"),
    "shell": ("shellcheck",),
    "yaml": ("yamllint",),
    "markdown": ("markdownlint", "rumdl", "remark"),
    "docker": ("hadolint",),
}
PLACEHOLDER_TEST = re.compile(r"no test specified")


class Project:
    def __init__(self, root: Path | None = None):
        self.root = root or env.ROOT
        self.files = env.project_files()
        self.languages: dict[str, list[str]] = {}
        for name in self.files:
            language = self.language_of(name)
            if language:
                self.languages.setdefault(language, []).append(name)
        self.package = self._package_json()
        self.scripts = (self.package or {}).get("scripts") or {}
        self.make_targets, self.make_recipes = self._makefile()
        self.pyproject = self._read("pyproject.toml")
        self.gemfile = self._read("Gemfile")
        if self.package is not None:
            self.languages.setdefault("node", ["package.json"])
        self.config = env.config()

    # -------------------------------------------------------------- arquivos
    def _read(self, name):
        path = self.root / name
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError):
            return ""

    def language_of(self, name):
        pure = PurePosixPath(name)
        base = pure.name
        if base in ("Dockerfile", "Containerfile") or base.startswith("Dockerfile.") or base.endswith(".dockerfile"):
            return "docker"
        if base in ("Gemfile", "Rakefile"):
            return "ruby"
        language = EXTENSIONS.get(pure.suffix.lower())
        if language:
            return language
        if not pure.suffix:
            try:
                with (self.root / name).open("rb") as stream:
                    match = SHEBANG.match(stream.read(80))
            except OSError:
                return None
            if match:
                interpreter = match.group(1).decode()
                return {"python": "python", "python3": "python", "node": "javascript", "ruby": "ruby"}.get(
                    interpreter, "shell")
        return None

    def has(self, language):
        return bool(self.languages.get(language))

    def files_of(self, *languages):
        return [f for language in languages for f in self.languages.get(language, [])]

    def exists(self, *names):
        return any((self.root / n).exists() for n in names)

    # -------------------------------------------------------------- Node
    def _package_json(self):
        path = self.root / "package.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def package_manager(self):
        declared = str((self.package or {}).get("packageManager") or "")
        for name in ("pnpm", "yarn", "bun", "npm"):
            if declared.startswith(name + "@"):
                return name
        for lock, name in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"),
                           ("bun.lockb", "bun"), ("package-lock.json", "npm"), ("npm-shrinkwrap.json", "npm")):
            if (self.root / lock).is_file():
                return name
        return "npm"

    def lockfile(self):
        for lock in ("pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb", "package-lock.json", "npm-shrinkwrap.json"):
            if (self.root / lock).is_file():
                return lock
        return None

    def script(self, *names):
        """Primeiro script do package.json com um desses nomes (ignora o `test` padrão do npm init)."""
        for name in names:
            body = self.scripts.get(name)
            if isinstance(body, str) and body.strip() and not PLACEHOLDER_TEST.search(body):
                return name
        return None

    def script_text(self, name, seen=None):
        """Texto do script e dos scripts que ele chama (`pnpm lint:js`, `npm run x`)."""
        seen = seen or set()
        if name in seen or name not in self.scripts:
            return ""
        seen.add(name)
        body = str(self.scripts[name])
        called = re.findall(r"(?:npm run|pnpm(?: run)?|yarn(?: run)?|bun run)\s+([\w:.-]+)", body)
        return body + "\n" + "\n".join(self.script_text(c, seen) for c in called)

    def run_script(self, name):
        manager = self.package_manager()
        return [manager, "run", name] if manager != "yarn" else ["yarn", name]

    def node_bin(self, name):
        path = self.root / "node_modules/.bin" / name
        return path if path.exists() else None

    def eslint_config(self):
        names = ["eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts",
                 "eslint.config.mts", ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json",
                 ".eslintrc.yml", ".eslintrc.yaml"]
        return self.exists(*names) or "eslintConfig" in (self.package or {})

    def biome_config(self):
        return self.exists("biome.json", "biome.jsonc")

    def js_lint_config(self):
        return self.eslint_config() or self.biome_config() or bool(self.script("lint"))

    # -------------------------------------------------------------- Makefile
    def _makefile(self):
        for name in ("Makefile", "makefile", "GNUmakefile"):
            text = self._read(name)
            if text:
                targets, recipes, current = [], {}, None
                for line in text.splitlines():
                    match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", line)
                    if match:
                        current = match.group(1)
                        targets.append(current)
                        recipes[current] = line
                    elif current and line.startswith("\t"):
                        recipes[current] += "\n" + line
                return targets, recipes
        return [], {}

    def make_target(self, *names):
        return next((n for n in names if n in self.make_targets), None)

    # -------------------------------------------------------------- Python
    def python(self):
        for candidate in (".venv/bin/python", "venv/bin/python", ".venv/Scripts/python.exe"):
            if (self.root / candidate).is_file():
                return str(self.root / candidate)
        return "python3"

    def pyproject_section(self, name):
        return bool(re.search(rf"(?m)^\[{re.escape(name)}(\]|\.)", self.pyproject))

    def ruff_config(self):
        return self.exists("ruff.toml", ".ruff.toml") or self.pyproject_section("tool.ruff")

    def uses_pytest(self):
        return (self.exists("pytest.ini", "conftest.py", "tests/conftest.py")
                or self.pyproject_section("tool.pytest")
                or "[tool:pytest]" in self._read("setup.cfg") or "[pytest]" in self._read("tox.ini")
                or bool(re.search(r"\bpytest\b", self.pyproject + self._read("requirements-dev.txt")
                                  + self._read("requirements.txt"))))

    def python_tests(self):
        return [f for f in self.files_of("python")
                if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", f)]

    def mypy_config(self):
        return self.exists("mypy.ini", ".mypy.ini") or self.pyproject_section("tool.mypy") \
            or "[mypy]" in self._read("setup.cfg")

    def pyright_config(self):
        return self.exists("pyrightconfig.json") or self.pyproject_section("tool.pyright")

    # -------------------------------------------------------------- outras linguagens
    def go_modules(self):
        return sorted(str(PurePosixPath(f).parent) for f in self.files if PurePosixPath(f).name == "go.mod")

    def golangci_config(self, module="."):
        base = self.root / module
        return any((base / n).is_file() for n in (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json"))

    def cargo(self):
        return (self.root / "Cargo.toml").is_file()

    def gem(self, name):
        return bool(re.search(rf"""gem\s+['"]{re.escape(name)}['"]""", self.gemfile))

    def terraform_required_version(self):
        """Valores de `required_version` dos blocos terraform {} do projeto."""
        found = []
        for name in self.files_of("terraform"):
            text = self._read(name)
            found += re.findall(r'(?m)^\s*required_version\s*=\s*"([^"]+)"', text)
        return sorted(set(found))

    def rubocop_config(self):
        """Config do RuboCop, ou um linter no Gemfile: aí vale o padrão dele, não o do kit."""
        return self.exists(".rubocop.yml", ".standard.yml") or self.gem("rubocop") or self.gem("standard")

    def yamllint_config(self):
        return self.exists(".yamllint", ".yamllint.yaml", ".yamllint.yml")

    def markdown_config(self):
        return self.exists(".rumdl.toml", "rumdl.toml", ".markdownlint.json", ".markdownlint.jsonc",
                           ".markdownlint.yaml", ".markdownlint.yml", ".markdownlint-cli2.jsonc",
                           ".markdownlint-cli2.yaml") or self.pyproject_section("tool.rumdl")

    def dockerfiles(self):
        return self.files_of("docker")

    def iac(self):
        """Arquivos de infraestrutura como código (Terraform, Kubernetes, Compose)."""
        compose = [f for f in self.files_of("yaml") if re.search(r"(^|/)(docker-)?compose[^/]*\.ya?ml$", f)]
        kube = []
        for name in self.files_of("yaml"):
            head = self._read(name)[:2000]
            if re.search(r"(?m)^apiVersion:", head) and re.search(r"(?m)^kind:", head):
                kube.append(name)
        return {"terraform": self.files_of("terraform"), "compose": compose, "kubernetes": kube}

    def workflows(self):
        folder = self.root / ".github/workflows"
        if not folder.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in folder.iterdir()
                      if p.is_file() and p.suffix in (".yml", ".yaml"))

    def manifests(self):
        """Arquivos de dependência que a auditoria (osv-scanner) entende."""
        names = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "requirements.txt", "poetry.lock",
                 "Pipfile.lock", "uv.lock", "pdm.lock", "pylock.toml", "Gemfile.lock", "go.mod", "Cargo.lock",
                 "composer.lock", "pom.xml", "gradle.lockfile", "mix.lock", "pubspec.lock", "packages.lock.json"}
        return [f for f in self.files if PurePosixPath(f).name in names
                or re.search(r"(^|/)requirements[^/]*\.txt$", f)]

    def lint_covers(self, text):
        """Linguagens que um comando de lint do projeto cobre, pelo nome das ferramentas no texto."""
        return {language for language, names in LINT_TOOLS.items() if any(n in text for n in names)}

    def summary(self):
        return {"root": str(self.root), "languages": {k: len(v) for k, v in sorted(self.languages.items())},
                "package_manager": self.package_manager() if self.package is not None else None,
                "scripts": sorted(self.scripts), "make_targets": self.make_targets,
                "workflows": self.workflows(), "manifests": self.manifests()}
