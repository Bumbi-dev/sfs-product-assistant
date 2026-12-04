import hashlib
import os
import time
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from tqdm import tqdm

from ..codes import build_lexicon, find_keys, normalise, squash
from ..config import settings
from ..embed import make_embedder
from ..lang import detect_page
from ..store import write_index
from .chunking import dominant_heading, split_text
from .loaders import LOADERS
from .meta import build_label, doc_meta

SKIP_NAMES = {"disclaimer_read_first.txt"}
ALLOWED_MULTI = {"en", "de", "fr", "it"}


def discover(docs_dir):
    docs_dir = Path(docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)

    def scan():
        found, skipped = [], Counter()
        for path in sorted(docs_dir.rglob("*")):
            if not path.is_file() or path.name.startswith(("~$", ".")):
                continue
            if path.name.lower() in SKIP_NAMES:
                continue
            if path.suffix.lower() in LOADERS:
                found.append(path)
            else:
                skipped[path.suffix.lower() or "none"] += 1
        return found, skipped

    files, skipped = scan()
    if not files:
        for archive in sorted(docs_dir.parent.glob("*.zip")):
            print(f"Extracting {archive.name} ...")
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(docs_dir)
        files, skipped = scan()
    return files, skipped


def parse_file(path_str):
    path = Path(path_str)
    try:
        return path_str, LOADERS[path.suffix.lower()](path), None
    except Exception as exc:
        return path_str, [], f"{type(exc).__name__}: {exc}"


def parse_all(files, workers):
    results = []
    if workers <= 1:
        for path in tqdm(files, desc="Parsing", unit="file"):
            results.append(parse_file(str(path)))
        return results
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for item in tqdm(pool.map(parse_file, [str(p) for p in files], chunksize=2), total=len(files), desc="Parsing", unit="file"):
            results.append(item)
    return results


def file_digest(path):
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def assemble(parsed, docs_dir, lexicon):
    docs, chunks = [], []
    seen_files = {}
    stats = Counter()
    for path_str, blocks, error in parsed:
        path = Path(path_str)
        rel = path.relative_to(docs_dir).as_posix()
        if error:
            print(f"  skipped {rel}: {error}")
            stats["failed"] += 1
            continue
        digest = file_digest(path)
        if digest in seen_files:
            stats["duplicate_files"] += 1
            continue
        seen_files[digest] = rel
        for block in blocks:
            if block.lang == "xx":
                block.lang = detect_page(block.text)
        counts = Counter(b.lang for b in blocks if b.lang != "xx")
        multilang = len(counts) >= 4
        if multilang:
            blocks = [b for b in blocks if b.lang in ALLOWED_MULTI]
        if not blocks:
            stats["empty"] += 1
            continue
        doc = doc_meta(rel, lexicon)
        doc["id"] = len(docs)
        doc["multilang"] = multilang
        doc["pages"] = len({b.page for b in blocks})
        if not doc["lang"] and counts:
            doc["lang"] = counts.most_common(1)[0][0].upper() if not multilang else ""
        docs.append(doc)
        seen_text = set()
        for block in blocks:
            pieces = [block.text.strip()] if block.atomic else split_text(block.text)
            current = block.section
            for piece in pieces:
                digest = squash(piece)[:4000]
                if digest in seen_text or len(piece) < 30:
                    stats["duplicate_chunks"] += 1
                    continue
                seen_text.add(digest)
                heading = dominant_heading(piece)
                if heading:
                    current = heading
                found, articles = find_keys(piece, lexicon)
                label = build_label(doc, block.loc, current)
                chunks.append(
                    {
                        "id": len(chunks),
                        "doc_id": doc["id"],
                        "loc": block.loc,
                        "page": block.page,
                        "section": current,
                        "lang": block.lang,
                        "label": label,
                        "hash": hashlib.sha1(digest.encode()).hexdigest(),
                        "keys": found,
                        "text": piece,
                        "body": normalise(piece),
                        "codes": " ".join(dict.fromkeys(list(doc["keys"]) + found + articles)),
                        "embed": f"{label}\n{piece}"[:2200],
                    }
                )
    return docs, chunks, stats


def load_cache(path):
    if path.exists():
        with np.load(path, allow_pickle=False) as data:
            return dict(zip(data["keys"].tolist(), data["vecs"]))
    return {}


def save_cache(path, cache):
    keys = np.array(list(cache.keys()))
    vecs = np.stack(list(cache.values())).astype(np.float16)
    np.savez(path, keys=keys, vecs=vecs)


def embed_all(chunks, embedder, cache_path):
    hashes = [hashlib.sha1(c["embed"].encode()).hexdigest() for c in chunks]
    cache = load_cache(cache_path)
    todo = [i for i, h in enumerate(hashes) if h not in cache]
    print(f"Embedding {len(todo)} new chunks ({len(chunks) - len(todo)} cached)")
    step = 256
    with tqdm(total=len(todo), desc="Embedding", unit="chunk") as bar:
        for begin in range(0, len(todo), step):
            batch = todo[begin : begin + step]
            vectors = embedder.encode([chunks[i]["embed"] for i in batch])
            for i, vector in zip(batch, vectors):
                cache[hashes[i]] = vector.astype(np.float16)
            bar.update(len(batch))
            if (begin // step) % 8 == 7:
                save_cache(cache_path, cache)
    if todo:
        save_cache(cache_path, cache)
    return np.stack([cache[h] for h in hashes]).astype(np.float32)


def run(workers=0):
    started = time.time()
    files, skipped = discover(settings.docs_dir)
    if not files:
        raise SystemExit(
            f"No documents found in {settings.docs_dir}. Place the SFS zip or the extracted folders in {settings.docs_dir.parent}."
        )
    print(f"Found {len(files)} supported files; unsupported: {dict(skipped) or 'none'}")
    rels = [p.relative_to(settings.docs_dir).as_posix() for p in files]
    lexicon = build_lexicon(rels)
    workers = workers or min(8, os.cpu_count() or 1)
    parsed = parse_all(files, workers)
    docs, chunks, stats = assemble(parsed, settings.docs_dir, lexicon)
    if not chunks:
        raise SystemExit("No text could be extracted from the documents.")
    print(f"{len(docs)} documents, {len(chunks)} chunks, {dict(stats)}")
    embedder = make_embedder()
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    cache_path = settings.index_dir / f"emb_cache_{settings.embed_backend}.npz"
    vectors = embed_all(chunks, embedder, cache_path)
    meta = {
        "embed_backend": settings.embed_backend,
        "embed_model": settings.embed_model,
        "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        "documents": str(len(docs)),
        "chunks": str(len(chunks)),
    }
    write_index(settings.index_dir, docs, chunks, vectors, lexicon, meta)
    print(f"Index written to {settings.index_dir} in {time.time() - started:.0f}s")
