"""Acquisition for datasets 1 and 3: Open Food Facts products into MongoDB.

Dataset 1 (Hrithikesh):  python -m src.ingest_off --region us    --max-products 2000   -> raw_off_us
Dataset 3 (Shain):       python -m src.ingest_off --region uk_ie --max-products 2000   -> raw_off_uk
"""
import argparse
import logging
import time
from datetime import datetime, timezone

from src.config import (
    COLLECTIONS,
    OFF_FIELDS,
    OFF_PAGE_SIZE,
    OFF_REGIONS,
    OFF_SEARCH_URL,
    OFF_SECONDS_BETWEEN_PAGES,
    OFF_USER_AGENT,
)
from src.db import get_db
from src.http_utils import ApiError, get_json

log = logging.getLogger(__name__)


# Open Food Facts has two search endpoints. The v2 API is the modern one, but it is sometimes
# overloaded (timeouts / HTTP 503). The older "cgi/search.pl" endpoint returns the same products
# in the same JSON shape, so we use it as a fallback instead of stopping the whole download.
OFF_LEGACY_SEARCH_URL = "https://world.openfoodfacts.org/cgi/search.pl"


def fetch_page(country: str, page: int, session=None) -> list:
    """Download one page of products sold in one country (v2 API, then the legacy endpoint)."""
    headers = {"User-Agent": OFF_USER_AGENT}
    params = {
        "countries_tags_en": country,
        "fields": ",".join(OFF_FIELDS),
        "page": page,
        "page_size": OFF_PAGE_SIZE,
        "sort_by": "unique_scans_n",  # most-scanned products first: real, popular items
    }
    try:
        data = get_json(OFF_SEARCH_URL, params, headers=headers, session=session)
    except ApiError:
        log.warning("v2 search failed for page %s; trying the legacy search endpoint", page)
        legacy = {
            "action": "process", "json": 1,
            "tagtype_0": "countries", "tag_contains_0": "contains", "tag_0": country,
            "fields": params["fields"], "page": page, "page_size": OFF_PAGE_SIZE, "sort_by": "unique_scans_n",
        }
        data = get_json(OFF_LEGACY_SEARCH_URL, legacy, headers=headers, session=session)
    return data.get("products", [])


def is_valid_raw(product: dict) -> bool:
    """A raw product is worth keeping only if it has a barcode."""
    code = product.get("code")
    return isinstance(code, str) and code.strip() != ""


def save_products(collection, products: list, region: str, acquired_at: datetime) -> dict:
    """Upsert each product on its barcode, so re-running never creates duplicates."""
    counts = {"received": len(products), "saved": 0, "skipped_no_barcode": 0}
    for product in products:
        if not is_valid_raw(product):
            counts["skipped_no_barcode"] += 1
            continue
        barcode = product["code"].strip()
        document = {
            "_id": barcode,
            "source": "open_food_facts",
            "region": region,
            "acquired_at": acquired_at,
            "raw": product,  # the API response, unchanged
        }
        collection.replace_one({"_id": barcode}, document, upsert=True)
        counts["saved"] += 1
    return counts


def ingest(collection, region: str, max_products: int, session=None, pause: float = OFF_SECONDS_BETWEEN_PAGES,
           start_page: int = 1) -> dict:
    """Page through each country of the region until max_products are saved or pages run out.
    start_page lets a stopped download carry on where it left off (upserts mean no duplicates)."""
    acquired_at = datetime.now(timezone.utc)
    totals = {"pages": 0, "received": 0, "saved": 0, "skipped_no_barcode": 0}

    for i, country in enumerate(OFF_REGIONS[region]):
        page = start_page if i == 0 else 1
        while collection.count_documents({}) < max_products:  # counts earlier runs too, so resuming works
            products = fetch_page(country, page, session=session)
            if not products:
                log.info("%s: no more products after page %s", country, page - 1)
                break
            products = products[: max_products - collection.count_documents({})]  # never go over the target
            counts = save_products(collection, products, region, acquired_at)
            totals["pages"] += 1
            for key in ("received", "saved", "skipped_no_barcode"):
                totals[key] += counts[key]
            log.info("%s page %s: %s saved (collection now %s/%s)", country, page, counts["saved"],
                     collection.count_documents({}), max_products)
            page += 1
            time.sleep(pause)  # respect the 10 requests/minute search limit
        if collection.count_documents({}) >= max_products:
            break
    return totals


def main():
    parser = argparse.ArgumentParser(description="Download Open Food Facts products into MongoDB")
    parser.add_argument("--region", choices=list(OFF_REGIONS), required=True)
    parser.add_argument("--max-products", type=int, default=100)
    parser.add_argument("--start-page", type=int, default=1, help="resume a stopped download from this page")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    collection = get_db()[COLLECTIONS[args.region]]
    totals = ingest(collection, args.region, args.max_products, start_page=args.start_page)
    log.info("Done: %s", totals)
    log.info("%s now holds %s products", collection.name, collection.count_documents({}))


if __name__ == "__main__":
    main()
