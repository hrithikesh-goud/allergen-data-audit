"""Acquisition for dataset 2 (Durga): USDA FoodData Central Branded Foods into MongoDB (raw_usda).

Run:  python -m src.ingest_usda --max-products 2000
Needs a free API key in .env (USDA_API_KEY). DEMO_KEY works for a quick test only.
"""
import argparse
import logging
import time
from datetime import datetime, timezone

from src.config import (
    COLLECTIONS,
    USDA_API_KEY,
    USDA_PAGE_SIZE,
    USDA_QUERIES,
    USDA_SEARCH_URL,
    USDA_SECONDS_BETWEEN_PAGES,
)
from src.db import get_db
from src.http_utils import get_json

log = logging.getLogger(__name__)


def fetch_page(query: str, page: int, session=None) -> list:
    """Download one page of branded foods that match a search word."""
    params = {
        "query": query,
        "dataType": "Branded",
        "pageSize": USDA_PAGE_SIZE,
        "pageNumber": page,
        "api_key": USDA_API_KEY,
    }
    data = get_json(USDA_SEARCH_URL, params, session=session)
    return data.get("foods", [])


def is_valid_raw(food: dict) -> bool:
    """Keep a food only if it has an FDC ID (our _id)."""
    return isinstance(food.get("fdcId"), int)


def save_foods(collection, foods: list, query: str, acquired_at: datetime) -> dict:
    """Upsert on the FDC ID, so a food found by two search words is stored once."""
    counts = {"received": len(foods), "saved": 0, "skipped_invalid": 0}
    for food in foods:
        if not is_valid_raw(food):
            counts["skipped_invalid"] += 1
            continue
        document = {
            "_id": food["fdcId"],
            "source": "usda_fdc_branded",
            "search_query": query,
            "acquired_at": acquired_at,
            "raw": food,  # the API response, unchanged
        }
        collection.replace_one({"_id": food["fdcId"]}, document, upsert=True)
        counts["saved"] += 1
    return counts


def ingest(collection, max_products: int, session=None, pause: float = USDA_SECONDS_BETWEEN_PAGES) -> dict:
    """Search each word in turn until the collection holds max_products distinct foods."""
    acquired_at = datetime.now(timezone.utc)
    totals = {"pages": 0, "received": 0, "saved": 0, "skipped_invalid": 0}

    for query in USDA_QUERIES:
        page = 1
        while collection.count_documents({}) < max_products:
            foods = fetch_page(query, page, session=session)
            if not foods:
                break
            counts = save_foods(collection, foods, query, acquired_at)
            totals["pages"] += 1
            for key in ("received", "saved", "skipped_invalid"):
                totals[key] += counts[key]
            log.info("'%s' page %s: %s saved, collection now %s", query, page, counts["saved"],
                     collection.count_documents({}))
            page += 1
            time.sleep(pause)
        if collection.count_documents({}) >= max_products:
            break
    totals["distinct_in_collection"] = collection.count_documents({})
    return totals


def ingest_targeted(collection, barcodes: list, session=None, pause: float = 3.7) -> dict:
    """Look up specific Open Food Facts barcodes in USDA, one search per barcode.

    Why: a general word search ("snack", "cereal") rarely returns the same products that
    Open Food Facts holds, so few barcodes match. Searching by barcode finds the same product directly.
    3.7 seconds between calls keeps us under USDA's limit of 1,000 requests an hour.
    """
    acquired_at = datetime.now(timezone.utc)
    totals = {"searched": 0, "found": 0, "saved": 0}
    for barcode in barcodes:
        foods = fetch_page(barcode, 1, session=session)
        totals["searched"] += 1
        # Keep only the exact product: the search can also return foods that merely mention the number
        same = [f for f in foods if str(f.get("gtinUpc") or "").lstrip("0") == barcode.lstrip("0")]
        if same:
            totals["found"] += 1
            totals["saved"] += save_foods(collection, same, f"barcode:{barcode}", acquired_at)["saved"]
        if totals["searched"] % 25 == 0:
            log.info("Targeted lookup: %s searched, %s found in USDA", totals["searched"], totals["found"])
        time.sleep(pause)
    return totals


def main():
    parser = argparse.ArgumentParser(description="Download USDA branded foods into MongoDB")
    parser.add_argument("--max-products", type=int, default=100)
    parser.add_argument("--targeted", type=int, metavar="N",
                        help="instead, look up N cleaned Open Food Facts US barcodes in USDA (for matching)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if USDA_API_KEY == "DEMO_KEY":
        log.warning("Using DEMO_KEY (about 30 requests an hour). Put your own key in .env for the full run.")
    db = get_db()
    collection = db[COLLECTIONS["usda"]]
    if args.targeted:
        # Search with the barcode as printed (with leading zeros), which is how USDA stores gtinUpc
        barcodes = [d["barcode_raw"] for d in db["clean_off_us"].find({}, {"barcode_raw": 1}).limit(args.targeted)]
        if not barcodes:
            raise SystemExit("clean_off_us is empty. Run: python -m src.clean --dataset us")
        totals = ingest_targeted(collection, barcodes)
    else:
        totals = ingest(collection, args.max_products)
    log.info("Done: %s", totals)


if __name__ == "__main__":
    main()
