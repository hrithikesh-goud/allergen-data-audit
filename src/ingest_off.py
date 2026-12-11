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
from src.http_utils import get_json

log = logging.getLogger(__name__)


def fetch_page(country: str, page: int, session=None) -> list:
    """Download one page of products sold in one country."""
    params = {
        "countries_tags_en": country,
        "fields": ",".join(OFF_FIELDS),
        "page": page,
        "page_size": OFF_PAGE_SIZE,
        "sort_by": "unique_scans_n",  # most-scanned products first: real, popular items
    }
    data = get_json(OFF_SEARCH_URL, params, headers={"User-Agent": OFF_USER_AGENT}, session=session)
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


def ingest(collection, region: str, max_products: int, session=None, pause: float = OFF_SECONDS_BETWEEN_PAGES) -> dict:
    """Page through each country of the region until max_products are saved or pages run out."""
    acquired_at = datetime.now(timezone.utc)
    totals = {"pages": 0, "received": 0, "saved": 0, "skipped_no_barcode": 0}

    for country in OFF_REGIONS[region]:
        page = 1
        while totals["saved"] < max_products:
            products = fetch_page(country, page, session=session)
            if not products:
                log.info("%s: no more products after page %s", country, page - 1)
                break
            products = products[: max_products - totals["saved"]]  # never go over the target
            counts = save_products(collection, products, region, acquired_at)
            totals["pages"] += 1
            for key in ("received", "saved", "skipped_no_barcode"):
                totals[key] += counts[key]
            log.info("%s page %s: %s saved (total %s/%s)", country, page, counts["saved"], totals["saved"], max_products)
            page += 1
            time.sleep(pause)  # respect the 10 requests/minute search limit
        if totals["saved"] >= max_products:
            break
    return totals


def main():
    parser = argparse.ArgumentParser(description="Download Open Food Facts products into MongoDB")
    parser.add_argument("--region", choices=list(OFF_REGIONS), required=True)
    parser.add_argument("--max-products", type=int, default=100)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    collection = get_db()[COLLECTIONS[args.region]]
    totals = ingest(collection, args.region, args.max_products)
    log.info("Done: %s", totals)
    log.info("%s now holds %s products", collection.name, collection.count_documents({}))


if __name__ == "__main__":
    main()
