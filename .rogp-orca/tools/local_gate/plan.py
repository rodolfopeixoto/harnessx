"""Plano de verificação: que passos rodam em cada estágio, na ordem testes → lint → tipos → segurança.

Regras de composição:

- Comandos do próprio projeto vêm primeiro e não são duplicados. `gate.json` manda
  em tudo; depois `make <alvo>`; depois scripts do package.json; por último o que
  a linguagem oferece (pytest/unittest, `go test`, `cargo test`...).
- Um comando de lint do projeto cobre as linguagens cujas ferramentas aparecem no
  texto dele (eslint → JS/TS, ruff → Python...). As outras linguagens recebem o
  linter do kit, com a configuração do projeto quando existe, senão a padrão.
- Segurança roda sempre e não pode ser desligada: segredos (gitleaks), SAST
  (opengrep), dependências (osv-scanner, govulncheck), Dockerfile (hadolint) e IaC
  (regras de Terraform, Kubernetes e Compose do opengrep e `trivy config`, GATE-004).
- `pre-commit` é rápido: só arquivos preparados, linters por arquivo e segredos.
  `pre-push` e `full` rodam tudo.
- `advisory` (só por gate.json) roda por último e informa sem reprovar: serve para
  conferências que dependem de terceiros, como mudanças em referências externas.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path, PurePosixPath
import json
import re
import shlex
import shutil
import subprocess

from . import defaults, dependencies, env, gitenv, hostpaths, limits as limiting, tools
from .detect import Project

PHASES = ("deps", "tests", "lint", "types", "security", "advisory")
PHASE_TITLES = {"deps": "dependências", "tests": "testes", "lint": "lint", "types": "tipos", "security": "segurança",
                "advisory": "consultivo (não reprova)"}
STAGES = ("full", "pre-push", "pre-commit")
# Linguagens que precisam de lint quando aparecem.
LINTED = ("python", "javascript", "typescript", "go", "rust", "ruby", "shell", "yaml", "json", "toml", "markdown",
          "docker", "terraform")
SECURITY_IDS = ("security:secrets", "security:secrets-history", "security:secrets-worktree", "security:sast",
                "security:deps", "security:host-paths", "security:dockerfile", "security:iac", "security:govulncheck")


@dataclass
class Step:
    id: str
    phase: str
    label: str
    argv: list | None = None
    cwd: str = "."
    tools: tuple = ()
    builtin: str | None = None
    files: list = field(default_factory=list)
    origin: str = "kit"
    env: dict = field(default_factory=dict)
    ok_codes: tuple = (0,)
    shell: str | None = None
    # Só operações git do próprio kit sobre o que vai ser commitado (pre-commit) herdam o GIT_INDEX_FILE do
    # hook; todo o resto roda sem nenhuma variável local de repositório do Git.
    git_index: bool = False

    def describe(self):
        if self.shell:
            return self.shell
        if self.argv:
            shown = [a if len(a) < 80 else "…" + a[-40:] for a in self.argv]
            suffix = f" (+{len(self.files)} arquivo(s))" if self.files else ""
            return " ".join(shown) + suffix
        return f"verificação interna {self.builtin}" + (f" ({len(self.files)} arquivo(s))" if self.files else "")


@dataclass
class Plan:
    stage: str
    steps: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    project: Project | None = None
    skip: set = field(default_factory=set)
    covered: set = field(default_factory=set)
    missing_deps: list = field(default_factory=list)
    limits: limiting.Limits = field(default_factory=limiting.Limits)

    def add(self, step):
        if step.id in self.skip:
            self.notes.append(f"Passo pulado por gate.json: {step.id}")
            return
        self.steps.append(step)

    def required_tools(self):
        return sorted({t for step in self.steps for t in step.tools})

    def ordered(self):
        return sorted(self.steps, key=lambda s: PHASES.index(s.phase))


def default_config_path(name, project=None):
    """Configuração padrão do kit materializada no cache (usada quando o projeto não tem a sua)."""
    content = defaults.content(name, project)
    # Variante (biome.json com decorators) em pasta própria: o Biome recebe a pasta, não o arquivo.
    folder = tools.home() / "defaults" / ("" if content == defaults.FILES[name][1] else "decorators")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if not path.is_file() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
    return str(path)


def _commands(plan, section, phase):
    """Comandos declarados em gate.json para uma fase: {"tests": {"commands": ["..."]}}."""
    spec = plan.project.config.get(section) or {}
    commands = spec.get("commands") or []
    for number, command in enumerate(commands, 1):
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f"gate.json: {section}.commands[{number - 1}] deve ser um texto")
        plan.add(Step(f"{phase}:gate-{number}", phase, f"{command} (gate.json)", shell=command, origin="projeto"))
    return bool(commands)


# ------------------------------------------------------------------ dependências
def deps_steps(plan):
    """Primeira fase: dependências que os outros passos usam. Um passo daqui que falha encerra o portão."""
    project = plan.project
    plan.missing_deps = [item for item in dependencies.missing(plan) if item.id not in plan.skip]
    if project.package is not None and not dependencies.node_installed("."):
        if not project.lockfile():
            plan.pending.append("Node sem lockfile: rode `npm install` (ou pnpm/yarn) e versione o lockfile para "
                                "instalações reproduzíveis")
        else:
            plan.add(Step("deps:node", "deps",
                          f"instalar dependências Node ({project.package_manager()}, lockfile congelado)",
                          project.node_install(), origin="projeto"))
    for item in plan.missing_deps:
        if item.automatic and item.id != "deps:node":
            plan.add(Step(item.id, "deps", f"baixar dependências {dependencies.TITLES[item.ecosystem]} em "
                          f"{item.folder}", shlex.split(item.command), cwd=item.folder, origin="projeto"))
        elif not item.automatic:
            plan.add(Step(item.id, "deps", f"dependências {dependencies.TITLES[item.ecosystem]} em {item.folder}",
                          builtin="missing", shell=item.message(), origin="projeto"))


# ------------------------------------------------------------------ testes
def unittest_starts(root, names):
    """Pastas iniciais do `unittest discover` que acham cada arquivo de teste exatamente uma vez.

    O discover só desce em subpastas que são pacotes (têm __init__.py; o Python 3.11+ não
    entra em pacote de namespace). Então:
    - arquivo em pasta comum (sem __init__.py): a própria pasta é a inicial, e ela mesma é a
      raiz de importação, o que permite `from modulo_irmao import ...`;
    - arquivo em pacote: a inicial é o pacote mais alto da cadeia, com `-t` na pasta acima dele,
      para que os imports do pacote (inclusive relativos) funcionem;
    - um pacote cuja pasta acima já é inicial fica de fora: o discover dela já desce nele.
    Devolve pares (pasta, top) ordenados; top é None quando coincide com a pasta.
    """
    plain, packages = set(), set()
    for name in names:
        folder = PurePosixPath(name).parent
        if folder == PurePosixPath(".") or not (root / folder / "__init__.py").is_file():
            plain.add(folder)
            continue
        while folder.parent != PurePosixPath(".") and (root / folder.parent / "__init__.py").is_file():
            folder = folder.parent
        packages.add(folder)
    starts = [(str(folder), None) for folder in plain]
    starts += [(str(package), str(package.parent)) for package in packages if package.parent not in plain]
    return sorted(starts)


def hidden_folders(names):
    """Primeira pasta escondida (nome com ponto) no caminho de cada arquivo, sem repetir."""
    found = set()
    for name in names:
        parts = PurePosixPath(name).parts[:-1]
        for index, part in enumerate(parts):
            if part.startswith("."):
                found.add(str(PurePosixPath(*parts[:index + 1])))
                break
    return sorted(found)


def test_steps(plan):
    project = plan.project
    if _commands(plan, "tests", "tests"):
        return
    target = project.make_target("test", "tests", "check")
    if target and (target != "check" or "test" in project.make_recipes.get(target, "")):
        plan.add(Step("tests:make", "tests", f"make {target}", ["make", target], origin="projeto"))
        return
    found = False
    if project.script("test"):
        plan.add(Step("tests:node", "tests", f"script test do package.json ({project.package_manager()})",
                      project.run_script("test"), origin="projeto"))
        found = True
    if project.has("python"):
        python = project.python()
        if project.uses_pytest():
            plan.add(Step("tests:python", "tests", "pytest", [python, "-m", "pytest", "-q"], origin="projeto"))
            found = True
            # O pytest não desce em pastas escondidas (norecursedirs padrão inclui ".*"), como .rogp-orca:
            # testes versionados nelas rodam num passo próprio, com elas passadas explicitamente.
            hidden = hidden_folders(project.python_tests())
            if hidden:
                plan.add(Step("tests:python-ocultas", "tests", "pytest em pastas escondidas: " + ", ".join(hidden),
                              [python, "-m", "pytest", "-q", *hidden], origin="kit"))
        else:
            tests = project.python_tests()
            styles = {"test*.py": [t for t in tests if PurePosixPath(t).name.startswith("test")],
                      "*_test.py": [t for t in tests if PurePosixPath(t).name.endswith("_test.py")]}
            for pattern, names in styles.items():
                for folder, top in unittest_starts(project.root, names):
                    suffix = "" if pattern == "test*.py" else "-sufixo"
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", folder).strip("-") or "raiz"
                    plan.add(Step(f"tests:python-{slug}{suffix}", "tests",
                                  f"unittest em {folder} ({pattern})",
                                  [python, "-B", "-m", "unittest", "discover", "-s", folder, "-p", pattern,
                                   *(["-t", top] if top else [])],
                                  origin="kit"))
                    found = True
    for module in project.go_modules():
        prefix = "" if module == "." else module + "/"
        if any(f.startswith(prefix) and f.endswith("_test.go") for f in project.files_of("go")):
            plan.add(Step(f"tests:go-{module.strip('.') or 'raiz'}", "tests", f"go test em {module}",
                          ["go", "test", "./..."], cwd=module, origin="kit"))
            found = True
    if project.cargo():
        plan.add(Step("tests:rust", "tests", "cargo test", ["cargo", "test", "--all-targets"], origin="kit"))
        found = True
    if project.has("ruby"):
        if project.gem("rspec") or (project.root / "spec").is_dir():
            plan.add(Step("tests:ruby", "tests", "rspec", ["bundle", "exec", "rspec"], origin="projeto"))
            found = True
        elif any(re.search(r"(^|/)test/.*_test\.rb$", f) for f in project.files_of("ruby")):
            plan.add(Step("tests:ruby", "tests", "rake test", ["bundle", "exec", "rake", "test"], origin="projeto"))
            found = True
    if not found:
        plan.pending.append("Projeto sem testes automáticos: nenhum teste detectado (package.json test, make test, "
                            "pytest/unittest, go test, cargo test, rspec) nem declarado em gate.json")
        plan.add(Step("tests:ausentes", "tests", "testes automáticos", builtin="no_tests", origin="kit"))
        return
    # Há testes no projeto, mas uma linguagem pode ter ficado sem nenhum: avisa, sem reprovar.
    if project.has("python") and not (project.uses_pytest() or project.python_tests() or project.script("test")):
        plan.notes.append("Há código Python sem nenhum teste test_*.py ou *_test.py")
    if project.has("go") and not any(f.endswith("_test.go") for f in project.files_of("go")):
        plan.notes.append("Há código Go sem nenhum arquivo *_test.go")
    if (project.has("javascript") or project.has("typescript")) and not project.script("test"):
        plan.notes.append("Há código JavaScript/TypeScript sem script test no package.json")


# ------------------------------------------------------------------ lint
def lint_coverage(project):
    """Linguagens que os comandos de lint do projeto cobrem (gate.json, `make lint`, script lint do package.json).

    Única regra de cobertura do portão: um comando só cobre uma linguagem quando chama um linter conhecido dela
    (`detect.LINT_TOOLS`). Um script lint que só roda `tsc --noEmit` não cobre JavaScript nem TypeScript: o
    portão completo roda o linter do kit, o mesmo que o pre-commit roda nos arquivos preparados.
    """
    spec = project.config.get("lint") or {}
    declared = set(spec.get("covers") or [])
    commands = spec.get("commands") or []
    if commands:
        return declared | (set() if spec.get("covers") else project.lint_covers(" ".join(commands)))
    covered = set(declared)
    target = project.make_target("lint")
    if target:
        covered |= project.lint_covers(project.make_recipes.get(target, ""))
    name = project.script("lint")
    if name:
        covered |= project.lint_covers(project.script_text(name))
    return covered


def project_lint(plan):
    """Passos com os comandos de lint do projeto. Devolve as linguagens que cobrem (lint_coverage)."""
    project = plan.project
    if not _commands(plan, "lint", "lint"):
        if project.make_target("lint"):
            plan.add(Step("lint:make", "lint", "make lint", ["make", "lint"], origin="projeto"))
        name = project.script("lint")
        if name:
            plan.add(Step("lint:node", "lint", f"script lint do package.json ({project.package_manager()})",
                          project.run_script(name), origin="projeto"))
    return lint_coverage(project)


def config_flag(project, check, name, flag):
    """Argumentos de config: nenhum quando o projeto tem a sua; senão a padrão do kit."""
    if check(project):
        return []
    return [flag, default_config_path(name)]


def lint_steps(plan, files=None):
    project = plan.project
    staged = files is not None
    # Completo: o kit roda o linter das linguagens que os comandos do projeto não cobrem (lint_coverage).
    # Pre-commit: linter por arquivo em tudo que foi preparado (com a configuração do projeto quando existe),
    # salvo o que gate.json declara em lint.covers. Toda linguagem que o pre-commit verifica o completo também
    # verifica, pelo kit ou por um comando do projeto que chama um linter dela.
    declared = set((project.config.get("lint") or {}).get("covers") or [])
    covered = declared if staged else project_lint(plan)
    plan.covered |= covered

    def pick(*languages):
        chosen = [f for language in languages for f in project.files_of(language)]
        if staged:
            chosen = [f for f in chosen if f in files]
        return chosen

    if staged:
        plan.add(Step("lint:whitespace", "lint", "espaços e marcadores de conflito no que foi preparado",
                      ["git", "diff", "--cached", "--check"], origin="kit", git_index=True))
    if "python" not in covered and pick("python"):
        plan.add(Step("lint:python", "lint", "ruff",
                      [tools.path("ruff"), "check", "--force-exclude", "--no-cache", "--output-format=concise",
                       *config_flag(project, Project.ruff_config, "ruff.toml", "--config")],
                      tools=("venv",), files=pick("python")))
    js = pick("javascript", "typescript")
    if js and not ({"javascript", "typescript"} <= covered):
        if project.eslint_config():
            eslint = project.node_bin("eslint")
            if eslint:
                plan.add(Step("lint:js", "lint", "eslint (configuração do projeto)",
                              [str(eslint), "--max-warnings", "0"], files=js if staged else ["."],
                              origin="projeto"))
            elif not staged:
                plan.add(Step("lint:js", "lint", "eslint (configuração do projeto)", builtin="missing",
                              shell="ESLint configurado no projeto, mas node_modules/.bin/eslint não existe: "
                                    "adicione eslint às devDependencies e instale"))
        else:
            argv = [tools.path("biome"), "lint", "--error-on-warnings", "--no-errors-on-unmatched"]
            cwd, files = ".", js
            if not env.is_git() and not (env.ROOT / ".gitignore").is_file():
                # Um biome.json com vcs.useIgnoreFile (o padrão do kit) aborta sem Git e sem .gitignore.
                argv.append("--vcs-enabled=false")
            if not project.biome_config():
                # A config padrão fica no cache, fora do Git: sem --vcs-root o Biome procura o .gitignore lá.
                folder = Path(default_config_path("biome.json", project)).parent
                argv += ["--config-path=" + str(folder), "--vcs-root=" + str(env.ROOT)]
                if folder.name == "decorators":
                    # O Biome 2.6 só aplica javascript.parser de uma config que está sob a pasta de trabalho:
                    # roda do ancestral comum da raiz e do cache, com os arquivos em caminho absoluto.
                    cwd = os.path.commonpath([str(env.ROOT), str(folder)])
                    files = [str(env.ROOT / name) for name in js]
            plan.add(Step("lint:js", "lint", "biome lint", argv, cwd=cwd, tools=("biome",), files=files))
    if "go" not in covered and pick("go"):
        if staged:
            plan.add(Step("lint:go-fmt", "lint", "gofmt", builtin="gofmt", files=pick("go")))
        else:
            for module in project.go_modules():
                # Duas worktrees (ou o portão e um teste) rodando ao mesmo tempo não podem se barrar.
                argv = [tools.path("golangci-lint"), "run", "--allow-parallel-runners",
                        *([] if project.golangci_config(module) else
                          ["--config", default_config_path(".golangci.yml"), "--concurrency", str(plan.limits.jobs)]),
                        "./..."]
                plan.add(Step(f"lint:go-{module.strip('.') or 'raiz'}", "lint", f"golangci-lint em {module}", argv,
                              cwd=module, tools=("golangci-lint",)))
    if "rust" not in covered and project.cargo() and not staged:
        plan.add(Step("lint:rust-clippy", "lint", "cargo clippy",
                      ["cargo", "clippy", "--all-targets", "--", "-D", "warnings"]))
        plan.add(Step("lint:rust-fmt", "lint", "cargo fmt --check", ["cargo", "fmt", "--check"]))
    if "ruby" not in covered and pick("ruby"):
        ruby_steps(plan, pick("ruby"), staged)
    if "shell" not in covered and pick("shell"):
        argv = [tools.path("shellcheck")]
        if not project.exists(".shellcheckrc"):
            argv += ["--severity=warning"]
        plan.add(Step("lint:shell", "lint", "shellcheck", argv, tools=("shellcheck",), files=pick("shell")))
    if "yaml" not in covered and pick("yaml"):
        plan.add(Step("lint:yaml", "lint", "yamllint",
                      [tools.path("yamllint"), "--no-warnings",
                       *config_flag(project, Project.yamllint_config, ".yamllint.yaml", "-c")],
                      tools=("venv",), files=pick("yaml")))
    if "json" not in covered and pick("json"):
        plan.add(Step("lint:json", "lint", "JSON válido", builtin="json", files=pick("json")))
    if "toml" not in covered and pick("toml"):
        plan.add(Step("lint:toml", "lint", "TOML válido", builtin="toml", files=pick("toml")))
    if "markdown" not in covered and pick("markdown"):
        plan.add(Step("lint:markdown", "lint", "rumdl",
                      [tools.path("rumdl"), "check", "--no-cache", "--respect-gitignore=false",
                       *config_flag(project, Project.markdown_config, ".rumdl.toml", "--config")],
                      tools=("venv",), files=pick("markdown")))
    if "terraform" not in covered and pick("terraform") and not staged:
        terraform_steps(plan)
    if staged and pick("docker"):
        plan.add(Step("lint:dockerfile", "lint", "hadolint (Dockerfile)",
                      [tools.path("hadolint"), "--failure-threshold", "warning"], tools=("hadolint",),
                      files=pick("docker")))


def ruby_steps(plan, files, staged):
    """Ruby do projeto quando há linter no Gemfile e `bundle` no PATH; senão o Ruby e o RuboCop do portão (GATE-003)."""
    project = plan.project
    own = "rubocop" if project.gem("rubocop") else "standardrb" if project.gem("standard") else None
    if own and shutil.which("bundle"):
        if staged:
            # Commit rápido: sintaxe com o Ruby do projeto; o linter do Gemfile roda no pre-push e no full.
            plan.add(Step("lint:ruby-sintaxe", "lint", "ruby -wc (Ruby do projeto)", ["ruby", "-wc"],
                          builtin="ruby_syntax", files=files, origin="projeto"))
        else:
            plan.add(Step("lint:ruby", "lint", own, ["bundle", "exec", own], origin="projeto"))
        return
    if own and not staged:
        plan.notes.append(f"Gemfile com {own}, mas sem `bundle` no PATH: o lint de Ruby usa o Ruby e o RuboCop "
                          "fixados pelo portão")
    managed = tools.ruby_env()
    plan.add(Step("lint:ruby-sintaxe", "lint", f"ruby -wc (Ruby {tools.RUBY['version']} do portão)",
                  [tools.path("ruby"), "-wc"], builtin="ruby_syntax", files=files, tools=("ruby",), env=managed))
    # Sem config na raiz, o padrão do kit entra como config de usuário (XDG) e não com --config: com --config o
    # RuboCop ignoraria toda .rubocop.yml aninhada, e os arquivos dela seriam verificados com regras erradas.
    rubocop_env = {**managed, **({} if Project.rubocop_config(project) else {"XDG_CONFIG_HOME": rubocop_xdg()})}
    # Verificação interna: roda o RuboCop e, se uma config pede um plugin fora do lock, explica qual e como resolver.
    plan.add(Step("lint:ruby", "lint", "rubocop (Ruby do portão)",
                  [*tools.rubocop_argv(), "--force-exclusion", "--cache", "false", "--format", "emacs"],
                  builtin="rubocop", files=files, tools=("ruby",), env=rubocop_env))


def rubocop_xdg():
    """Pasta XDG com o `.rubocop.yml` padrão do kit em rubocop/config.yml (config de usuário do RuboCop)."""
    folder = tools.home() / "defaults" / "xdg" / "rubocop"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "config.yml"
    content = defaults.FILES[".rubocop.yml"][1]
    if not path.is_file() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
    return str(folder.parent)


def version_satisfies(version, constraints):
    """Restrições no formato do Terraform e do RubyGems ('>= 1.5, < 2.0', '~> 1.6.0', '1.7.0')."""
    def parts(text):
        return tuple(int(p) for p in re.findall(r"\d+", text.split("-")[0])[:4])

    current = parts(version)
    for clause in (c.strip() for c in constraints.split(",") if c.strip()):
        match = re.match(r"^(~>|>=|<=|!=|=|>|<)?\s*v?(\S+)$", clause)
        if not match:
            return False
        operator, target = match.group(1) or "=", parts(match.group(2))
        size = max(len(current), len(target))
        a, b = current + (0,) * (size - len(current)), target + (0,) * (size - len(target))
        if operator == "~>":
            prefix = target[:max(len(target) - 1, 1)]
            ok = a >= b and current[:len(prefix)] == prefix
        else:
            ok = {"=": a == b, "!=": a != b, ">=": a >= b, ">": a > b, "<=": a <= b, "<": a < b}[operator]
        if not ok:
            return False
    return True


def _installed_terraform(name):
    """Versão do `terraform` ou `tofu` do PATH, ou None."""
    found = shutil.which(name)
    if not found:
        return None, None
    try:
        result = subprocess.run([found, "version", "-json"], capture_output=True, text=True, timeout=30,
                                env={**gitenv.clean(), "CHECKPOINT_DISABLE": "1"})
        return found, json.loads(result.stdout).get("terraform_version")
    except (OSError, ValueError, subprocess.SubprocessError):
        return found, None


def terraform_steps(plan):
    """`fmt -check` com o terraform ou tofu do sistema quando atende ao required_version; senão o OpenTofu fixado."""
    required = plan.project.terraform_required_version()
    refused = []
    for name in ("terraform", "tofu"):
        found, version = _installed_terraform(name)
        if not found:
            continue
        if version and all(version_satisfies(version, r) for r in required):
            plan.add(Step("lint:terraform", "lint", f"{name} fmt -check ({name} {version} do sistema)",
                          [found, "fmt", "-check", "-recursive", "-diff"], origin="projeto"))
            return
        refused.append(f"{name} {version or '(versão ilegível)'}")
    if refused:
        plan.notes.append(f"{', '.join(refused)} no PATH não atende a required_version "
                          f"({'; '.join(required)}): o lint de Terraform usa o OpenTofu fixado pelo portão")
    plan.add(Step("lint:terraform", "lint", f"tofu fmt -check (OpenTofu {tools.LOCK['binaries']['tofu']['version']} "
                  "do portão)", [tools.path("tofu"), "fmt", "-check", "-recursive", "-diff"], tools=("tofu",)))


def policy_steps(plan):
    if plan.project.workflows():
        plan.pending.append("GitHub Actions encontrado (" + ", ".join(plan.project.workflows()) + "): a regra é rodar "
                            "tudo localmente; migre cada workflow para o portão (procedures/LOCAL_GATE.md#migrar-actions) "
                            "e remova .github/workflows")
        plan.add(Step("lint:sem-actions", "lint", "sem GitHub Actions", builtin="no_actions",
                      files=plan.project.workflows()))


# ------------------------------------------------------------------ tipos
def type_steps(plan):
    project = plan.project
    if _commands(plan, "types", "types"):
        return
    target = project.make_target("typecheck", "types", "type-check")
    if target:
        plan.add(Step("types:make", "types", f"make {target}", ["make", target], origin="projeto"))
        return
    name = project.script("typecheck", "type-check", "types", "check:types", "tsc", "lint:types")
    if not name and project.script("check") and re.search(r"\b(tsc|vue-tsc|svelte-check)\b", project.script_text("check")):
        name = "check"
    if name:
        plan.add(Step("types:node", "types", f"script {name} do package.json", project.run_script(name),
                      origin="projeto"))
    elif project.has("typescript") and (project.root / "tsconfig.json").is_file():
        tsc = project.node_bin("tsc")
        if tsc:
            plan.add(Step("types:ts", "types", "tsc --noEmit", [str(tsc), "--noEmit", "-p", "tsconfig.json"],
                          origin="projeto"))
        else:
            plan.add(Step("types:ts", "types", "tsc", builtin="missing",
                          shell="TypeScript com tsconfig.json, mas node_modules/.bin/tsc não existe: "
                                "adicione typescript às devDependencies"))
    if project.has("python"):
        if project.mypy_config():
            plan.add(Step("types:python", "types", "mypy", [project.python(), "-m", "mypy", "."], origin="projeto"))
        elif project.pyright_config():
            pyright = project.node_bin("pyright")
            plan.add(Step("types:python", "types", "pyright", [str(pyright) if pyright else "pyright"],
                          origin="projeto"))


# ------------------------------------------------------------------ segurança
def security_steps(plan, refs=None, staged=None):
    project = plan.project
    stage = plan.stage
    hostpaths.exceptions(project.config)
    names = project.files if staged is None else staged
    if names:
        plan.add(Step("security:host-paths", "security", "caminhos absolutos da máquina em arquivo versionado",
                      builtin="host_paths", files=names))
    gitleaks = tools.path("gitleaks")
    common = ["--redact", "--no-banner", "--exit-code", "1", "--log-level", "warn"]
    if stage == "pre-commit":
        plan.add(Step("security:secrets", "security", "gitleaks (arquivos preparados)",
                      [gitleaks, "git", "--pre-commit", "--staged", *common], tools=("gitleaks",), git_index=True))
        return
    if stage == "pre-push":
        for number, log_opts in enumerate(refs or [], 1):
            plan.add(Step(f"security:secrets-{number}" if len(refs) > 1 else "security:secrets", "security",
                          f"gitleaks (commits enviados: {log_opts})",
                          [gitleaks, "git", f"--log-opts={log_opts}", *common], tools=("gitleaks",)))
    else:
        if env.is_git() and env.head() and env.shallow():
            # Raso: o gitleaks só veria a partir do commit raso e aprovaria calado. Reprova, sem aviso brando.
            plan.pending.append(env.SHALLOW)
            plan.add(Step("security:secrets-history", "security", "gitleaks (histórico da branch atual)",
                          builtin="missing", shell=env.SHALLOW))
        elif env.is_git() and env.head():
            # Só a branch atual: sem --log-opts o gitleaks varre todas as refs, inclusive internas
            # (refs/orca/*, stash, branches de outras sessões) que não serão publicadas.
            plan.add(Step("security:secrets-history", "security", "gitleaks (histórico da branch atual)",
                          [gitleaks, "git", "--log-opts=HEAD", *common], tools=("gitleaks",)))
        plan.add(Step("security:secrets-worktree", "security", "gitleaks (alterações não commitadas e arquivos novos)",
                      builtin="secrets_worktree", tools=("gitleaks",)))
    languages = {language for language in tools.RULE_DIRS if project.has(language)}
    if project.iac()["kubernetes"] or project.iac()["compose"]:
        languages.add("yaml")
    if languages:
        plan.add(Step("security:sast", "security", "opengrep (regras de segurança: " + ", ".join(sorted(languages)) + ")",
                      builtin="sast", tools=("opengrep", "rules"), files=sorted(languages)))
    else:
        plan.notes.append("Sem código analisável por SAST (só documentos e dados)")
    if project.manifests():
        plan.add(Step("security:deps", "security", "osv-scanner (dependências: " + ", ".join(project.manifests()[:6])
                      + ("…" if len(project.manifests()) > 6 else "") + ")", builtin="osv", tools=("osv-scanner",)))
    else:
        plan.notes.append("Nenhum manifesto ou lockfile de dependências encontrado para auditar")
    for module in project.go_modules():
        plan.add(Step(f"security:govulncheck-{module.strip('.') or 'raiz'}", "security", f"govulncheck em {module}",
                      builtin="govulncheck", cwd=module, tools=("govulncheck",)))
    if project.dockerfiles():
        plan.add(Step("security:dockerfile", "security", "hadolint (Dockerfile)",
                      [tools.path("hadolint"), "--failure-threshold", "warning"], tools=("hadolint",),
                      files=project.dockerfiles()))
    iac = project.trivy_files()
    if iac:
        kinds = {"docker": "Dockerfile", "compose": "Compose", "kubernetes": "Kubernetes", "helm": "Helm",
                 "terraform": "Terraform"}
        plan.add(Step("security:iac", "security", "trivy config (" + ", ".join(kinds[k] for k in kinds if k in iac)
                      + "; reprova em HIGH e CRITICAL)", builtin="trivy_config", tools=("trivy",),
                      files=sorted({f for files in iac.values() for f in files})))
    spec = project.config.get("security") or {}
    _commands(plan, "security", "security")
    if not spec.get("commands"):
        name = project.script("security", "audit")
        if name:
            plan.add(Step("security:node", "security", f"script {name} do package.json", project.run_script(name),
                          origin="projeto"))


def build(stage="full", refs=None, project=None):
    if stage not in STAGES:
        raise ValueError(f"Estágio desconhecido: {stage} (use {', '.join(STAGES)})")
    project = project or Project()
    plan = Plan(stage=stage, project=project, limits=limiting.load(project.config))
    skip = set((project.config.get("skip") or []))
    blocked = sorted(s for s in skip if s.startswith("security") or s.startswith("tests:ausentes"))
    if blocked:
        raise ValueError("gate.json não pode pular segurança nem a falta de testes: " + ", ".join(blocked))
    plan.skip = skip
    if stage == "pre-commit":
        staged = env.staged_files()
        lint_steps(plan, files=staged)
        security_steps(plan, staged=staged)
        return plan
    test_steps(plan)
    lint_steps(plan)
    policy_steps(plan)
    type_steps(plan)
    security_steps(plan, refs)
    _commands(plan, "advisory", "advisory")
    deps_steps(plan)
    return plan
