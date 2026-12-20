"""Índice derivado em SQLite: FTS5 (BM25) + vetores (sqlite-vec ou numpy) + fusão RRF.

O índice é reconstruível a qualquer momento (`index --rebuild`). A atualização é
incremental: compara tamanho e mtime, confirma por sha256 e só reprocessa o que
mudou. Cada busca chama `refresh()` antes, então a primeira chamada constrói o
índice sozinha.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from . import chunking, embed
from .paths import ROOT, config, data_dir, git, is_git, walk_files

SCHEMA = 3
RRF_K = 60  # Cormack, Clarke e Büttcher (2009): k = 60
STOPWORDS = set("""
a o os as um uma uns umas de do da dos das em no na nos nas por para com sem sobre entre e ou que se
ao aos à às é ser foi são está estão como mais menos muito pouco qual quais quando onde porque isso
este esta esse essa aquele aquela isto aquilo eu tu ele ela nós vós eles elas me te lhe nos vos seu sua
meu minha já não sim também só mas então depois antes pelo pela pelos pelas há ter tem têm
the a an of to in on for with without by from at is are was were be been it its this that these those
and or but not as how what which when where why who do does did can could should would will
""".split())
WORD = re.compile(r"[\w][\w\-\.]*[\w]|\w", re.UNICODE)


def keywords(text: str):
    words = []
    for token in WORD.findall(text.lower()):
        token = token.strip(".-")
        if len(token) < 2 or token in STOPWORDS:
            continue
        if token not in words:
            words.append(token)
    return words[:24]


def fts_query(text: str) -> str:
    parts = []
    for word in keywords(text):
        # Partes de identificadores (a.b-c) também entram, para casar com o tokenizador.
        for piece in re.split(r"[\-\.]", word):
            piece = piece.replace('"', "")
            if len(piece) < 2 or piece in STOPWORDS:
                continue
            parts.append(f'"{piece}"')
            if len(piece) >= 6 and piece.isalpha():
                # Radical aproximado: aprovar/aprovada, roteiro/roteiros, sem stemmer externo.
                parts.append(f'"{piece[:max(5, len(piece) - 3)]}"*')
    return " OR ".join(dict.fromkeys(parts))


CODE_QUERY = re.compile(r"[A-Za-z]+_[A-Za-z_]+|\w+\(|\.(py|js|ts|go|rs|sh)\b|[a-z]+[A-Z]\w+|::|->")
PER_FILE = 2
# Pergunta em linguagem natural: decisões e glossário à frente; código, catálogo e dados atrás.
NL_PRIOR = {"code": 0.75, "catalog": 0.6, "decision": 1.15, "glossary": 1.15}
DATA_EXT = {".json", ".yaml", ".yml", ".toml"}
DATA_PRIOR = 0.8
# Claims do hub fora de vigor (aposentados ou substituídos), quando pedidos: abaixo dos vigentes.
RETIRED_PRIOR = 0.25


class Index:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "index.sqlite"
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=30000")
        self.cfg = config()
        self.vec_ext = False
        self._ensure_schema()

    # ---------------------------------------------------------------- esquema
    def _ensure_schema(self):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA:
            for table in ("meta", "files", "chunks", "chunks_fts", "vectors", "vec_chunks"):
                # Nome de tabela vem da tupla literal acima, nunca de entrada externa.
                self.db.execute(f"DROP TABLE IF EXISTS {table}")  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
            self.db.executescript(f"""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE files(path TEXT PRIMARY KEY, source TEXT, mtime_ns INTEGER, size INTEGER,
                                   sha TEXT, layer TEXT, kind TEXT);
                CREATE TABLE chunks(id INTEGER PRIMARY KEY, path TEXT, source TEXT, start_line INTEGER,
                                    end_line INTEGER, heading TEXT, layer TEXT, kind TEXT, text TEXT,
                                    ref TEXT);
                CREATE INDEX chunks_path ON chunks(path);
                CREATE VIRTUAL TABLE chunks_fts USING fts5(body, heading, path,
                                    tokenize='unicode61 remove_diacritics 2');
                CREATE TABLE vectors(chunk_id INTEGER PRIMARY KEY, vec BLOB);
                PRAGMA user_version={SCHEMA};
            """)
            self.db.commit()

    def _load_vec(self):
        if self.vec_ext:
            return True
        try:
            import sqlite_vec
            self.db.enable_load_extension(True)
            sqlite_vec.load(self.db)
            self.db.enable_load_extension(False)
            self.vec_ext = True
        except (ImportError, AttributeError, sqlite3.OperationalError):
            self.vec_ext = False
        return self.vec_ext

    # ------------------------------------------------------------ fontes
    def project_files(self):
        """Arquivos versionados e não ignorados do projeto, filtrados pela configuração."""
        if is_git():
            listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
            names = [n for n in listed.split("\0") if n]
        else:
            names = list(walk_files())
        extensions = set(self.cfg["include_ext"])
        excludes = self.cfg["exclude_globs"]
        out = []
        for name in names:
            suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name.rsplit("/", 1)[-1] else ""
            if suffix not in extensions:
                continue
            if any(fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch("/" + name, pattern) for pattern in excludes):
                continue
            path = ROOT / name
            if path.is_symlink() or not path.is_file():
                continue
            out.append(name)
        return out

    def local_sources(self):
        """Memória episódica local (notas e checkpoints automáticos), fora do Git."""
        base = data_dir()
        sources = {}
        notes = base / "memory/notes.jsonl"
        if notes.is_file():
            sources["local:memory/notes.jsonl"] = notes
        for item in sorted((base / "checkpoints").glob("*.md"))[-40:]:
            sources[f"local:checkpoints/{item.name}"] = item
        return sources

    # ------------------------------------------------------------ atualização
    def refresh(self, include_hub=True, progress=None, embed_vectors=True):
        started = time.time()
        stats = {"added": 0, "updated": 0, "removed": 0, "chunks": 0}
        known = {row[0]: row[1:] for row in self.db.execute(
            "SELECT path, mtime_ns, size, sha FROM files WHERE source IN ('project', 'local')")}
        current = {name: ("project", ROOT / name) for name in self.project_files()}
        for name, path in self.local_sources().items():
            current[name] = ("local", path)
        limit = int(self.cfg["max_file_bytes"])
        for name, (source, path) in current.items():
            try:
                info = path.stat()
            except OSError:
                continue
            if info.st_size > limit and source == "project":
                continue
            previous = known.get(name)
            if previous and previous[0] == info.st_mtime_ns and previous[1] == info.st_size:
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if previous and previous[2] == digest:
                self.db.execute("UPDATE files SET mtime_ns=?, size=? WHERE path=?",
                                (info.st_mtime_ns, info.st_size, name))
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if source == "local" and name.endswith(".jsonl"):
                text = _notes_text(text)
            self._replace(name, source, text, info, digest)
            stats["updated" if previous else "added"] += 1
        for name in set(known) - set(current):
            self._delete(name)
            stats["removed"] += 1
        if include_hub and self.cfg.get("hub", True):
            from . import hub
            stats["hub"] = hub.refresh(self)
        self.db.commit()
        if embed_vectors:
            stats["vectors"] = self.embed_missing(progress)
        stats["chunks"] = self.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        stats["seconds"] = round(time.time() - started, 2)
        self.set_meta("refreshed_at", str(time.time()))
        return stats

    def _delete(self, name):
        ids = [r[0] for r in self.db.execute("SELECT id FROM chunks WHERE path=?", (name,))]
        if ids:
            # Só placeholders "?" entram no texto; os valores vão como parâmetros.
            marks = ",".join("?" * len(ids))
            self.db.execute(f"DELETE FROM chunks_fts WHERE rowid IN ({marks})", ids)  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
            self.db.execute(f"DELETE FROM vectors WHERE chunk_id IN ({marks})", ids)  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
            if self._vec_table_exists():
                self.db.execute(f"DELETE FROM vec_chunks WHERE chunk_id IN ({marks})", ids)  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
            self.db.execute("DELETE FROM chunks WHERE path=?", (name,))
        self.db.execute("DELETE FROM files WHERE path=?", (name,))

    def _replace(self, name, source, text, info, digest, chunks=None):
        self._delete(name)
        layer, kind = chunking.classify(name)
        chunks = chunks if chunks is not None else chunking.split(name, text, int(self.cfg["chunk_chars"]))
        for chunk in chunks:
            ref = getattr(chunk, "ref", None) or f"{name}:{chunk.start}-{chunk.end}"
            cursor = self.db.execute(
                "INSERT INTO chunks(path, source, start_line, end_line, heading, layer, kind, text, ref)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (name, source, chunk.start, chunk.end, chunk.heading, layer, kind, chunk.text, ref))
            self.db.execute("INSERT INTO chunks_fts(rowid, body, heading, path) VALUES (?,?,?,?)",
                            (cursor.lastrowid, chunk.text, chunk.heading, name))
        self.db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?)",
                        (name, source, getattr(info, "st_mtime_ns", 0), getattr(info, "st_size", 0),
                         digest, layer, kind))

    def replace_virtual(self, name, source, chunks, digest):
        """Fonte sem arquivo local (perfil do hub): trechos montados pelo chamador."""
        self._replace(name, source, "", None, digest, chunks)

    def embed_missing(self, progress=None):
        state = embed.status()
        if not state["available"]:
            return {"available": False, "reason": state["reason"]}
        rows = self.db.execute(
            "SELECT c.id, c.heading, c.text FROM chunks c LEFT JOIN vectors v ON v.chunk_id = c.id"
            " WHERE v.chunk_id IS NULL").fetchall()
        if rows:
            cache = embed.VectorCache()
            for start in range(0, len(rows), 256):
                part = rows[start:start + 256]
                vectors = cache.vectors([f"{heading}\n{text}" for _, heading, text in part])
                self.db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)",
                                    [(row[0], vec.tobytes()) for row, vec in zip(part, vectors, strict=True)])
                if progress:
                    progress(start + len(part), len(rows))
            self.db.commit()
        self._sync_vec_table()
        return {"available": True, "embedded": len(rows)}

    def _vec_table_exists(self):
        return bool(self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='vec_chunks'").fetchone()) and self._load_vec()

    def _sync_vec_table(self):
        if not self._load_vec():
            return
        dim = self.db.execute("SELECT length(vec)/4 FROM vectors LIMIT 1").fetchone()
        if not dim:
            return
        self.db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0("
                        f"chunk_id INTEGER PRIMARY KEY, embedding float[{dim[0]}] distance_metric=cosine)")
        self.db.execute("INSERT INTO vec_chunks(chunk_id, embedding) SELECT v.chunk_id, v.vec FROM vectors v"
                        " WHERE v.chunk_id NOT IN (SELECT chunk_id FROM vec_chunks)")
        self.db.commit()

    # ------------------------------------------------------------ busca
    def bm25(self, query, limit=80):
        expression = fts_query(query)
        if not expression:
            return []
        try:
            rows = self.db.execute(
                "SELECT rowid, bm25(chunks_fts, 1.0, 2.0, 1.5) FROM chunks_fts WHERE chunks_fts MATCH ?"
                " ORDER BY bm25(chunks_fts, 1.0, 2.0, 1.5) LIMIT ?", (expression, limit)).fetchall()
        except sqlite3.OperationalError:
            return []
        return [row[0] for row in rows]

    def vector(self, query, limit=80):
        state = embed.status()
        if not state["available"]:
            return None
        query_vec = embed.Encoder.get().encode([query])[0]
        if not query_vec.any():
            return []
        if self._vec_table_exists():
            rows = self.db.execute(
                "SELECT chunk_id FROM vec_chunks WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (query_vec.tobytes(), limit)).fetchall()
            return [row[0] for row in rows]
        import numpy as np
        rows = self.db.execute("SELECT chunk_id, vec FROM vectors").fetchall()
        if not rows:
            return []
        matrix = np.vstack([np.frombuffer(vec, dtype=np.float32) for _, vec in rows])
        scores = matrix @ query_vec
        order = np.argsort(-scores)[:limit]
        return [rows[i][0] for i in order]

    def search(self, query, k=8, layers=None, sources=None, kinds=None, mode="hybrid", refresh=True,
               include_retired=False):
        if refresh:
            self.refresh(embed_vectors=mode != "bm25")
        lists, warnings = [], []
        if mode in ("hybrid", "bm25"):
            lists.append(self.bm25(query))
        if mode in ("hybrid", "vector"):
            vector = self.vector(query)
            if vector is None:
                warnings.append("Busca semântica indisponível: " + embed.status()["reason"] + ". Resultado só por BM25.")
            else:
                lists.append(vector)
        scores = {}
        for ranking in lists:
            for rank, chunk_id in enumerate(ranking, start=1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
        if scores and not CODE_QUERY.search(query):
            # Pergunta em linguagem natural: documentação antes de código e dados.
            marks = ",".join("?" * len(scores))  # só placeholders; os IDs vão como parâmetros
            for chunk_id, layer, kind, path in self.db.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    f"SELECT id, layer, kind, path FROM chunks WHERE id IN ({marks})", list(scores)):
                scores[chunk_id] *= NL_PRIOR.get(kind, NL_PRIOR.get(layer, 1.0)) * (
                    DATA_PRIOR if kind != "hub" and Path(path).suffix in DATA_EXT else 1.0)
        if scores:
            marks = ",".join("?" * len(scores))  # só placeholders; os IDs vão como parâmetros
            for (chunk_id,) in self.db.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    f"SELECT id FROM chunks WHERE kind='hub-retired' AND id IN ({marks})", list(scores)):
                if include_retired:
                    scores[chunk_id] *= RETIRED_PRIOR
                else:
                    del scores[chunk_id]
        ordered = sorted(scores, key=scores.get, reverse=True)
        per_file = {}
        words = keywords(query)
        results, seen = [], set()
        for chunk_id in ordered:
            row = self.db.execute(
                "SELECT path, source, start_line, end_line, heading, layer, kind, text, ref FROM chunks WHERE id=?",
                (chunk_id,)).fetchone()
            if not row:
                continue
            path, source, start, end, heading, layer, kind, text, ref = row
            if layers and layer not in layers or sources and source not in sources or kinds and kind not in kinds:
                continue
            key = (path, start)
            if key in seen or per_file.get(path, 0) >= PER_FILE:
                continue
            seen.add(key)
            per_file[path] = per_file.get(path, 0) + 1
            lowered = text.lower() + " " + heading.lower()
            coverage = sum(1 for w in words if w in lowered) / len(words) if words else 0.0
            results.append({
                "ref": ref, "path": path, "source": source, "lines": [start, end], "heading": heading,
                "layer": layer, "kind": kind, "score": round(scores[chunk_id], 5),
                "coverage": round(coverage, 2), "in_lists": sum(chunk_id in r for r in lists),
                "text": text,
            })
            if len(results) >= k:
                break
        return {"query": query, "mode": "hybrid" if len(lists) > 1 else "bm25" if mode != "vector" else mode,
                "results": results, "warnings": warnings}

    def stats(self):
        counts = dict(self.db.execute("SELECT layer, count(*) FROM chunks GROUP BY layer").fetchall())
        return {
            "path": str(self.path),
            "files": self.db.execute("SELECT count(*) FROM files").fetchone()[0],
            "chunks": sum(counts.values()), "layers": counts,
            "vectors": self.db.execute("SELECT count(*) FROM vectors").fetchone()[0],
            "sqlite_vec": self._load_vec(), "embeddings": embed.status(),
            "refreshed_at": self.get_meta("refreshed_at"),
        }

    def get_meta(self, key):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))
        self.db.commit()


def _notes_text(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        try:
            note = json.loads(line)
        except json.JSONDecodeError:
            continue
        lines.append(f"## {note.get('kind', 'nota')} · {note.get('ts', '')}\n{note.get('text', '')}\n")
    return "\n".join(lines)


def rebuild():
    path = data_dir() / "index.sqlite"
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    return Index().refresh()


def format_results(found, with_text=True, max_chars=600):
    out = []
    for n, item in enumerate(found["results"], 1):
        out.append(f"{n}. {item['ref']} · {item['heading']} [{item['layer']}/{item['kind']}]")
        if with_text:
            snippet = item["text"].strip()
            if len(snippet) > max_chars:
                snippet = snippet[:max_chars].rsplit(" ", 1)[0] + " …"
            out.append("   " + snippet.replace("\n", "\n   "))
    for warning in found.get("warnings", []):
        out.append("Aviso: " + warning)
    return "\n".join(out) if out else "Nenhum resultado."


os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
