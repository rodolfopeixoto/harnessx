"""Instalação reproduzível das ferramentas do portão, com versão e sha256 de `tools-lock.json`.

Tudo fica por máquina em `~/.cache/rogp-gate` (ou `ROGP_GATE_HOME`), compartilhado
entre projetos e worktrees, igual ao ambiente de embeddings do motor de contexto:

- binários (gitleaks, opengrep, osv-scanner, hadolint, shellcheck, golangci-lint, tofu, trivy, biome)
  baixados das releases fixadas e conferidos pelo sha256 antes de ficarem executáveis;
- ruff, yamllint e rumdl num venv próprio, instalados com `--require-hashes --no-deps
  --only-binary=:all:`;
- govulncheck por `go install módulo@versão` (o Go confere o checksum no sumdb);
- Ruby portátil (jdx/ruby no Linux, rv-ruby no macOS) e RuboCop com as dependências, todos conferidos pelo sha256,
  para lint de Ruby em máquina sem Ruby do sistema (GATE-003);
- regras de segurança do semgrep-rules (formato aceito pelo opengrep) de um commit fixo, conferido pelo sha256;
- a base de vulnerabilidades do osv-scanner e a do Trivy (só no `verify.py image`), que são dado e não
  ferramenta: são atualizadas quando há rede e usadas do cache quando não há.

Linux e macOS, x86_64 e arm64. Outra plataforma é pendência explícita.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

from . import gitenv

LOCK = json.loads(Path(__file__).with_name("tools-lock.json").read_text(encoding="utf-8"))
# Só o bloco Python: trocar um binário ou as regras não reinstala o venv.
LOCK_DIGEST = hashlib.sha256(json.dumps(LOCK["python"], sort_keys=True).encode()).hexdigest()[:16]
PYTHON_MIN = tuple(int(x) for x in LOCK["python"]["python_min"].split("."))
VENV_TOOLS = ("ruff", "yamllint", "rumdl")
RUBY = LOCK["ruby"]
# Ruby e gems juntos: qualquer mudança no bloco instala de novo num diretório novo.
RUBY_DIGEST = hashlib.sha256(json.dumps(RUBY, sort_keys=True).encode()).hexdigest()[:16]
# Diretórios do semgrep-rules usados por linguagem detectada.
RULE_DIRS = {
    "python": ["python"], "javascript": ["javascript"], "typescript": ["typescript", "javascript"],
    "go": ["go"], "ruby": ["ruby"], "rust": ["rust"], "shell": ["bash"], "docker": ["dockerfile"],
    "terraform": ["terraform"], "yaml": ["yaml"], "html": ["html"], "java": ["java"], "kotlin": ["kotlin"],
    "php": ["php"], "csharp": ["csharp"], "c": ["c"], "swift": ["swift"], "scala": ["scala"], "elixir": ["elixir"],
}


class ToolError(RuntimeError):
    pass


def home() -> Path:
    if os.environ.get("ROGP_GATE_HOME"):
        return Path(os.environ["ROGP_GATE_HOME"]).expanduser()
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "rogp-gate"


def platform_key():
    system = {"Linux": "linux", "Darwin": "darwin"}.get(platform.system())
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "AMD64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(
        platform.machine())
    if not system or not arch:
        raise ToolError(f"plataforma sem binários fixados: {platform.system()} {platform.machine()} "
                        f"(suportadas: {', '.join(LOCK['platforms'])})")
    return f"{system}-{arch}"


# ------------------------------------------------------------------ binários
def binary_path(name) -> Path:
    spec = LOCK["binaries"][name]
    return home() / "bin" / f"{name}-{spec['version']}" / name


def _download(url, digest, target: Path, log):
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    hasher = hashlib.sha256()
    log(f"Baixando {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "rogp-gate"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:  # noqa: S310 — URL do lock
            while block := response.read(1 << 20):
                hasher.update(block)
                out.write(block)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise ToolError(f"download falhou ({url}): {error}") from error
    if hasher.hexdigest() != digest:
        partial.unlink(missing_ok=True)
        raise ToolError(f"sha256 inesperado em {url}: {hasher.hexdigest()} (esperado {digest}); arquivo descartado")
    partial.replace(target)
    return target


def install_binary(name, log=print):
    spec = LOCK["binaries"][name]
    entry = spec["platforms"].get(platform_key())
    if not entry:
        raise ToolError(f"{name} {spec['version']} sem binário para {platform_key()}")
    target = binary_path(name)
    marker = target.with_name(".sha256")
    if target.is_file() and marker.is_file() and marker.read_text().strip() == entry["sha256"]:
        return target
    folder = target.parent
    folder.mkdir(parents=True, exist_ok=True)
    download = _download(entry["url"], entry["sha256"], folder / Path(entry["url"]).name, log)
    if entry.get("member"):
        with tarfile.open(download) as archive:
            member = archive.getmember(entry["member"])
            if not member.isfile():
                raise ToolError(f"{entry['member']} não é arquivo em {download.name}")
            data = archive.extractfile(member).read()
        temp = target.with_name(name + ".tmp")
        temp.write_bytes(data)
        temp.replace(target)
        download.unlink()
    else:
        download.replace(target)
    target.chmod(0o755)
    marker.write_text(entry["sha256"] + "\n")
    return target


def binary_ok(name):
    target = binary_path(name)
    marker = target.with_name(".sha256")
    try:
        entry = LOCK["binaries"][name]["platforms"].get(platform_key())
    except ToolError:
        return False
    return bool(entry) and target.is_file() and marker.is_file() and marker.read_text().strip() == entry["sha256"]


# ------------------------------------------------------------------ venv (ruff, yamllint, rumdl)
def venv_dir() -> Path:
    return home() / "venv"


def venv_bin(name) -> Path:
    return venv_dir() / ("Scripts" if os.name == "nt" else "bin") / name


def venv_marker() -> Path:
    return home() / "venv.json"


def venv_ok():
    try:
        data = json.loads(venv_marker().read_text())
    except (OSError, ValueError):
        return False
    return data.get("lock") == LOCK_DIGEST and all(venv_bin(t).is_file() for t in VENV_TOOLS)


def requirements_text():
    lines = []
    for package in LOCK["python"]["packages"]:
        lines.append(" \\\n".join([f"{package['name']}=={package['version']}",
                                   *[f"    --hash=sha256:{h}" for h in package["sha256"]]]))
    return "\n".join(lines) + "\n"


def base_python():
    if sys.version_info[:2] >= PYTHON_MIN:
        return sys.executable
    for minor in range(15, PYTHON_MIN[1] - 1, -1):
        found = shutil.which(f"python3.{minor}")
        if found:
            return found
    return None


def install_venv(log=print):
    if venv_ok():
        return venv_dir()
    python = base_python()
    if not python:
        raise ToolError(f"o venv do portão pede Python >= {LOCK['python']['python_min']}")
    venv_marker().unlink(missing_ok=True)
    if venv_dir().exists():
        shutil.rmtree(venv_dir())
    log(f"Criando venv do portão em {venv_dir()}")
    home().mkdir(parents=True, exist_ok=True)
    created = subprocess.run([python, "-m", "venv", str(venv_dir())], capture_output=True, text=True)
    if created.returncode:
        raise ToolError("venv falhou: " + (created.stderr.strip()[-300:] or "sem detalhe")
                        + " (instale o pacote python3-venv do sistema)")
    requirements = home() / "requirements.lock.txt"
    requirements.write_text(requirements_text(), encoding="utf-8")
    log("Instalando ruff, yamllint e rumdl com versões e hashes fixos")
    pip = subprocess.run([str(venv_bin("python")), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                          "--no-deps", "--only-binary=:all:", "--require-hashes", "-r", str(requirements)],
                         capture_output=True, text=True)
    if pip.returncode:
        raise ToolError("pip falhou: " + (pip.stderr.strip() or pip.stdout.strip())[-500:])
    missing = [t for t in VENV_TOOLS if not venv_bin(t).is_file()]
    if missing:
        raise ToolError(f"venv sem {', '.join(missing)} após a instalação")
    venv_marker().write_text(json.dumps({"lock": LOCK_DIGEST, "python": python}) + "\n")
    return venv_dir()


# ------------------------------------------------------------------ regras do opengrep
def rules_dir() -> Path:
    return home() / "rules" / LOCK["rules"]["semgrep-rules"]["commit"]


# Versão do filtro que escolhe as regras do cache: mudou o filtro, o cache é refeito.
RULES_FILTER = 2


def rules_ok():
    marker = rules_dir() / ".complete"
    try:
        return json.loads(marker.read_text(encoding="utf-8")).get("filter") == RULES_FILTER
    except (OSError, ValueError):
        return False


def _is_rule_file(name, data):
    if not name.endswith((".yaml", ".yml")) or name.endswith((".test.yaml", ".test.yml", ".fixed.yaml")):
        return False
    return data.lstrip().startswith(b"rules:") or b"\nrules:" in data[:4000]


_SUBCATEGORY = re.compile(rb"subcategory:[ \t]*(?:\[([^\]\n]*)\]|([^\s#][^\n#]*)|((?:\r?\n[ \t]*-[ \t]*[^\n]+)+))")


def _rules_of(data):
    """Texto de cada regra: os itens da lista `rules:` no topo do arquivo, pela indentação do primeiro."""
    data = data.replace(b"\r\n", b"\n")
    head = re.search(rb"(?m)^rules:[ \t]*\n(?:[ \t]*(?:#[^\n]*)?\n)*([ \t]*)- ", data)
    if not head:
        return []
    body = data[head.start(1):]
    return re.split(rb"(?m)^" + re.escape(head.group(1)) + rb"- ", body)[1:]


def is_audit_only(data):
    """Todas as regras do arquivo têm metadata.subcategory audit (o conjunto padrão do registro as exclui
    por essa metadata). Arquivo com alguma regra vuln, ou sem subcategory, fica."""
    rules = _rules_of(data)
    if not rules:
        return False
    for rule in rules:
        match = _SUBCATEGORY.search(rule)
        if not match:
            return False
        values = re.findall(rb"[A-Za-z_-]+", match.group(1) or match.group(2) or match.group(3))
        if b"audit" not in values:
            return False
    return True


def install_rules(log=print):
    if rules_ok():
        return rules_dir()
    spec = LOCK["rules"]["semgrep-rules"]
    folder = rules_dir()
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    archive_path = _download(spec["url"], spec["sha256"], folder.parent / f"{spec['commit']}.tar.gz", log)
    wanted = {d for dirs in RULE_DIRS.values() for d in dirs}
    count = 0
    with tarfile.open(archive_path) as archive:
        for member in archive.getmembers():
            parts = member.name.split("/")
            # Só regras de segurança; "audit" tem baixa confiança e o conjunto padrão do registro as exclui
            # pela metadata subcategory, que vale também fora das pastas audit.
            if (not member.isfile() or len(parts) < 3 or parts[1] not in wanted or "security" not in parts
                    or "audit" in parts or ".." in parts):
                continue
            data = archive.extractfile(member).read()
            if not _is_rule_file(parts[-1], data) or is_audit_only(data):
                continue
            target = folder.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            count += 1
    archive_path.unlink()
    (folder / ".complete").write_text(json.dumps({"commit": spec["commit"], "filter": RULES_FILTER,
                                                         "rules_files": count}) + "\n")
    return folder


def rule_paths(languages):
    found = []
    for language in sorted(languages):
        for name in RULE_DIRS.get(language, []):
            path = rules_dir() / name
            if path.is_dir() and path not in found:
                found.append(path)
    return found


# ------------------------------------------------------------------ Go (govulncheck)
def go_tool_path(name) -> Path:
    spec = LOCK["go"][name]
    return home() / "go" / f"{name}-{spec['version']}" / name


def install_go_tool(name, log=print):
    target = go_tool_path(name)
    if target.is_file():
        return target
    go = shutil.which("go")
    if not go:
        raise ToolError(f"{name} pede o Go instalado (projeto Go sem `go` no PATH)")
    spec = LOCK["go"][name]
    log(f"Instalando {spec['package']}@{spec['version']} (checksum conferido no sumdb do Go)")
    # Checksum sempre conferido no sumdb, mesmo que o ambiente do usuário o desligue.
    env = {**os.environ, "GOBIN": str(target.parent), "GOFLAGS": "-mod=mod", "GO111MODULE": "on",
           "GOSUMDB": "sum.golang.org", "GONOSUMDB": "", "GOPRIVATE": "", "GOINSECURE": ""}
    built = subprocess.run([go, "install", f"{spec['package']}@{spec['version']}"], capture_output=True, text=True,
                           env=env, cwd=str(home()))
    if built.returncode or not target.is_file():
        raise ToolError(f"go install {name} falhou: " + (built.stderr.strip() or built.stdout.strip())[-400:])
    return target


# ------------------------------------------------------------------ Ruby gerenciado (runtime + RuboCop)
def ruby_dir() -> Path:
    return home() / "ruby" / f"{RUBY['version']}-{RUBY_DIGEST}"


def ruby_root() -> Path:
    entry = RUBY["platforms"].get(platform_key()) or {}
    return ruby_dir() / (entry.get("root") or "ruby")


def gem_home() -> Path:
    return ruby_dir() / "gems"


def ruby_env():
    """Ambiente do Ruby gerenciado: só as gems fixadas, sem herdar opções do Ruby do usuário."""
    # GEM_PATH explícito: as gems fixadas e as que vêm com o Ruby (json, prism, racc), nunca as do usuário.
    abi = ".".join(RUBY["version"].split(".")[:2]) + ".0"
    bundled = ruby_root() / "lib" / "ruby" / "gems" / abi
    return {"GEM_HOME": str(gem_home()), "GEM_PATH": os.pathsep.join([str(gem_home()), str(bundled)]), "RUBYOPT": "", "RUBYLIB": "",
            "BUNDLE_GEMFILE": ""}


def rubocop_argv():
    return [str(ruby_root() / "bin" / "ruby"), str(gem_home() / "bin" / "rubocop")]


def ruby_ok():
    try:
        entry = RUBY["platforms"].get(platform_key())
        data = json.loads((ruby_dir() / ".complete").read_text())
    except (ToolError, OSError, ValueError):
        return False
    return bool(entry) and data.get("sha256") == entry["sha256"] and (ruby_root() / "bin" / "ruby").is_file()


def _offline(what, error):
    return ToolError(f"{what} não instalado: {error}. Sem rede e sem cache em {ruby_dir()}; conecte a máquina e rode "
                     "`verify.py tools install` (depois disso o lint de Ruby roda offline)")


def _extract(archive_path, folder):
    with tarfile.open(archive_path) as archive:
        if hasattr(tarfile, "data_filter"):
            archive.extractall(folder, filter="data")
            return
        for member in archive.getmembers():
            target = (folder / member.name).resolve()
            if not str(target).startswith(str(folder.resolve()) + os.sep) or member.isdev():
                raise ToolError(f"caminho inseguro no pacote do Ruby: {member.name}")
            if member.issym() and not str((target.parent / member.linkname).resolve()).startswith(
                    str(folder.resolve()) + os.sep):
                raise ToolError(f"link inseguro no pacote do Ruby: {member.name}")
        archive.extractall(folder)  # noqa: S202 — membros conferidos acima (Python sem tarfile.data_filter)


def install_ruby(log=print):
    """Ruby portátil + RuboCop, cada arquivo conferido pelo sha256 do lock. Sem root, só em home()."""
    if ruby_ok():
        return ruby_dir()
    entry = RUBY["platforms"].get(platform_key())
    if not entry:
        raise ToolError(f"Ruby {RUBY['version']} sem pacote para {platform_key()}")
    folder = ruby_dir()
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    try:
        archive_path = _download(entry["url"], entry["sha256"], folder.parent / Path(entry["url"]).name, log)
    except ToolError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise _offline(f"Ruby {RUBY['version']}", error) from error
    try:
        _extract(archive_path, folder)
    finally:
        archive_path.unlink(missing_ok=True)
    # Sem bibliotecas estáticas, cabeçalhos e documentação: o portão não compila extensões (só gems puras).
    for extra in [*(ruby_root() / "lib").glob("*.a"), ruby_root() / "include", ruby_root() / "share"]:
        if extra.is_dir() and not extra.is_symlink():
            shutil.rmtree(extra)
        elif extra.exists() or extra.is_symlink():
            extra.unlink()
    ruby = ruby_root() / "bin" / "ruby"
    if not ruby.is_file():
        raise ToolError(f"pacote do Ruby sem {entry.get('root')}/bin/ruby")
    downloads = folder / "gem-downloads"
    gems = []
    try:
        for gem in RUBY["gems"]:
            name = f"{gem['name']}-{gem['version']}.gem"
            gems.append(_download(f"https://rubygems.org/downloads/{name}", gem["sha256"], downloads / name, log))
    except ToolError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise _offline("RuboCop", error) from error
    log(f"Instalando RuboCop {next(g['version'] for g in RUBY['gems'] if g['name'] == 'rubocop')} no Ruby gerenciado")
    # Sem GIT_* do hook nem opções do Ruby do usuário: só o Ruby e as gems fixadas.
    command_env = {**gitenv.clean(), **ruby_env()}

    def run(argv, what):
        try:
            result = subprocess.run(argv, capture_output=True, text=True, env=command_env, cwd=str(folder))
        except OSError as error:
            shutil.rmtree(folder, ignore_errors=True)
            raise ToolError(f"{what}: {error}") from error
        if result.returncode:
            shutil.rmtree(folder, ignore_errors=True)
            raise ToolError(f"{what}: " + (result.stderr.strip() or result.stdout.strip())[-500:])
        return result

    run([str(ruby), str(ruby.with_name("gem")), "install", "--local", "--ignore-dependencies", "--no-document",
         "--install-dir", str(gem_home()), "--bindir", str(gem_home() / "bin"), *map(str, gems)], "gem install falhou")
    shutil.rmtree(downloads, ignore_errors=True)
    check = run([*rubocop_argv(), "--version"], "RuboCop instalado não executa")
    # Cada plugin fixado carrega junto com o RuboCop (mesmas versões das dependências), como numa config real.
    run([str(ruby), "-e", "ARGV.each { |name| require name }", "rubocop", *RUBY.get("plugins", [])],
        "plugins do RuboCop não carregam")
    (folder / ".complete").write_text(json.dumps({"sha256": entry["sha256"], "rubocop": check.stdout.strip()}) + "\n")
    return folder


# ------------------------------------------------------------------ base do osv-scanner
def osv_db_dir() -> Path:
    # ROGP_GATE_OSV_DB: outra pasta para a base (testes do kit simulam um ecossistema ainda sem base).
    path = Path(os.environ["ROGP_GATE_OSV_DB"]) if os.environ.get("ROGP_GATE_OSV_DB") else home() / "osv-db"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ------------------------------------------------------------------ conjunto
def status(names):
    """{ferramenta: ok?} para as ferramentas pedidas."""
    result = {}
    for name in names:
        if name in LOCK["binaries"]:
            result[name] = binary_ok(name)
        elif name == "venv":
            result[name] = venv_ok()
        elif name == "rules":
            result[name] = rules_ok()
        elif name == "ruby":
            result[name] = ruby_ok()
        elif name in LOCK["go"]:
            result[name] = go_tool_path(name).is_file()
        else:
            raise KeyError(name)
    return result


def ensure(names, log=print):
    """Instala o que falta; devolve a lista de problemas (vazia quando tudo ficou pronto)."""
    problems = []
    for name, ok in status(names).items():
        if ok:
            continue
        try:
            if name in LOCK["binaries"]:
                install_binary(name, log)
            elif name == "venv":
                install_venv(log)
            elif name == "rules":
                install_rules(log)
            elif name == "ruby":
                install_ruby(log)
            else:
                install_go_tool(name, log)
        except (ToolError, OSError, tarfile.TarError, KeyError) as error:
            problems.append(f"{name}: {error}")
    return problems


def path(name) -> str:
    if name in LOCK["binaries"]:
        return str(binary_path(name))
    if name in VENV_TOOLS:
        return str(venv_bin(name))
    if name in LOCK["go"]:
        return str(go_tool_path(name))
    if name == "ruby":
        return str(ruby_root() / "bin" / "ruby")
    raise KeyError(name)


def provider(name):
    """Qual item instalável fornece a ferramenta (para mensagens e ensure)."""
    if name in LOCK["binaries"] or name in LOCK["go"] or name == "ruby":
        return name
    if name in VENV_TOOLS:
        return "venv"
    raise KeyError(name)


def describe():
    rows = [f"{name} {spec['version']}" for name, spec in LOCK["binaries"].items()]
    rows += [f"{p['name']} {p['version']}" for p in LOCK["python"]["packages"]]
    rows += [f"{name} {spec['version']}" for name, spec in LOCK["go"].items()]
    rows += [f"ruby {RUBY['version']} (jdx/ruby no Linux, rv-ruby no macOS)"]
    rows += [f"{g['name']} {g['version']}" for g in RUBY["gems"]]
    rows += [f"semgrep-rules {LOCK['rules']['semgrep-rules']['commit'][:12]}"]
    return rows
