import os
import sqlite3
from collections import defaultdict
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE lexicon(key TEXT PRIMARY KEY, display TEXT);
CREATE TABLE docs(
    id INTEGER PRIMARY KEY, path TEXT, name TEXT, stem TEXT, doc_type TEXT, product TEXT,
    keys TEXT, lang TEXT, version TEXT, year INTEGER, ext TEXT, multilang INTEGER, pages INTEGER
);
CREATE TABLE chunks(
    id INTEGER PRIMARY KEY, doc_id INTEGER, loc TEXT, page INTEGER, section TEXT,
    lang TEXT, label TEXT, hash TEXT, keys TEXT, text TEXT
);
CREATE VIRTUAL TABLE fts USING fts5(body, codes, content='', tokenize='unicode61 remove_diacritics 2');
"""


def write_index(directory, docs, chunks, vectors, lexicon, meta):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "index.sqlite.tmp"
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO meta VALUES (?, ?)", list(meta.items()))
    con.executemany("INSERT INTO lexicon VALUES (?, ?)", list(lexicon.items()))
    con.executemany(
        "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                d["id"], d["path"], d["name"], d["stem"], d["doc_type"], d["product"],
                " ".join(d["keys"]), d["lang"], d["version"], d["year"], d["ext"],
                int(d["multilang"]), d["pages"],
            )
            for d in docs
        ],
    )
    con.executemany(
        "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (
                c["id"], c["doc_id"], c["loc"], c["page"], c["section"], c["lang"],
                c["label"], c["hash"], " ".join(c["keys"]), c["text"],
            )
            for c in chunks
        ],
    )
    con.executemany(
        "INSERT INTO fts(rowid, body, codes) VALUES (?,?,?)",
        [(c["id"], c["body"], c["codes"]) for c in chunks],
    )
    con.commit()
    con.close()
    vec_tmp = directory / "vectors.tmp.npy"
    np.save(vec_tmp, vectors.astype(np.float16))
    os.replace(tmp, directory / "index.sqlite")
    os.replace(vec_tmp, directory / "vectors.npy")


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.db = self.directory / "index.sqlite"
        con = self._connect()
        self.meta = dict(con.execute("SELECT key, value FROM meta"))
        self.lexicon = dict(con.execute("SELECT key, display FROM lexicon"))
        self.docs = {}
        for row in con.execute("SELECT * FROM docs"):
            self.docs[row[0]] = {
                "id": row[0], "path": row[1], "name": row[2], "stem": row[3], "doc_type": row[4],
                "product": row[5], "keys": frozenset(row[6].split()), "lang": row[7],
                "version": row[8], "year": row[9], "ext": row[10], "multilang": bool(row[11]),
                "pages": row[12],
            }
        self.chunks = []
        for row in con.execute("SELECT * FROM chunks ORDER BY id"):
            self.chunks.append(
                {
                    "id": row[0], "doc_id": row[1], "loc": row[2], "page": row[3], "section": row[4],
                    "lang": row[5], "label": row[6], "hash": row[7], "keys": frozenset(row[8].split()),
                    "text": row[9],
                }
            )
        con.close()
        self.vectors = np.load(self.directory / "vectors.npy").astype(np.float32)
        self.by_doc_key = defaultdict(list)
        for chunk in self.chunks:
            for key in self.docs[chunk["doc_id"]]["keys"]:
                self.by_doc_key[key].append(chunk["id"])

    @staticmethod
    def exists(directory):
        directory = Path(directory)
        return (directory / "index.sqlite").exists() and (directory / "vectors.npy").exists()

    def _connect(self):
        con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, check_same_thread=False)
        return con

    def search_fts(self, query, limit, ids=None):
        if not query:
            return {}
        sql = "SELECT rowid, bm25(fts, 1.0, 4.0) AS s FROM fts WHERE fts MATCH ?"
        params = [query]
        if ids is not None:
            if not ids:
                return {}
            sql += f" AND rowid IN ({','.join('?' * len(ids))})"
            params.extend(ids)
        sql += " ORDER BY s LIMIT ?"
        params.append(limit)
        con = self._connect()
        try:
            rows = con.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            rows = []
        finally:
            con.close()
        return {rowid: -score for rowid, score in rows}

    def stats(self):
        types = defaultdict(int)
        for doc in self.docs.values():
            types[doc["doc_type"]] += 1
        return {
            "documents": len(self.docs),
            "chunks": len(self.chunks),
            "products": len(self.lexicon),
            "types": dict(sorted(types.items(), key=lambda kv: -kv[1])),
            "embedder": self.meta.get("embed_backend", ""),
            "built": self.meta.get("built", ""),
        }
