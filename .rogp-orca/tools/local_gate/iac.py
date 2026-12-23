"""Trivy gerenciado (GATE-004): configuração de IaC no portão e scan de imagem fora dele.

- `config_scan`: passo `security:iac` dos estágios `full` e `pre-push`. Roda `trivy config` sem rede, com as
  checagens embutidas no binário fixado (Dockerfile, Kubernetes, Helm e Terraform) e as políticas Rego do kit
  para Compose, que o Trivy não analisa sozinho. Reprova em HIGH e CRITICAL. As checagens de Dockerfile que o
  hadolint já tem ficam de fora: um achado reprova uma vez só, pela ferramenta que já cuida dele.
- `scan_image`: comando de release `verify.py image <imagem>`. Escaneia uma imagem construída localmente
  (Docker ou Podman, ou um tarball/pasta OCI), reprova em HIGH e CRITICAL e grava um SBOM CycloneDX.
  A base de vulnerabilidades é dado, como a do osv-scanner: atualizada quando tem mais de 24 h e há rede;
  sem rede, usa o cache e avisa; sem cache, falha.

Dispensa de achado, na raiz do projeto:
- `.trivyignore.yaml` (formato do Trivy): por arquivo. Cada entrada precisa de `id`, `paths` e `statement` (a
  justificativa); `expired_at` é opcional. Entrada sem `paths` ou sem `statement` reprova o passo.
- `.trivyignore`: por ID, no repositório inteiro. Cada entrada com o motivo num comentário logo acima e o prazo em
  `exp:AAAA-MM-DD`. Entrada sem motivo ou sem prazo reprova o passo.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile

from . import env, gitenv, tools

SEVERITY = "HIGH,CRITICAL"
# Código de saída do Trivy quando há achado. O Trivy sai com 1 em erro fatal, então achado precisa de outro.
FOUND = 5
DB_MAX_AGE_HOURS = 24
# Proxy inalcançável: o `trivy config` não tem nada a buscar na rede (checagens embutidas no binário fixado),
# e assim um módulo Terraform remoto nunca é baixado durante o portão.
NO_NETWORK = "http://127.0.0.1:9"
COMMON = ["--disable-telemetry", "--skip-version-check", "--skip-check-update", "--quiet"]
CONFIG_SCANNERS = "dockerfile,kubernetes,helm,terraform"

# Checagem de Dockerfile do Trivy -> regra do hadolint que já cobre o mesmo achado (conferido com hadolint
# 2.16.1 e Trivy 0.77.0, um Dockerfile por par). O hadolint reprova o Dockerfile no pre-commit, no pre-push e no
# full; o Trivy fica só com o que o hadolint não tem (DS-0002 sem USER, DS-0017, DS-0030).
HADOLINT_EQUIVALENT = {
    "DS-0001": "DL3007", "DS-0005": "DL3020", "DS-0006": "DL3023", "DS-0007": "DL4004", "DS-0008": "DL3011",
    "DS-0009": "DL3000", "DS-0010": "DL3004", "DS-0011": "DL3021", "DS-0012": "DL3024", "DS-0013": "DL3003",
    "DS-0014": "DL4001", "DS-0015": "DL3032", "DS-0016": "DL4003", "DS-0019": "DL3040", "DS-0020": "DL3036",
    "DS-0021": "DL3014", "DS-0022": "DL4000", "DS-0023": "DL3012", "DS-0025": "DL3019", "DS-0027": "DL3040",
    "DS-0029": "DL3015", "DS-0031": "DL3064",
}

_REGO_HEAD = """# METADATA
# title: {title}
# description: {description}
# custom:
#   id: {id}
#   avd_id: {id}
#   severity: {severity}
#   short_code: {short}
#   recommended_action: {action}
#   input:
#     selector:
#     - type: yaml
package user.rogp.compose.{package}

import rego.v1

services := input.services if {{
    is_object(input.services)
}} else := {{}}

"""

_MOUNT = """
mount_source(volume) := source if {
    is_string(volume)
    parts := split(volume, ":")
    count(parts) > 1
    source := trim_right(parts[0], "/")
}

mount_source(volume) := source if {
    is_object(volume)
    volume.type == "bind"
    source := trim_right(volume.source, "/")
}
"""

# Políticas do kit para Compose: o Trivy não tem scanner de Compose; estas checagens rodam como YAML genérico.
COMPOSE_CHECKS = {
    "privileged": ({
        "id": "ROGP-COMPOSE-001", "severity": "CRITICAL", "short": "no-privileged",
        "title": "Serviço do Compose com privileged",
        "description": "privileged dá ao contêiner todos os dispositivos e capacidades do host.",
        "action": "Remova privileged e conceda só a capacidade necessária em cap_add.",
    }, """deny contains res if {
    some name, service in services
    service.privileged == true
    res := result.new(sprintf("serviço %q com privileged: true", [name]), service)
}
"""),
    "socket": ({
        "id": "ROGP-COMPOSE-002", "severity": "CRITICAL", "short": "no-container-socket",
        "title": "Socket do Docker, Podman ou containerd montado no contêiner",
        "description": "Quem fala com o socket do motor de contêineres controla o host.",
        "action": "Não monte o socket; use um proxy de API com permissões mínimas se precisar.",
    }, """deny contains res if {
    some name, service in services
    some volume in service.volumes
    source := mount_source(volume)
    regex.match(`(docker|podman|containerd)\\.sock$`, source)
    res := result.new(sprintf("serviço %q monta %s", [name, source]), service)
}
""" + _MOUNT),
    "host-namespaces": ({
        "id": "ROGP-COMPOSE-003", "severity": "HIGH", "short": "no-host-namespaces",
        "title": "Serviço do Compose compartilha namespace do host",
        "description": "network_mode, pid, ipc, userns_mode ou cgroup host tiram o isolamento do contêiner.",
        "action": "Remova o modo host e publique só as portas necessárias.",
    }, """deny contains res if {
    some name, service in services
    some key in ["network_mode", "pid", "ipc", "userns_mode", "cgroup"]
    service[key] == "host"
    res := result.new(sprintf("serviço %q com %s: host", [name, key]), service)
}
"""),
    "capabilities": ({
        "id": "ROGP-COMPOSE-004", "severity": "HIGH", "short": "no-dangerous-capabilities",
        "title": "Serviço do Compose com capacidade perigosa",
        "description": "ALL, SYS_ADMIN, SYS_PTRACE, SYS_MODULE, SYS_RAWIO, NET_ADMIN, DAC_READ_SEARCH e BPF "
                       "permitem escapar do contêiner ou controlar o host.",
        "action": "Remova a capacidade de cap_add.",
    }, """dangerous := {"ALL", "SYS_ADMIN", "SYS_PTRACE", "SYS_MODULE", "SYS_RAWIO", "NET_ADMIN", "DAC_READ_SEARCH", "BPF"}

deny contains res if {
    some name, service in services
    some capability in service.cap_add
    trim_prefix(upper(capability), "CAP_") in dangerous
    res := result.new(sprintf("serviço %q com cap_add %s", [name, capability]), service)
}
"""),
    "security-opt": ({
        "id": "ROGP-COMPOSE-005", "severity": "HIGH", "short": "no-unconfined",
        "title": "Serviço do Compose sem seccomp, AppArmor ou SELinux",
        "description": "security_opt unconfined ou label disable desliga o confinamento do contêiner.",
        "action": "Remova a opção de security_opt.",
    }, """deny contains res if {
    some name, service in services
    some option in service.security_opt
    regex.match(`^(seccomp|apparmor|systempaths)[:=]unconfined$|^label[:=]disable$`, lower(option))
    res := result.new(sprintf("serviço %q com security_opt %s", [name, option]), service)
}
"""),
    "host-paths": ({
        "id": "ROGP-COMPOSE-006", "severity": "HIGH", "short": "no-sensitive-host-paths",
        "title": "Pasta sensível do host montada no contêiner",
        "description": "Montar /, /etc, /proc, /sys, /boot, /dev, /root ou /var/lib/docker expõe o host.",
        "action": "Monte só a pasta da aplicação, de preferência somente leitura.",
    }, """sensitive := {"", "/etc", "/proc", "/sys", "/boot", "/dev", "/root", "/var/lib/docker"}

deny contains res if {
    some name, service in services
    some volume in service.volumes
    source := mount_source(volume)
    startswith(concat("", [source, "/"]), "/")
    source in sensitive
    res := result.new(sprintf("serviço %q monta %s do host", [name, shown(source)]), service)
}

shown(source) := "/" if source == ""

else := source
""" + _MOUNT),
}


def compose_rego():
    """{arquivo: texto} das políticas de Compose do kit."""
    return {f"compose_{name.replace('-', '_')}.rego": _REGO_HEAD.format(package=name.replace("-", "_"), **meta) + body
            for name, (meta, body) in COMPOSE_CHECKS.items()}


def checks_dir() -> Path:
    """Políticas do kit materializadas no cache (a pasta muda quando o texto muda)."""
    files = compose_rego()
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    folder = tools.home() / "trivy-checks" / digest
    if not (folder / ".complete").is_file():
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")
        (folder / ".complete").write_text(digest + "\n")
    return folder


def cache_dir() -> Path:
    # ROGP_GATE_TRIVY_CACHE: outra pasta para a base (testes do kit simulam máquina sem cache).
    override = os.environ.get("ROGP_GATE_TRIVY_CACHE")
    path = Path(override) if override else tools.home() / "trivy"
    path.mkdir(parents=True, exist_ok=True)
    return path


def trivy_env(offline=False):
    """Sem GIT_* do hook e sem TRIVY_* do usuário (que mudariam severidade, ignorefile ou fonte da base)."""
    environment = {k: v for k, v in gitenv.clean().items() if not k.startswith("TRIVY_")}
    if offline:
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY", "all_proxy"):
            environment[key] = NO_NETWORK
        for key in ("NO_PROXY", "no_proxy"):
            environment.pop(key, None)
    return environment


def run(argv, offline=False, cwd=None, split=False):
    """(código, saída) ou, com split, (código, stdout, stderr). OSError (binário ausente, sem permissão) vira
    código 127 com o motivo."""
    try:
        result = subprocess.run(argv, capture_output=True, text=True, env=trivy_env(offline),
                                cwd=str(cwd or env.ROOT))
    except OSError as error:
        message = f"Trivy não executou: {argv[0]}: {error.strerror or error}"
        return (127, "", message) if split else (127, message)
    if split:
        return result.returncode, result.stdout or "", result.stderr or ""
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def findings(report):
    """Uma linha por achado: `arquivo:linha ID (SEVERIDADE) mensagem`."""
    lines = []
    for result in report.get("Results") or []:
        for item in result.get("Misconfigurations") or []:
            if item.get("Status") != "FAIL":
                continue
            start = (item.get("CauseMetadata") or {}).get("StartLine")
            where = f"{result.get('Target')}:{start}" if start else result.get("Target")
            link = item.get("PrimaryURL") or ""
            lines.append(f"{where} {item.get('ID')} ({item.get('Severity')}) {item.get('Message') or item.get('Title')}"
                         + (f" · {link}" if link else ""))
    return lines


# ------------------------------------------------------------------ .trivyignore
_EXP = re.compile(r"(?:^|\s)exp:(\d{4}-\d{2}-\d{2})(?:\s|$)")


def ignore_problems(text):
    """Entradas do .trivyignore sem motivo (comentário logo acima) ou sem prazo (exp:AAAA-MM-DD)."""
    problems, reason = [], False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            reason = False
            continue
        if line.startswith("#"):
            reason = reason or bool(line.lstrip("#").strip())
            continue
        match = _EXP.search(line)
        if not reason:
            problems.append(f".trivyignore:{number}: `{line}` sem o motivo num comentário logo acima")
        if not match:
            problems.append(f".trivyignore:{number}: `{line}` sem prazo (acrescente exp:AAAA-MM-DD)")
        else:
            try:
                date.fromisoformat(match.group(1))
            except ValueError:
                problems.append(f".trivyignore:{number}: data inválida em `{line}`")
    return problems


def _line_of(problem):
    match = re.match(r"^[^:]+:(\d+):", problem)
    return int(match.group(1)) if match else 0


def text_ignore(text, today=None):
    """IDs do `.trivyignore` ainda no prazo, com o motivo do comentário acima (o Trivy não lê o comentário)."""
    today = today or date.today()
    found, reason = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            reason = ""
            continue
        if line.startswith("#"):
            reason = reason or line.lstrip("#").strip()
            continue
        match = _EXP.search(line)
        try:
            if match and today > date.fromisoformat(match.group(1)):
                continue  # vencida: o achado volta a reprovar
        except ValueError:
            continue  # data inválida já reprova em ignore_problems
        found.append((line.split()[0], reason))
    return found


YAML_IGNORE = ".trivyignore.yaml"
_SECTIONS = ("misconfigurations", "vulnerabilities", "secrets", "licenses")
_FIELDS = ("id", "paths", "statement", "expired_at")
_KEY = re.compile(r"^([A-Za-z_]+):(?:\s+(.*))?$")
_DOUBLE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*(?:#.*)?$')
_SINGLE = re.compile(r"^'((?:[^']|'')*)'\s*(?:#.*)?$")


def _scalar(raw):
    raw = raw.strip()
    if raw.startswith('"'):
        match = _DOUBLE.match(raw)
        if not match:
            raise ValueError(raw)
        return json.loads(f'"{match.group(1)}"')
    if raw.startswith("'"):
        match = _SINGLE.match(raw)
        if not match:
            raise ValueError(raw)
        return match.group(1).replace("''", "'")
    return re.sub(r"(^|\s+)#.*$", "", raw).strip()


def _flow_list(raw):
    inner = re.sub(r"\s+#.*$", "", raw.strip())
    if not (inner.startswith("[") and inner.endswith("]")):
        raise ValueError(raw)
    inner = inner[1:-1].strip()
    return [_scalar(part) for part in inner.split(",")] if inner else []


def _value(raw):
    raw = (raw or "").strip()
    if raw.startswith("["):
        return _flow_list(raw)
    return _scalar(raw)


def parse_yaml_ignore(text):
    """Lê o `.trivyignore.yaml` no formato do Trivy (seções com listas de entradas `id`, `paths`, `statement`,
    `expired_at`), sem depender de PyYAML. O que foge desse formato vira problema com a linha, nunca é ignorado.
    Devolve (entradas como (seção, linha, campos), problemas)."""
    entries, problems = [], []
    section = item = open_list = block = None
    key_col = dash_col = 0

    def problem(number, message):
        problems.append(f"{YAML_IGNORE}:{number}: {message}")

    def finish_block():
        key, style, parts = block
        lines = [part for part in parts]
        while lines and not lines[-1].strip():
            lines.pop()
        item[key] = ("\n" if style == "|" else " ").join(line.strip() for line in lines)

    for number, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        col = len(raw) - len(raw.lstrip(" "))
        if block:
            if not stripped or col > key_col:
                block[2].append(raw)
                continue
            finish_block()
            block = None
        if not stripped or stripped.startswith("#"):
            continue
        if raw.lstrip(" ").startswith("\t"):
            problem(number, "tab na indentação; use espaços")
            continue
        if col == 0 and not stripped.startswith("-"):
            match = _KEY.match(stripped)
            value = re.sub(r"\s*#.*$", "", match.group(2) or "") if match else ""
            if not match or match.group(1) not in _SECTIONS or value not in ("", "[]"):
                problem(number, f"`{stripped}` não é seção do Trivy ({', '.join(_SECTIONS)})")
                section = None
                continue
            section, item, open_list = match.group(1), None, None
            continue
        if section is None:
            problem(number, f"`{stripped}` fora de uma seção ({', '.join(_SECTIONS)})")
            continue
        if stripped == "-" or stripped.startswith("- "):
            body = stripped[1:].strip()
            if open_list is not None and col > dash_col:
                try:
                    item[open_list].append(_scalar(body))
                except ValueError:
                    problem(number, f"valor inválido em `{stripped}`")
                continue
            dash_col, key_col, open_list = col, col + 2, None
            item = {"_line": number}
            entries.append((section, number, item))
            if not body:
                continue
            stripped = body
        elif item is None or col != key_col:
            problem(number, f"indentação inesperada em `{stripped}`")
            continue
        match = _KEY.match(stripped)
        if not match:
            problem(number, f"`{stripped}` não é `campo: valor`")
            continue
        key, value = match.group(1), (match.group(2) or "").strip()
        if key not in _FIELDS:
            problem(number, f"campo `{key}` não aceito (use {', '.join(_FIELDS)})")
            continue
        open_list = None
        if not value or value.startswith("#"):
            item[key] = []
            open_list = key
        elif re.match(r"^[|>][-+]?\s*(#.*)?$", value):
            block = (key, value[0], [])
        else:
            try:
                item[key] = _value(value)
            except ValueError:
                problem(number, f"valor inválido em `{stripped}`")
    if block:
        finish_block()
    return entries, problems


def yaml_ignore(text, today=None):
    """Entradas válidas e ainda no prazo do `.trivyignore.yaml`, e os problemas: cada entrada precisa de `id`,
    de `paths` (a dispensa vale só para esses arquivos) e de `statement` (a justificativa)."""
    today = today or date.today()
    entries, problems = parse_yaml_ignore(text)
    valid = {name: [] for name in _SECTIONS}
    for section, number, item in entries:
        where = f"{YAML_IGNORE}:{number}: {section}"
        ident = item.get("id")
        if not isinstance(ident, str) or not ident:
            problems.append(f"{where}: entrada sem `id`")
            continue
        paths = item.get("paths")
        statement = item.get("statement")
        bad = []
        if not isinstance(paths, list) or not [p for p in paths if p]:
            bad.append("sem `paths` (a dispensa vale só para os arquivos listados; para o repositório inteiro, "
                       "use o .trivyignore com motivo e prazo)")
        elif any(not isinstance(p, str) or not p or p.startswith("/") or ".." in PurePosixPath(p).parts
                 for p in paths):
            bad.append("`paths` precisa de caminhos relativos à raiz do repositório, sem `..`")
        if not isinstance(statement, str) or not statement.strip():
            bad.append("sem `statement` (a justificativa de por que o achado não se aplica)")
        expired = item.get("expired_at")
        until = None
        if expired is not None:
            try:
                until = date.fromisoformat(str(expired))
            except ValueError:
                bad.append(f"`expired_at` inválido ({expired}); use AAAA-MM-DD")
        if bad:
            problems += [f"{where} {ident}: {message}" for message in bad]
            continue
        if until and today > until:
            continue  # vencida: o achado volta a reprovar
        valid[section].append({"id": ident, "paths": paths, "statement": statement.strip()})
    return valid, sorted(problems, key=_line_of)


def ignorefile(folder: Path):
    """Arquivo de dispensa usado pelo Trivy, em YAML (o único formato com dispensa por arquivo): equivalentes do
    hadolint, `.trivyignore` (vale no repositório inteiro) e `.trivyignore.yaml` (vale só nos `paths` de cada
    entrada) do projeto. Devolve (caminho, problemas). Os arquivos do projeto nunca são alterados."""
    own = env.ROOT / ".trivyignore"
    text = own.read_text(encoding="utf-8") if own.is_file() else ""
    problems = ignore_problems(text)
    scoped = env.ROOT / YAML_IGNORE
    combined, extra = yaml_ignore(scoped.read_text(encoding="utf-8")) if scoped.is_file() else (
        {name: [] for name in _SECTIONS}, [])
    problems += extra
    if (env.ROOT / ".trivyignore.yml").is_file():
        problems.append(f".trivyignore.yml: o portão só lê {YAML_IGNORE}; renomeie o arquivo")
    combined["misconfigurations"] += [{"id": check, "statement": f"hadolint {rule} já reprova (GATE-004)"}
                                      for check, rule in sorted(HADOLINT_EQUIVALENT.items())]
    for ident, reason in text_ignore(text):
        for name in _SECTIONS:  # o .trivyignore vale para qualquer tipo de achado
            combined[name].append({"id": ident, "statement": reason})
    path = folder / "trivyignore.yaml"  # JSON é YAML válido; o Trivy escolhe o formato pela extensão
    path.write_text(json.dumps(combined, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path, problems


# ------------------------------------------------------------------ portão: trivy config
def _copy_tree(files, target: Path):
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for name in files:
        source = env.ROOT / name
        if not source.is_file():
            continue
        destination = target.joinpath(*PurePosixPath(name).parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    return target


def config_scan(project, work: Path):
    """Passo security:iac. Analisa uma cópia só dos arquivos do Git (nada ignorado, nada de .terraform/)."""
    found = project.trivy_files()
    work.mkdir(parents=True, exist_ok=True)
    ignore, problems = ignorefile(work)
    if problems:
        return 1, ("Dispensa inválida (procedures/LOCAL_GATE.md#falsos-positivos):\n"
                   + "\n".join(problems))
    base = [tools.path("trivy"), "config", "--cache-dir", str(cache_dir()), "--cache-backend", "memory", *COMMON,
            "--severity", SEVERITY, "--exit-code", str(FOUND), "--ignorefile", str(ignore), "--format", "json"]
    runs = []
    main = sorted({f for kind, files in found.items() if kind != "compose" for f in files})
    if main:
        runs.append(("Dockerfile, Kubernetes, Helm e Terraform", main, "main",
                     ["--misconfig-scanners", CONFIG_SCANNERS]))
    if found.get("compose"):
        runs.append(("Compose (políticas do kit)", found["compose"], "compose",
                     ["--misconfig-scanners", "yaml", "--config-check", str(checks_dir()),
                      "--check-namespaces", "user"]))
    code, chunks = 0, []
    for title, files, folder, extra in runs:
        target = _copy_tree(files, work / folder)
        result, stdout, stderr = run([*base, *extra, str(target)], offline=True, cwd=target, split=True)
        try:
            lines = findings(json.loads(stdout))
        except ValueError:
            lines = None
        if result not in (0, FOUND) or lines is None:
            chunks.append(f"== {title}: Trivy saiu com {result}\n{(stdout + stderr).strip()[-2000:]}")
            code = result or 1
            continue
        chunks.append(f"== {title}: {len(files)} arquivo(s), {len(lines)} achado(s) HIGH ou CRITICAL")
        chunks += lines
        if result and code == 0:
            code = 1
    if code == 1:
        chunks.append("Corrija a configuração. Para dispensar um falso positivo: .trivyignore.yaml com id, paths e "
                      "statement, ou .trivyignore com motivo e prazo (procedures/LOCAL_GATE.md#falsos-positivos).")
    return code, "\n".join(chunks)


# ------------------------------------------------------------------ release: verify.py image
# Bases do Trivy (dado, não ferramenta): pasta no cache, arquivo, opção de download e nome nas mensagens.
DATABASES = {
    "db": ("trivy.db", "--download-db-only", "base de vulnerabilidades do Trivy"),
    "java-db": ("trivy-java.db", "--download-java-db-only", "base Java do Trivy (índice de JARs)"),
}
JAVA_DB_MISSING = re.compile(r"cannot skip downloading Java DB|'--skip-java-db-update' cannot be specified", re.I)


def db_age_hours(cache: Path, kind="db"):
    folder = cache / kind
    try:
        data = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        downloaded = datetime.fromisoformat(re.sub(r"\.\d+", "", data["DownloadedAt"]).replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (folder / DATABASES[kind][0]).is_file():
        return None
    return max((datetime.now(timezone.utc) - downloaded).total_seconds() / 3600, 0.0)


def ensure_db(log=print, kind="db"):
    """Baixa a base quando falta ou tem mais de 24 h; sem rede usa o cache e avisa; sem rede e sem cache, falha.
    Devolve (ok, aviso ou erro)."""
    cache = cache_dir()
    _, option, title = DATABASES[kind]
    age = db_age_hours(cache, kind)
    if age is not None and age <= DB_MAX_AGE_HOURS:
        return True, ""
    log(f"Atualizando a {title} (dado, não ferramenta)…")
    code, output = run([tools.path("trivy"), "image", option, "--cache-dir", str(cache), "--disable-telemetry",
                        "--skip-version-check", "--quiet"])
    fresh = db_age_hours(cache, kind)
    if code == 0 and fresh is not None and fresh <= DB_MAX_AGE_HOURS:
        return True, ""
    detail = (output.strip().splitlines() or ["sem detalhe"])[-1][-200:]
    if age is None:
        return False, (f"{title[0].upper() + title[1:]} indisponível: sem rede e sem cache em {cache / kind}. "
                       f"Conecte a máquina e rode de novo ({detail})")
    return True, f"Aviso: {title} não atualizada (sem rede?); usando cache de {int(age)} h em {cache / kind}."


def _container_cli():
    for name in ("docker", "podman"):
        found = shutil.which(name)
        if found:
            return name, found
    return None, None


def _safe_extract(archive: Path, target: Path):
    with tarfile.open(archive) as stream:
        if hasattr(tarfile, "data_filter"):
            stream.extractall(target, filter="data")
            return
        root = str(target.resolve()) + os.sep
        for member in stream.getmembers():
            if not str((target / member.name).resolve()).startswith(root) or member.issym() or member.islnk() \
                    or member.isdev():
                raise tools.ToolError(f"caminho inseguro no arquivo da imagem: {member.name}")
        stream.extractall(target)  # noqa: S202 — membros conferidos acima (Python sem tarfile.data_filter)


def resolve_input(target, work: Path, log=print):
    """Caminho que o Trivy lê com --input: tarball do `docker save` ou pasta OCI. Um tarball OCI sem
    manifest.json é extraído; um nome de imagem é exportado pelo Docker ou pelo Podman locais."""
    path = Path(target)
    if path.is_dir():
        if not (path / "index.json").is_file():
            raise tools.ToolError(f"{target}: pasta sem index.json (esperado layout OCI)")
        return path
    if path.is_file():
        try:
            with tarfile.open(path) as stream:
                names = set(stream.getnames())
        except (tarfile.TarError, OSError) as error:
            raise tools.ToolError(f"{target}: não é um tarball de imagem ({error})") from error
        if "manifest.json" in names:
            return path
        if "index.json" in names:
            folder = work / "oci"
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            _safe_extract(path, folder)
            return folder
        raise tools.ToolError(f"{target}: tarball sem manifest.json (docker save) nem index.json (OCI)")
    name, cli = _container_cli()
    if not cli:
        raise tools.ToolError(f"{target} não é arquivo nem pasta, e não há docker nem podman no PATH. Exporte a "
                              "imagem (`docker save -o imagem.tar <imagem>`) e passe o arquivo")
    archive = work / "imagem.tar"
    archive.unlink(missing_ok=True)
    argv = [cli, "image", "save", "-o", str(archive), target] if name == "docker" else \
        [cli, "save", "--format", "docker-archive", "-o", str(archive), target]
    log(f"Exportando {target} com {name} (só imagens locais; nada é baixado do registro)")
    try:
        result = subprocess.run(argv, capture_output=True, text=True, env=gitenv.clean())
    except OSError as error:
        raise tools.ToolError(f"{name} não executou: {error.strerror or error}") from error
    if result.returncode or not archive.is_file():
        raise tools.ToolError(f"{name} não exportou {target}: " + (result.stderr.strip() or result.stdout.strip())[-400:])
    return resolve_input(str(archive), work, log)


def default_sbom(target):
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(target).name.split(".")[0] if Path(target).exists() else target).strip("-.")
    return Path.cwd() / f"sbom-{slug or 'imagem'}.cdx.json"


def scan_image(target, sbom=None, platform=None, log=print, out=print):
    """`verify.py image`: 0 sem achados HIGH/CRITICAL, 1 com achados, 2 quando não conseguiu escanear."""
    problems = tools.ensure(["trivy"], log)
    if problems:
        out("Pendência: " + "; ".join(problems))
        return 2
    work = Path(tempfile.mkdtemp(prefix="image-", dir=str(cache_dir())))
    try:
        ignore, bad = ignorefile(work)
        if bad:
            out("Dispensa inválida (procedures/LOCAL_GATE.md#falsos-positivos):\n" + "\n".join(bad))
            return 2
        ok, message = ensure_db(log)
        if not ok:
            out(message)
            return 2
        warnings = [message]
        # Base Java: só depois que uma imagem com JAR a pede (1,6 GB); a partir daí segue a mesma regra de 24 h.
        if db_age_hours(cache_dir(), "java-db") is not None:
            ok, message = ensure_db(log, kind="java-db")
            warnings.append(message)
        try:
            source = resolve_input(target, work, log)
        except tools.ToolError as error:
            out(f"Imagem: {error}")
            return 2
        base = [tools.path("trivy"), "image", "--input", str(source), "--cache-dir", str(cache_dir()),
                "--skip-db-update", "--skip-java-db-update", *COMMON, *(["--platform", platform] if platform else [])]
        scan = [*base, "--scanners", "vuln,secret", "--image-config-scanners", "misconfig,secret", "--severity",
                SEVERITY, "--exit-code", str(FOUND), "--ignorefile", str(ignore), "--format", "table"]
        code, output = run(scan, offline=True)
        if code not in (0, FOUND) and JAVA_DB_MISSING.search(output):
            ok, message = ensure_db(log, kind="java-db")
            if not ok:
                out(message)
                return 2
            warnings.append(message)
            code, output = run(scan, offline=True)
        out(output.rstrip())
        for warning in filter(None, warnings):
            out(warning)
        if code not in (0, FOUND):
            out(f"Trivy saiu com {code}: imagem não escaneada")
            return 2
        code = int(code == FOUND)
        sbom = Path(sbom) if sbom else default_sbom(target)
        sbom.parent.mkdir(parents=True, exist_ok=True)
        made, detail = run([*base, "--format", "cyclonedx", "--output", str(sbom)], offline=True)
        if made or not sbom.is_file():
            out(f"SBOM não gerado: {detail.strip()[-400:]}")
            return 2
        try:
            components = len(json.loads(sbom.read_text(encoding="utf-8")).get("components") or [])
        except (OSError, ValueError) as error:
            out(f"SBOM ilegível em {sbom}: {error}")
            return 2
        out(f"SBOM CycloneDX: {sbom} ({components} componente(s))")
        out(f"Imagem {'REPROVADA: achados HIGH ou CRITICAL' if code else 'APROVADA'} · {target}")
        return code
    finally:
        shutil.rmtree(work, ignore_errors=True)
