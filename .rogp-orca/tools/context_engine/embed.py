"""Embeddings locais, sem chave nem serviço: modelo estático (model2vec) multilíngue.

O ambiente fica em `~/.cache/rogp-context` (por máquina, compartilhado entre
projetos e worktrees). O motor lê os pesos diretamente do arquivo safetensors
por mmap e tokeniza com a biblioteca `tokenizers`, o mesmo cálculo do
`StaticModel.encode` do model2vec: média dos vetores dos tokens, normalizada.
Sem esse ambiente a busca segue em BM25 e avisa o motivo.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import urllib.request

from .paths import cache_home

MODEL = "minishlab/potion-multilingual-128M"
REVISION = "73908c3438cf03b6a01bcb9611d62b23d0726f08"
FILES = {
    "config.json": ("595e4cab2093732efd5dbe084fd5c1826b5eea693b73b4c1fd971672867d2e54", 271),
    "tokenizer.json": ("19f1909063da3cfe3bd83a782381f040dccea475f4816de11116444a73e1b6a1", 18616131),
    "model.safetensors": ("14b5eb39cb4ce5666da8ad1f3dc6be4346e9b2d601c073302fa0a31bf7943397", 512361560),
}
LOCK = json.loads(Path(__file__).with_name("runtime-lock.json").read_text(encoding="utf-8"))
LOCK_DIGEST = hashlib.sha256(json.dumps(LOCK["packages"], sort_keys=True).encode()).hexdigest()[:16]
PYTHON_MIN = tuple(int(x) for x in LOCK["python_min"].split("."))
MAX_TOKENS = 512


def model_dir() -> Path:
    return cache_home() / "models" / MODEL.replace("/", "--") / REVISION


def venv_python() -> Path:
    home = cache_home() / "venv"
    return home / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def runtime_file() -> Path:
    return cache_home() / "runtime.json"


def status() -> dict:
    """Diz se a busca semântica está disponível neste processo e por quê."""
    if os.environ.get("ROGP_CONTEXT_EMBEDDINGS", "").lower() in ("off", "0", "false"):
        return {"available": False, "reason": "desligado por ROGP_CONTEXT_EMBEDDINGS=off"}
    if not runtime_file().is_file():
        return {"available": False, "reason": "ambiente de embeddings não instalado; rode `rogp_context.py setup --embeddings on`"}
    try:
        runtime = json.loads(runtime_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        runtime = {}
    if runtime.get("lock") != LOCK_DIGEST:
        return {"available": False, "outdated": True,
                "reason": "ambiente de embeddings criado com outras versões; rode `rogp_context.py setup` para reinstalar as fixadas"}
    folder = model_dir()
    for name, (_, size) in FILES.items():
        path = folder / name
        if not path.is_file() or path.stat().st_size != size:
            return {"available": False, "reason": f"modelo incompleto em {folder}"}
    try:
        import numpy  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        return {"available": False, "reason": f"numpy/tokenizers ausentes em {sys.executable}; use o Python de {venv_python()}"}
    return {"available": True, "model": MODEL, "revision": REVISION}


class Encoder:
    _instance = None

    def __init__(self):
        import numpy as np
        import tokenizers
        from tokenizers import Tokenizer
        expected = next(p["version"] for p in LOCK["packages"] if p["name"] == "tokenizers")
        if not all(hasattr(Tokenizer, name) for name in ("from_file", "token_to_id", "encode_batch")):
            # A API mudou (ex.: tokenizers 1.0 removeu token_to_id): falha clara em vez de AttributeError no meio do índice.
            raise RuntimeError(f"tokenizers {tokenizers.__version__} incompatível com o codificador (testado: {expected}); "
                               "rode `rogp_context.py setup` para reinstalar as versões fixadas")
        folder = model_dir()
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        config = json.loads((folder / "config.json").read_text())
        self.normalize = bool(config.get("normalize", True))
        path = folder / "model.safetensors"
        with path.open("rb") as stream:
            length = int.from_bytes(stream.read(8), "little")
            header = json.loads(stream.read(length))
        info = header["embeddings"]
        if info["dtype"] != "F32":
            raise ValueError("Formato de pesos não suportado")
        begin, _ = info["data_offsets"]
        self.weights = np.memmap(path, dtype=np.float32, mode="r", offset=8 + length + begin,
                                 shape=tuple(info["shape"]))
        self.dim = self.weights.shape[1]
        unk = config.get("unk_token") or "[UNK]"
        self.unk = self.tokenizer.token_to_id(unk)
        if self.unk is None:
            self.unk = self.tokenizer.token_to_id("<unk>")

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def encode(self, texts):
        np = self.np
        # Limite de caracteres antes da tokenização, como o model2vec, para textos enormes.
        batch = self.tokenizer.encode_batch([t[:MAX_TOKENS * 8] for t in texts], add_special_tokens=False)
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, encoding in enumerate(batch):
            ids = [i for i in encoding.ids[:MAX_TOKENS] if i != self.unk]
            if not ids:
                continue
            vector = np.asarray(self.weights[ids]).mean(axis=0)
            if self.normalize:
                norm = np.linalg.norm(vector)
                if norm:
                    vector = vector / norm
            out[row] = vector
        return out


class VectorCache:
    """Cache por máquina: o mesmo trecho não é recalculado em outra worktree."""

    def __init__(self):
        path = cache_home() / "vectors.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS vectors(key TEXT PRIMARY KEY, vec BLOB)")

    def vectors(self, texts):
        encoder = Encoder.get()
        np = encoder.np
        keys = [hashlib.sha256(f"{MODEL}@{REVISION}\0{t}".encode()).hexdigest() for t in texts]
        found = {}
        for start in range(0, len(keys), 500):
            part = keys[start:start + 500]
            # Só placeholders "?" entram no texto; as chaves vão como parâmetros.
            rows = self.db.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query
                f"SELECT key, vec FROM vectors WHERE key IN ({','.join('?' * len(part))})", part)
            found.update(rows.fetchall())
        missing = [i for i, key in enumerate(keys) if key not in found]
        if missing:
            computed = encoder.encode([texts[i] for i in missing])
            rows = [(keys[i], computed[n].tobytes()) for n, i in enumerate(missing)]
            self.db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", rows)
            self.db.commit()
            found.update(rows)
        return [np.frombuffer(found[key], dtype=np.float32) for key in keys]


def _download(name, digest, size, target: Path):
    url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
    partial = target.with_suffix(target.suffix + ".part")
    hasher = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as out:
        while block := response.read(1 << 20):
            hasher.update(block)
            out.write(block)
    if hasher.hexdigest() != digest or partial.stat().st_size != size:
        partial.unlink(missing_ok=True)
        raise ValueError(f"Hash inesperado em {name}; download descartado")
    partial.replace(target)


def requirements_text() -> str:
    lines = []
    for package in LOCK["packages"]:
        line = f"{package['name']}=={package['version']}" + (f"; {package['marker']}" if package.get("marker") else "")
        lines.append(" \\\n".join([line, *[f"    --hash=sha256:{h}" for h in package["sha256"]]]))
    return "\n".join(lines) + "\n"


def base_python():
    """Python para o venv: o atual se atende ao mínimo da trava; senão o mais novo no PATH."""
    if sys.version_info[:2] >= PYTHON_MIN:
        return sys.executable
    for minor in range(15, PYTHON_MIN[1] - 1, -1):
        found = shutil.which(f"python3.{minor}")
        if found:
            return found
    return None


SMOKE = """
import sys
sys.path.insert(0, sys.argv[1])
from context_engine import embed
vector = embed.Encoder.get().encode(["teste de embeddings do kit"])[0]
assert vector.shape == (256,) and abs(float((vector ** 2).sum()) - 1.0) < 1e-3, vector.shape
"""


def smoke_test(python=None):
    """Codifica um texto com o Python do venv pelo caminho real (tokenizer + pesos)."""
    from .paths import TOOLS
    env = {**os.environ, "ROGP_CONTEXT_NO_VENV": "1"}
    env.pop("ROGP_CONTEXT_EMBEDDINGS", None)
    result = subprocess.run([str(python or venv_python()), "-B", "-c", SMOKE, str(TOOLS)],
                            capture_output=True, text=True, env=env, timeout=300)
    if result.returncode:
        lines = (result.stderr.strip() or result.stdout.strip() or f"saída {result.returncode}").splitlines()
        raise RuntimeError("teste do codificador falhou: " + lines[-1][-400:])


def install(log=print) -> dict:
    """Cria o venv por máquina, instala as versões fixadas com hash, baixa o modelo verificado e testa."""
    home = cache_home()
    home.mkdir(parents=True, exist_ok=True)
    python = venv_python()
    base = base_python()
    if base is None:
        return {"installed": False,
                "reason": f"embeddings pedem Python >= {LOCK['python_min']} (este é {sys.version.split()[0]} e não há python3.1x no PATH)"}
    try:
        runtime_file().unlink(missing_ok=True)
        if python.exists():
            probe = subprocess.run([str(python), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                                   capture_output=True, text=True)
            if probe.returncode or tuple(int(x) for x in probe.stdout.strip().split(".")) < PYTHON_MIN:
                shutil.rmtree(home / "venv")
        if not python.exists():
            log(f"Criando ambiente de embeddings em {home / 'venv'} com {base}")
            subprocess.run([base, "-m", "venv", str(home / "venv")], check=True, capture_output=True, text=True)
        log("Instalando versões fixadas (com hash) de numpy, tokenizers e sqlite-vec")
        requirements = home / "requirements.lock.txt"
        requirements.write_text(requirements_text(), encoding="utf-8")
        subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "--no-deps", "--only-binary=:all:", "--require-hashes", "-r", str(requirements)],
                       check=True, capture_output=True, text=True)
        folder = model_dir()
        folder.mkdir(parents=True, exist_ok=True)
        for name, (digest, size) in FILES.items():
            target = folder / name
            if target.is_file() and target.stat().st_size == size:
                continue
            log(f"Baixando {name} de {MODEL}@{REVISION[:10]} ({size // 1_000_000} MB)")
            _download(name, digest, size, target)
        smoke_test(python)
        names = [p["name"] for p in LOCK["packages"]]
        probe = subprocess.run([str(python), "-c", "import importlib.metadata as m, sys;"
                                "print('\\n'.join(f'{n}=={m.version(n)}' for n in sys.argv[1:]))", *dict.fromkeys(names)],
                               check=True, capture_output=True, text=True)
        installed = probe.stdout.split()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        detail = getattr(error, "stderr", "") or str(error)
        if "ensurepip" in detail or "venv" in detail and "python3-venv" in detail:
            detail += " (instale o pacote python3-venv do sistema)"
        return {"installed": False, "reason": detail.strip()[-500:]}
    runtime = {"model": MODEL, "revision": REVISION, "python": str(python), "lock": LOCK_DIGEST,
               "packages": installed}
    runtime_file().write_text(json.dumps(runtime, indent=2) + "\n")
    return {"installed": True, **runtime}


def remove():
    shutil.rmtree(cache_home(), ignore_errors=True)
