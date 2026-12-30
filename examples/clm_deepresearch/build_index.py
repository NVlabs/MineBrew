"""Write the search index of each partition of a dataset: ``bm25/<partition>.db`` for ``<partition>/corpus/*.parquet``.

usage: python examples/clm_deepresearch/build_index.py <dataset folder> [partition ...]

An index is one SQLite file with the documents and a BM25 index of their text (FTS5 with Porter stemming). It needs
no server: ``search`` and ``browse`` read it from inside the sandbox.
"""

import os
import sqlite3
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path
from shutil import copyfile
from urllib.parse import unquote, urlsplit

from pyarrow import parquet

SCHEMA = """
PRAGMA journal_mode = OFF;
PRAGMA synchronous = OFF;
CREATE TABLE docs(id INTEGER PRIMARY KEY, url TEXT, key TEXT, title TEXT, opening TEXT, text TEXT);
CREATE VIRTUAL TABLE bm25 USING fts5(text, content='docs', content_rowid='id', tokenize='porter unicode61');
"""


def documents(folder: Path):
    for part in sorted(folder.glob("*.parquet")):
        for batch in parquet.ParquetFile(part).iter_batches(batch_size=256):
            for row in batch.to_pylist():
                url, text = row["url"], row["contents"]
                host = urlsplit(url).hostname or ""
                if host.endswith(("huggingface.co", "hf.co")):  # as in DR Tulu 2: benchmarks are published there
                    continue
                title = next((line.strip() for line in text.splitlines() if line.strip(" |-*#")), url)
                key = unquote(url).replace(" ", "_").rstrip("/")  # `browse` looks a URL up in this form
                yield row["id"], url, key, title[:160], " ".join(text[:1000].split())[:180], text


def build(folder: Path, index: Path) -> str:
    # Written on the local disk: SQLite's many small writes are slow on a shared filesystem.
    with tempfile.TemporaryDirectory() as scratch:
        database = sqlite3.connect(f"{scratch}/index.db")
        database.executescript(SCHEMA)
        database.executemany("INSERT INTO docs VALUES (?, ?, ?, ?, ?, ?)", documents(folder))
        database.execute("INSERT INTO bm25(bm25) VALUES ('rebuild')")
        database.execute("INSERT INTO bm25(bm25) VALUES ('optimize')")
        database.execute("CREATE INDEX docs_key ON docs(key)")
        database.commit()
        count = database.execute("SELECT count(*) FROM docs").fetchone()[0]
        database.close()
        index.parent.mkdir(exist_ok=True)
        copyfile(f"{scratch}/index.db", f"{index}.partial")
        os.replace(f"{index}.partial", index)
    return f"{index}: {count} documents, {index.stat().st_size / 1e9:.1f} GB"


if __name__ == "__main__":
    root = Path(sys.argv[1])
    partitions = sys.argv[2:] or sorted(folder.parent.name for folder in root.glob("*/corpus"))
    with Pool(len(partitions)) as pool:
        jobs = [pool.apply_async(build, (root / name / "corpus", root / "bm25" / f"{name}.db")) for name in partitions]
        for job in jobs:
            print(job.get(), flush=True)
