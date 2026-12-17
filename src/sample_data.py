"""Shareable data sample for the code archive (the brief asks for "shareable data/samples").

  python -m src.sample_data --export 100     save 100 raw records per dataset to data/sample/*.json
  python -m src.sample_data --load           load data/sample/*.json into MongoDB (no API key or internet needed)

After --load, the normal pipeline runs on the sample:  python -m src.run_pipeline --extract
"""
import argparse
import json
import logging
from pathlib import Path

from src.config import COLLECTIONS
from src.db import get_db

log = logging.getLogger(__name__)
SAMPLE_DIR = Path("data/sample")


def export_sample(db, n: int, folder: Path = SAMPLE_DIR) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    for dataset, name in COLLECTIONS.items():
        docs = list(db[name].find({}).sort("_id", 1).limit(n))
        (folder / f"{name}.json").write_text(json.dumps(docs, default=str, indent=1), encoding="utf-8")
        counts[name] = len(docs)
    return counts


def load_sample(db, folder: Path = SAMPLE_DIR) -> dict:
    counts = {}
    for name in COLLECTIONS.values():
        path = folder / f"{name}.json"
        if not path.exists():
            log.warning("%s not found, skipped", path)
            continue
        docs = json.loads(path.read_text(encoding="utf-8"))
        for d in docs:
            db[name].replace_one({"_id": d["_id"]}, d, upsert=True)  # upsert: loading twice never duplicates
        counts[name] = len(docs)
    return counts


def main():
    p = argparse.ArgumentParser(description="Export or load the shareable data sample")
    p.add_argument("--export", type=int, metavar="N")
    p.add_argument("--load", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db = get_db()
    if a.export:
        print("Exported:", export_sample(db, a.export))
    if a.load:
        print("Loaded:", load_sample(db))


if __name__ == "__main__":
    main()
