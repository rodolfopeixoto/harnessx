"""Divisão de Markdown, código e dados em trechos citáveis por linha.

Cada trecho guarda o caminho de títulos ("Arquivo › Seção › Subseção"). Esse
prefixo entra no texto indexado: é a versão determinística, sem LLM, do
Contextual Retrieval da Anthropic (o trecho carrega a própria situação no
documento).
"""
from __future__ import annotations

from dataclasses import dataclass
import re

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
CODE_BOUNDARY = {
    ".py": re.compile(r"^(async\s+def|def|class)\s+\w"),
    ".js": re.compile(r"^(export\s+)?(default\s+)?(async\s+)?(function|class)\b|^(export\s+)?const\s+\w+\s*=\s*(async\s*)?\("),
    ".go": re.compile(r"^func\b|^type\s+\w+\s+(struct|interface)"),
    ".rs": re.compile(r"^(pub(\(\w+\))?\s+)?(async\s+)?(fn|struct|enum|impl|trait|mod)\b"),
    ".rb": re.compile(r"^\s{0,2}(def|class|module)\s"),
    ".sh": re.compile(r"^[\w-]+\s*\(\)\s*\{|^function\s+\w+"),
    ".c": re.compile(r"^[A-Za-z_][\w\s\*]*\s+\**\w+\s*\([^;]*$"),
    ".asm": re.compile(r"^[A-Za-z_.][\w.]*:"),
}
for _ext in (".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"):
    CODE_BOUNDARY[_ext] = CODE_BOUNDARY[".js"]
for _ext in (".h", ".cpp", ".hpp", ".java", ".kt", ".swift", ".php"):
    CODE_BOUNDARY[_ext] = CODE_BOUNDARY[".c"]
for _ext in (".s", ".inc"):
    CODE_BOUNDARY[_ext] = CODE_BOUNDARY[".asm"]
CODE_EXT = set(CODE_BOUNDARY) | {".lua", ".sql", ".css", ".scss", ".html"}


@dataclass
class Chunk:
    start: int  # linha inicial, 1-based
    end: int
    heading: str
    text: str


def _windows(lines, start_index, heading, limit, overlap=6):
    """Divide linhas em janelas de até `limit` caracteres com pequena sobreposição."""
    chunks, buffer, size, first = [], [], 0, start_index
    for offset, line in enumerate(lines):
        if buffer and size + len(line) + 1 > limit:
            chunks.append(Chunk(first + 1, first + len(buffer), heading, "\n".join(buffer)))
            keep = buffer[-overlap:] if overlap and len(buffer) > overlap else []
            first = start_index + offset - len(keep)
            buffer, size = list(keep), sum(len(x) + 1 for x in keep)
        buffer.append(line)
        size += len(line) + 1
    if buffer and "".join(buffer).strip():
        chunks.append(Chunk(first + 1, first + len(buffer), heading, "\n".join(buffer)))
    return chunks


def markdown(text: str, title: str, limit: int = 1600):
    lines = text.splitlines()
    stack: list[tuple[int, str]] = []
    sections: list[tuple[int, int, str]] = []  # início, fim exclusivo, cabeçalho
    start, fenced = 0, False
    for index, line in enumerate(lines):
        if FENCE.match(line):
            fenced = not fenced
        match = None if fenced else HEADING.match(line)
        if match:
            if index > start:
                sections.append((start, index, " › ".join([title, *[h for _, h in stack]])))
            level = len(match.group(1))
            stack = [item for item in stack if item[0] < level] + [(level, match.group(2).strip())]
            start = index
    sections.append((start, len(lines), " › ".join([title, *[h for _, h in stack]])))
    chunks = []
    pending = None
    for begin, end, heading in sections:
        body = lines[begin:end]
        if not "".join(body).strip():
            continue
        content = "\n".join(body)
        rows = _table_rows(body, begin, heading)
        # Seções curtas consecutivas viram um trecho, sem perder a primeira linha.
        if not rows and pending and len(pending.text) + len(content) < limit // 2 and pending.end == begin:
            pending = Chunk(pending.start, end, pending.heading, pending.text + "\n" + content)
            continue
        if pending:
            chunks.append(pending)
            pending = None
        if rows:
            chunks.extend(rows)
        elif len(content) <= limit:
            pending = Chunk(begin + 1, end, heading, content)
        else:
            chunks.extend(_paragraph_split(body, begin, heading, limit))
    if pending:
        chunks.append(pending)
    return chunks


TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}")


def _table_rows(lines, begin, heading, minimum=6):
    """Tabela longa (glossário, matriz) vira um trecho por linha, com o cabeçalho da tabela.

    Cada linha leva o texto antes da tabela e o cabeçalho, para continuar
    compreensível isolada. Seções sem tabela longa seguem o fluxo normal.
    """
    rows = [i for i, line in enumerate(lines) if TABLE_ROW.match(line)]
    if len(rows) < minimum + 2:
        return None
    header_index = rows[0]
    if header_index + 1 >= len(lines) or not TABLE_RULE.match(lines[header_index + 1]):
        return None
    header = lines[header_index]
    intro = "\n".join(line for line in lines[:header_index] if line.strip())[:400]
    chunks = []
    if intro.strip():
        chunks.append(Chunk(begin + 1, begin + header_index, heading, intro))
    for i in rows[2:] if rows[1] == header_index + 1 else rows[1:]:
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        name = re.sub(r"[`*]", "", cells[0])[:80] if cells else ""
        chunks.append(Chunk(begin + i + 1, begin + i + 1, f"{heading} › {name}", f"{header}\n{lines[i]}"))
    last = rows[-1]
    tail = lines[last + 1:]
    if "".join(tail).strip():
        chunks.extend(_paragraph_split(tail, begin + last + 1, heading, 1600))
    return chunks


def _paragraph_split(lines, begin, heading, limit):
    chunks, buffer, first, size = [], [], begin, 0
    for offset, line in enumerate(lines):
        boundary = not line.strip()
        if buffer and size + len(line) > limit and (boundary or size > limit * 1.3):
            chunks.append(Chunk(first + 1, first + len(buffer), heading, "\n".join(buffer)))
            buffer, size, first = [], 0, begin + offset
        buffer.append(line)
        size += len(line) + 1
    if buffer and "".join(buffer).strip():
        chunks.append(Chunk(first + 1, first + len(buffer), heading, "\n".join(buffer)))
    # Um parágrafo único gigante ainda precisa caber no limite.
    out = []
    for chunk in chunks:
        if len(chunk.text) > limit * 1.5:
            out.extend(_windows(chunk.text.splitlines(), chunk.start - 1, heading, limit, overlap=0))
        else:
            out.append(chunk)
    return out


def code(text: str, title: str, suffix: str, limit: int = 1600):
    lines = text.splitlines()
    boundary = CODE_BOUNDARY.get(suffix)
    starts = [0]
    if boundary:
        starts += [i for i, line in enumerate(lines) if i and boundary.match(line)]
    starts.append(len(lines))
    chunks = []
    for begin, end in zip(starts, starts[1:], strict=False):
        block = lines[begin:end]
        if not "".join(block).strip():
            continue
        name = block[0].strip()[:80] if boundary and begin else "início"
        heading = f"{title} › {name}"
        if len("\n".join(block)) <= limit:
            chunks.append(Chunk(begin + 1, end, heading, "\n".join(block)))
        else:
            chunks.extend(_windows(block, begin, heading, limit))
    return chunks


def plain(text: str, title: str, limit: int = 1600):
    return _windows(text.splitlines(), 0, title, limit)


def split(path: str, text: str, limit: int = 1600):
    suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    title = path.rsplit("/", 1)[-1]
    if suffix in (".md", ".markdown", ".rst", ".txt"):
        for line in text.splitlines()[:40]:
            match = HEADING.match(line)
            if match and len(match.group(1)) == 1:
                title = f"{path} ({match.group(2).strip()})"
                break
        else:
            title = path
        return markdown(text, title, limit)
    if suffix in CODE_EXT:
        return code(text, path, suffix, limit)
    return plain(text, path, limit)


GLOSSARY = re.compile(r"(gloss[aá]ri|glossary|terms?\b|termos)", re.I)


def classify(path: str):
    """Camada de memória e tipo do documento a partir do caminho."""
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    if p.startswith("hub:"):
        if "/sessions/" in p:
            return "episodic", "hub-session"
        if "/retired/" in p:
            return "semantic", "hub-retired"
        return "semantic", "hub"
    if p.startswith("local:"):
        return "episodic", "note" if "notes" in p else "auto-checkpoint"
    if re.search(r"(^|/)state/(catalog/|contexts)", p):
        return "procedural", "catalog"
    if re.search(r"(^|/)(state|checkpoints?|handoffs?)/", p) or name in ("state.md", "estado.md"):
        return "episodic", "checkpoint"
    if GLOSSARY.search(name):
        return "semantic", "glossary"
    if re.search(r"(^|/)(decisions|adr|adrs|decisoes)/", p) or re.match(r"adr[-_ ]?\d", name):
        return "semantic", "decision"
    if re.search(r"(^|/)knowledge/", p) or "lesson" in name or "licao" in name:
        return "semantic", "knowledge"
    if name == "skill.md" or re.search(r"(^|/)(procedures|skills|runbooks|playbooks)/", p) or re.search(r"(^|/)state/(catalog/|contexts)", p):
        return "procedural", "procedure"
    if re.search(r"(^|/)briefs?/", p):
        return "episodic", "brief"
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if suffix in CODE_EXT:
        return "code", "code"
    if suffix in (".json", ".yaml", ".yml", ".toml"):
        return "code", "config"
    return "semantic", "doc"
