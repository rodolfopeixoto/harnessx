"""O que o projeto usa: linguagens, gerenciador de pacotes, scripts, alvos do Makefile e configs de lint.

A detecção olha só arquivos do Git (rastreados e novos não ignorados) e nunca o
código do kit (`.rogp-orca/tools/`), que tem o próprio portão.
"""
from __future__ import annotations

import fnmatch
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
# Linters que, chamados por um comando de lint do projeto, cobrem a linguagem. Casam como palavra inteira
# (`standard` não casa `standardrb`; `xo` não casa `xorg`). `tsc` não está aqui: é checagem de tipos, não lint.
JS_LINTERS = ("eslint", "biome lint", "biome check", "biome ci", "oxlint", "xo", "standard", "ts-standard",
              "semistandard", "next lint", "ng lint", "vue-cli-service lint", "nuxi lint")
LINT_TOOLS = {
    "python": ("ruff", "flake8", "pylint", "pyflakes"),
    "javascript": JS_LINTERS,
    "typescript": JS_LINTERS,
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
        self.make_targets, self.make_recipes, _ = self.makefile()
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

    def package_manager(self, folder="."):
        base = self.root / folder
        try:
            package = json.loads(self._read(f"{folder}/package.json") or "{}")
        except ValueError:
            package = {}
        declared = str((package if isinstance(package, dict) else {}).get("packageManager") or "")
        for name in ("pnpm", "yarn", "bun", "npm"):
            if declared.startswith(name + "@"):
                return name
        for lock, name in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"),
                           ("bun.lockb", "bun"), ("package-lock.json", "npm"), ("npm-shrinkwrap.json", "npm")):
            if (base / lock).is_file():
                return name
        return "npm"

    def node_install(self, folder="."):
        """argv que instala as dependências Node da pasta pelo lockfile congelado."""
        manager = self.package_manager(folder)
        if manager == "npm":
            return ["npm", "ci"]
        # O Yarn 2+ (que cria .yarnrc.yml) trocou --frozen-lockfile por --immutable.
        berry = manager == "yarn" and (self.root / folder / ".yarnrc.yml").is_file()
        return [manager, "install", "--immutable" if berry else "--frozen-lockfile"]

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
        """Texto do script e dos scripts que ele chama (`pnpm lint:js`, `npm run x`, `run-s lint:*`)."""
        seen = set() if seen is None else seen
        if name in seen or name not in self.scripts:
            return ""
        seen.add(name)
        body = str(self.scripts[name])
        return body + "\n" + "\n".join(self.script_text(c, seen) for c in self.called_scripts(body))

    def workspace_scripts(self, text):
        """Texto dos scripts de pacotes do workspace que um comando chama: `pnpm --filter <pacote> lint`,
        `pnpm -r lint`, `npm run lint --workspaces`, `yarn workspace <pacote> lint`, `turbo run lint`."""
        packages = {}
        for name in self.files:
            if PurePosixPath(name).name == "package.json" and name != "package.json" and "node_modules" not in name:
                try:
                    data = json.loads(self._read(name) or "{}")
                except ValueError:
                    continue
                if isinstance(data, dict) and isinstance(data.get("scripts"), dict):
                    packages[name] = (str(data.get("name") or ""), data["scripts"])
        if not packages:
            return ""
        calls = []  # (pacote ou None para todos, script)
        for pkg, script in re.findall(r"pnpm\s+(?:--filter|-F)[=\s]+(\S+)\s+(?:run\s+)?([\w:.-]+)", text):
            calls.append((pkg.strip("'\""), script))
        calls += [(None, s) for s in re.findall(r"pnpm\s+(?:-r|--recursive)\s+(?:run\s+)?([\w:.-]+)", text)]
        calls += [(None, s) for s in re.findall(r"npm\s+run\s+([\w:.-]+)\s+(?:--workspaces|-ws)\b", text)]
        calls += [(None, s) for s in re.findall(r"(?:turbo|nx\s+run-many\s+(?:-t|--target))\s+(?:run\s+)?([\w:.-]+)",
                                                 text)]
        calls += re.findall(r"yarn\s+workspace\s+(\S+)\s+(?:run\s+)?([\w:.-]+)", text)
        found = []
        for pkg, script in calls:
            for package_name, scripts in packages.values():
                if (pkg is None or fnmatch.fnmatchcase(package_name, pkg)) and isinstance(scripts.get(script), str):
                    found.append(scripts[script])
        return "\n".join(found)

    def called_scripts(self, text):
        """Scripts do package.json que um comando chama, inclusive por npm-run-all/run-s/run-p com glob."""
        names = re.findall(r"(?:npm run|pnpm(?: run)?|yarn(?: run)?|bun run)\s+([\w:.*-]+)", text)
        for group in re.findall(r"(?:npm-run-all|run-s|run-p)((?:\s+[^\s&|;]+)+)", text):
            names += [token for token in group.split() if not token.startswith("-")]
        return [script for name in names for script in sorted(self.scripts)
                if fnmatch.fnmatchcase(script, name.replace("**", "*"))]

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

    def ts_decorators(self):
        """Algum tsconfig do projeto (raiz ou pacote do workspace) liga os decorators legados do TypeScript."""
        pattern = re.compile(r'"(experimentalDecorators|emitDecoratorMetadata)"\s*:\s*true')
        return any(pattern.search(self._read(name)) for name in self.files
                   if re.fullmatch(r"tsconfig[\w.-]*\.json", PurePosixPath(name).name))

    def js_lint_config(self):
        lint = self.script("lint")
        return self.eslint_config() or self.biome_config() or bool(
            lint and self.lint_covers(self.script_text(lint)) & {"javascript", "typescript"})

    # -------------------------------------------------------------- Makefile
    def makefile(self, folder="."):
        """(alvos, texto de cada alvo com o cabeçalho, variáveis simples) do Makefile da pasta."""
        for name in ("Makefile", "makefile", "GNUmakefile"):
            text = self._read(f"{folder}/{name}")
            if text:
                targets, recipes, variables, current = [], {}, {"MAKE": "make"}, None
                for line in text.splitlines():
                    match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", line)
                    assigned = re.match(r"^(\w+)\s*[:?]?=\s*(.*?)\s*$", line)
                    if match:
                        current = match.group(1)
                        targets.append(current)
                        recipes[current] = line
                    elif assigned:
                        variables[assigned.group(1)] = assigned.group(2)
                    elif current and line.startswith("\t"):
                        recipes[current] += "\n" + line
                return targets, recipes, variables
        return [], {}, {}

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
        charts = sorted({str(PurePosixPath(f).parent) for f in self.files if PurePosixPath(f).name == "Chart.yaml"})
        helm = [f for f in self.files if any(f == c + "/Chart.yaml" or c == "." or f.startswith(c + "/") for c in charts)]
        helm_set = set(helm)
        compose = [f for f in compose if f not in helm_set]
        kube = [f for f in kube if f not in helm_set]
        terraform = [f for f in self.files if re.search(r"\.(tf|tfvars|tf\.json|tfvars\.json)$", f)]
        return {"terraform": terraform, "compose": compose, "kubernetes": kube, "helm": helm}

    def trivy_files(self):
        """Arquivos que o `trivy config` analisa: Dockerfile, Compose, Kubernetes, Helm e Terraform."""
        found = {kind: files for kind, files in self.iac().items() if files}
        if self.dockerfiles():
            found["docker"] = self.dockerfiles()
        return found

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
        """Linguagens que um comando de lint do projeto cobre: só quando o texto chama um linter conhecido da
        linguagem, como palavra inteira, inclusive pelos scripts do package.json que ele chama."""
        text = text + "\n" + "\n".join(self.script_text(name) for name in self.called_scripts(text))
        text += "\n" + self.workspace_scripts(text)
        return {language for language, names in LINT_TOOLS.items()
                if any(re.search(r"(?<![\w.-])" + r"\s+".join(map(re.escape, n.split())) + r"(?![\w-])", text)
                       for n in names)}

    def summary(self):
        return {"root": str(self.root), "languages": {k: len(v) for k, v in sorted(self.languages.items())},
                "package_manager": self.package_manager() if self.package is not None else None,
                "scripts": sorted(self.scripts), "make_targets": self.make_targets,
                "workflows": self.workflows(), "manifests": self.manifests()}
