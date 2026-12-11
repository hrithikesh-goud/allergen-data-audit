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


def main():
    parser = argparse.ArgumentParser(description="Download USDA branded foods into MongoDB")
    parser.add_argument("--max-products", type=int, default=100)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if USDA_API_KEY == "DEMO_KEY":
        log.warning("Using DEMO_KEY (about 30 requests an hour). Put your own key in .env for the full run.")
    collection = get_db()[COLLECTIONS["usda"]]
    totals = ingest(collection, args.max_products)
    log.info("Done: %s", totals)


if __name__ == "__main__":
    main()
