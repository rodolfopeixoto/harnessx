"""Montar contexto de trabalho a partir das referências explícitas do projeto."""
import argparse
import json
import sys
from pathlib import Path

SUPPORT = Path(__file__).resolve().parents[1]
root = SUPPORT.parent if SUPPORT.name == ".rogp-orca" else SUPPORT
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("tarefa", nargs="?")
parser.add_argument("--state", "--estado", dest="estado", help="arquivo de retomada relativo ao projeto")
parser.add_argument("--limit", "--limite", dest="limite", type=int, default=16384, help="bytes UTF-8 do pacote")
parser.add_argument("--style", "--estilo", dest="estilo", help="variante cadastrada para esta tarefa")
args = parser.parse_args()

def local(rel, base=SUPPORT, fallback=None):
    candidate = base / rel
    if fallback is not None and not candidate.exists():
        candidate = fallback / rel
    path = candidate.resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError(f"Referência inválida: {rel}")
    return path

def task_resources(value):
    """Tarefa como lista de recursos ou como objeto {"description", "resources", ...}."""
    if isinstance(value, dict):
        value = value.get("resources", [])
    if not isinstance(value, list):
        raise ValueError("Tarefa com formato inválido no catálogo")
    return value


def merged_catalog():
    """state/contexts.json mais os catálogos por perfil em state/catalog/*.json."""
    base = json.loads(local("state/contexts.json").read_text(encoding="utf-8"))
    catalog = {**base, "resources": dict(base.get("resources", {})),
               "tasks": {key: task_resources(value) for key, value in base.get("tasks", {}).items()}}
    folder = local("state/contexts.json").parent / "catalog"
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        extra = json.loads(path.read_text(encoding="utf-8"))
        for key, value in extra.get("resources", {}).items():
            catalog["resources"].setdefault(key, value)
        for key, value in extra.get("tasks", {}).items():
            catalog["tasks"].setdefault(key, task_resources(value))
    return catalog


def section(text, anchor):
    """Recorta a seção `## anchor` (até o próximo título de mesmo nível ou acima)."""
    lines, start, level = text.splitlines(keepends=True), None, 0
    for index, line in enumerate(lines):
        stripped = line.lstrip("#")
        depth = len(line) - len(stripped)
        if depth and line[depth:depth + 1] == " ":
            if start is None and stripped.strip().lower() == anchor.strip().lower():
                start, level = index, depth
            elif start is not None and depth <= level:
                return "".join(lines[start:index])
    if start is None:
        raise ValueError(f"Seção inexistente: {anchor}")
    return "".join(lines[start:])


try:
    catalog = merged_catalog()
    if not args.tarefa and (args.estilo or args.estado):
        parser.error("Indique a tarefa para selecionar estilo ou estado")
    if not args.tarefa:
        print("\n".join(sorted(catalog["tasks"])))
        sys.exit()
    paths = []
    tools = []
    keys = list(catalog["tasks"][args.tarefa])
    if args.estilo:
        options = catalog.get("estilos_por_tarefa", {}).get(args.tarefa, {})
        variants = options.get("variantes", [])
        if args.estilo not in variants:
            raise ValueError("Estilos disponíveis: " + (", ".join(variants) or "nenhum"))
        keys[keys.index(options["padrao"])] = args.estilo
    for key in keys:
        item = catalog["resources"][key]
        paths.extend(item.get("read", []))
        tools.extend(item.get("tools", []))
    # A migrated project can keep customized source documents at the root.
    # Catalogued tools still come from the scaffold and --state is project-relative.
    references = []
    for entry in dict.fromkeys(paths):
        rel, _, anchor = entry.partition("#")
        references.append((rel, local(rel, root, SUPPORT), anchor))
    if args.estado:
        state = local(args.estado, root)
        if all(path != state for _, path, _ in references):
            references.append((args.estado, state, ""))
    chunks = []
    length = 0
    for rel, path, anchor in references:
        text = path.read_text(encoding="utf-8")
        if anchor:
            text = section(text, anchor)
        if len(text.encode()) > args.limite - length:
            raise ValueError(f"Limite excedido em {rel}. Selecione uma referência menor.")
        if SUPPORT != root:
            rel = path.relative_to(root)
        chunk = f"## {rel}{'#' + anchor if anchor else ''}\n{text}\n"
        length += len(chunk.encode())
        chunks.append(chunk)
    for rel in dict.fromkeys(tools):
        path = local(rel, SUPPORT, root)
        display = path.relative_to(root) if SUPPORT != root else rel
        chunks.append(f"Ferramenta disponível: {display}\n")
    packet = "".join(chunks)
    size = len(packet.encode())
    if size > args.limite:
        raise ValueError("Pacote maior que o limite configurado.")
    if size >= args.limite * 0.8:
        print("Aviso: pacote acima de 80% do limite. Confira o espaço de retomada no cliente.", file=sys.stderr)
    sys.stdout.buffer.write(packet.encode())
    print(f"{size} bytes UTF-8", file=sys.stderr)
except (KeyError, OSError, ValueError) as error:
    parser.exit(1, f"Contexto indisponível: {error}\n")
