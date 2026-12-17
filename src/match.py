"""Stage 3 - Integration: match US Open Food Facts products with USDA products by barcode.

Run:  python -m src.match            clean_off_us + clean_usda -> matched_products

Why: Open Food Facts text is typed by volunteers; USDA text is supplied by the manufacturer.
When both exist for the same barcode, we can check whether the volunteer text and tags agree
with an independent source.
"""
import argparse
import logging
import re
from datetime import datetime, timezone

from src.db import get_db

log = logging.getLogger(__name__)


def ingredient_set(text: str) -> set:
    """Split ingredient text into a set of simple ingredient words, e.g. 'sugar, milk powder' -> {...}."""
    return {w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) > 2}


def jaccard(a: set, b: set) -> float:
    """Overlap of two sets: 1.0 = same words, 0.0 = nothing in common."""
    if not a and not b:
        return 1.0
    return round(len(a & b) / len(a | b), 3)


def match_products(db) -> dict:
    off, usda = db["clean_off_us"], db["clean_usda"]
    if off.count_documents({}) == 0 or usda.count_documents({}) == 0:
        raise RuntimeError("clean_off_us or clean_usda is empty. Run: python -m src.run_pipeline")

    # Both cleaners already used the normalised barcode (digits only, no leading zeros) as _id,
    # so a match is simply "the same _id in both collections".
    off_ids = {d["_id"] for d in off.find({}, {"_id": 1})}
    matched_at = datetime.now(timezone.utc)
    out = db["matched_products"]
    out.delete_many({})  # rebuilt every run, so it always matches the cleaned data

    docs = []
    for u in usda.find({"_id": {"$in": list(off_ids)}}):
        o = off.find_one({"_id": u["_id"]})
        docs.append({
            "_id": u["_id"],
            "off_name": o.get("product_name", ""),
            "usda_name": u.get("product_name", ""),
            "off_ingredients": o["ingredients"],
            "usda_ingredients": u["ingredients"],
            "off_listed_allergens": o.get("listed_allergens", []),
            "text_similarity": jaccard(ingredient_set(o["ingredients"]), ingredient_set(u["ingredients"])),
            "fdc_id": u.get("fdc_id"),
            "matched_at": matched_at,
        })
    if docs:
        out.insert_many(docs)

    report = {
        "_id": "match", "dataset": "match",
        "off_us_clean": len(off_ids),
        "usda_clean": usda.count_documents({}),
        "matched": len(docs),
        "match_rate_of_off": round(len(docs) / len(off_ids), 3),
        "mean_text_similarity": round(sum(d["text_similarity"] for d in docs) / len(docs), 3) if docs else None,
        "matched_at": matched_at,
    }
    db["cleaning_reports"].replace_one({"_id": "match"}, report, upsert=True)
    return report


def main():
    argparse.ArgumentParser(description="Match OFF US products with USDA by barcode").parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    r = match_products(get_db())
    print(f"\nMatching report\n  OFF US clean products   {r['off_us_clean']:>6}\n  USDA clean products     "
          f"{r['usda_clean']:>6}\n  matched by barcode      {r['matched']:>6}  ({r['match_rate_of_off']:.1%} of OFF US)")
    if r["matched"]:
        print(f"  mean ingredient overlap {r['mean_text_similarity']:>6}")
    else:
        print("  No overlap yet. Run: python -m src.ingest_usda --targeted 300  (looks up OFF barcodes in USDA)")


if __name__ == "__main__":
    main()
