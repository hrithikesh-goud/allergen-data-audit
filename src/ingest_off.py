"""Acquisition for datasets 1 and 3: Open Food Facts products into MongoDB.

Dataset 1 (Hrithikesh):  python -m src.ingest_off --region us    --max-products 2000   -> raw_off_us
Dataset 3 (Shain):       python -m src.ingest_off --region uk_ie --max-products 2000   -> raw_off_uk
"""
import argparse
import logging
import time
from datetime import datetime, timezone

import requests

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


# Open Food Facts search can be overloaded (timeouts / HTTP 5xx), so we try three search services in turn:
#   1. the v2 search API (the documented one)
#   2. Search-a-licious, their newer Elasticsearch-based search service
#   3. the legacy cgi/search.pl endpoint
# If all three fail, the run stops with a clear error. Single-product lookups (by barcode) use a
# different, lighter part of the API - see ingest_by_barcode() below.
OFF_SEARCHALICIOUS_URL = "https://search.openfoodfacts.org/search"
OFF_LEGACY_SEARCH_URL = "https://world.openfoodfacts.org/cgi/search.pl"
OFF_PRODUCT_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"
OFF_SECONDS_BETWEEN_LOOKUPS = 1.5   # product reads are rate-limited per computer; ~40 a minute stays well under it


def fetch_page(country: str, page: int, session=None, category: str | None = None) -> list:
    """Download one page of products sold in one country (optionally one category),
    trying each search service in turn."""
    headers = {"User-Agent": OFF_USER_AGENT}
    fields = ",".join(OFF_FIELDS)
    v2 = {"countries_tags_en": country, "fields": fields, "page": page, "page_size": OFF_PAGE_SIZE,
          "sort_by": "unique_scans_n"}
    q = f'countries_tags:"en:{country}"'
    legacy = {"action": "process", "json": 1, "tagtype_0": "countries", "tag_contains_0": "contains",
              "tag_0": country, "fields": fields, "page": page, "page_size": OFF_PAGE_SIZE}
    if category:
        v2["categories_tags_en"] = category
        q += f' AND categories_tags:"en:{category}"'
        legacy.update({"tagtype_1": "categories", "tag_contains_1": "contains", "tag_1": category})
    attempts = [
        ("v2 search", OFF_SEARCH_URL, v2),
        ("Search-a-licious", OFF_SEARCHALICIOUS_URL, {"q": q, "fields": fields, "page": page,
                                                      "page_size": OFF_PAGE_SIZE}),
        ("legacy search", OFF_LEGACY_SEARCH_URL, legacy),
    ]
    for name, url, params in attempts:
        try:
            data = get_json(url, params, headers=headers, session=session, retries=2)
        except ApiError:
            log.warning("%s failed for %s page %s; trying the next search service", name, country, page)
            continue
        # v2 and legacy return {"products": [...]}; Search-a-licious returns {"hits": [...]}
        return data.get("products") or data.get("hits") or []
    raise ApiError(f"All Open Food Facts search services failed for {country} page {page}. "
                   "For US products use: python -m src.ingest_off --region us --from-usda-barcodes")


def fetch_page_patiently(country: str, page: int, session=None, rounds: int = 5, wait: int = 120,
                         category: str | None = None) -> list:
    """Open Food Facts search fails on and off. Instead of stopping the whole download when every
    search service fails for one page, wait 2 minutes and try that page again (up to 5 rounds).
    Only if it keeps failing for ~10 minutes do we stop, with a message saying how to resume."""
    for round_no in range(1, rounds + 1):
        try:
            return fetch_page(country, page, session=session, category=category) if category \
                else fetch_page(country, page, session=session)
        except ApiError:
            if round_no == rounds:
                raise ApiError(f"Open Food Facts search kept failing for {country} page {page}. "
                               f"Wait 15 minutes, then resume with: --start-page {page}")
            log.warning("All search services failed for %s page %s (round %s/%s). Waiting %s s...",
                        country, page, round_no, rounds, wait)
            time.sleep(wait)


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
            products = fetch_page_patiently(country, page, session=session)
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


# ---------------------------------------------------------------------------
# Acquisition by category (when deep search pages keep failing)
# ---------------------------------------------------------------------------
# Search gets slower the deeper you page (page 11 = skip the first 1,000 results), and that is where
# Open Food Facts kept timing out. Splitting the same country into common food categories keeps every
# request on the first few pages. A product in two categories is simply upserted once.
OFF_CATEGORIES = [
    "snacks", "biscuits-and-cakes", "chocolates", "confectioneries", "breakfast-cereals", "breads",
    "dairies", "cheeses", "yogurts", "desserts", "frozen-foods", "meals", "sauces", "condiments",
    "spreads", "plant-based-foods", "meats", "seafood", "beverages", "soups", "pastas", "crisps",
]


def ingest_by_category(collection, region: str, max_products: int, session=None,
                       pause: float = OFF_SECONDS_BETWEEN_PAGES, pages_per_category: int = 4) -> dict:
    acquired_at = datetime.now(timezone.utc)
    totals = {"requests": 0, "received": 0, "new": 0, "categories_skipped": 0}
    for country in OFF_REGIONS[region]:
        for category in OFF_CATEGORIES:
            for page in range(1, pages_per_category + 1):
                if collection.count_documents({}) >= max_products:
                    return totals
                before = collection.count_documents({})
                try:
                    products = fetch_page_patiently(country, page, session=session, rounds=2, wait=60,
                                                    category=category)
                except ApiError:
                    log.warning("Skipping %s / %s from page %s: search kept failing", country, category, page)
                    totals["categories_skipped"] += 1
                    break
                totals["requests"] += 1
                if not products:
                    break
                save_products(collection, products[: max_products - before], region, acquired_at)
                new = collection.count_documents({}) - before
                totals["received"] += len(products)
                totals["new"] += new
                log.info("%s / %s page %s: %s new (collection now %s/%s)", country, category, page, new,
                         collection.count_documents({}), max_products)
                time.sleep(pause)
    return totals


# ---------------------------------------------------------------------------
# Acquisition by barcode (used when search is down, and it guarantees US <-> USDA matches)
# ---------------------------------------------------------------------------

def off_code(gtin) -> str:
    """USDA stores GTIN/UPC codes of 12-14 digits; Open Food Facts uses 13-digit EAN for most US products.
    Keep digits only and trim extra leading zeros down to 13 digits (12-digit UPCs work as they are)."""
    digits = "".join(ch for ch in str(gtin or "") if ch.isdigit())
    while len(digits) > 13 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def fetch_product(code: str, session=None, retries: int = 3, max_rate_limit_waits: int = 10):
    """Look up one product. Returns the product dict, or None if Open Food Facts doesn't have it.
    A 404 means 'not in the database' - normal, not an error - so it is not retried.
    A 429 means 'too many requests': we wait (60 s, or what the server asks) and try again,
    without counting it as a failure, because the server is fine - we were just too fast."""
    session = session or requests.Session()
    attempt, waits = 1, 0
    while attempt <= retries:
        try:
            r = session.get(OFF_PRODUCT_URL.format(code=code), params={"fields": ",".join(OFF_FIELDS)},
                            headers={"User-Agent": OFF_USER_AGENT}, timeout=60)
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                waits += 1
                if waits > max_rate_limit_waits:
                    raise ApiError("Open Food Facts keeps rate-limiting us. Stop other downloads and try again "
                                   "in 15 minutes; the run will continue where it stopped.")
                wait = int(r.headers.get("Retry-After", 60)) if str(r.headers.get("Retry-After", "")).isdigit() else 60
                log.warning("Rate limited by Open Food Facts (429). Waiting %s s, then continuing...", wait)
                time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            if data.get("status") != 1:
                return None
            product = data.get("product") or {}
            product.setdefault("code", data.get("code", code))
            return product
        except (requests.RequestException, ValueError) as err:
            log.warning("Lookup of %s failed (attempt %s/%s): %s", code, attempt, retries, err)
            time.sleep(5 * attempt)
            attempt += 1
    raise ApiError(f"Product lookup for {code} kept failing; Open Food Facts may be down")


def ingest_by_barcode(collection, barcodes: list, max_products: int, region: str = "us", session=None,
                      pause: float = OFF_SECONDS_BETWEEN_LOOKUPS) -> dict:
    """Look up each barcode on Open Food Facts until the collection holds max_products."""
    acquired_at = datetime.now(timezone.utc)
    totals = {"looked_up": 0, "found": 0, "not_in_off": 0, "already_stored": 0}
    stored = {d["_id"] for d in collection.find({}, {"_id": 1})}
    for code in dict.fromkeys(off_code(b) for b in barcodes if off_code(b)):  # keeps order, no repeats
        if collection.count_documents({}) >= max_products:
            break
        if code in stored or code.zfill(13) in stored:
            totals["already_stored"] += 1
            continue
        product = fetch_product(code, session=session)
        totals["looked_up"] += 1
        if product:
            save_products(collection, [product], region, acquired_at)
            totals["found"] += 1
        else:
            totals["not_in_off"] += 1
        if totals["looked_up"] % 50 == 0:
            log.info("Looked up %s barcodes: %s found; collection now %s/%s", totals["looked_up"],
                     totals["found"], collection.count_documents({}), max_products)
        time.sleep(pause)
    return totals


def main():
    parser = argparse.ArgumentParser(description="Download Open Food Facts products into MongoDB")
    parser.add_argument("--region", choices=list(OFF_REGIONS), required=True)
    parser.add_argument("--max-products", type=int, default=100)
    parser.add_argument("--start-page", type=int, default=1, help="resume a stopped download from this page")
    parser.add_argument("--from-usda-barcodes", action="store_true",
                        help="US only: look up the barcodes already in raw_usda instead of searching")
    parser.add_argument("--by-category", action="store_true",
                        help="split the search into food categories (use when deep pages keep failing)")
    parser.add_argument("--pause", type=float, default=OFF_SECONDS_BETWEEN_LOOKUPS,
                        help="seconds between barcode lookups (raise it if you see 429 errors)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db = get_db()
    collection = db[COLLECTIONS[args.region]]
    if args.from_usda_barcodes:
        if args.region != "us":
            raise SystemExit("--from-usda-barcodes only makes sense for --region us (USDA is US data)")
        barcodes = [d["raw"].get("gtinUpc") for d in db[COLLECTIONS["usda"]].find({}, {"raw.gtinUpc": 1})]
        if not barcodes:
            raise SystemExit("raw_usda is empty. Run first: python -m src.ingest_usda --max-products 3000")
        log.info("Looking up %s USDA barcodes on Open Food Facts (one every %s s)", len(barcodes), args.pause)
        totals = ingest_by_barcode(collection, barcodes, args.max_products, pause=args.pause)
    elif args.by_category:
        totals = ingest_by_category(collection, args.region, args.max_products)
    else:
        totals = ingest(collection, args.region, args.max_products, start_page=args.start_page)
    log.info("Done: %s", totals)
    log.info("%s now holds %s products", collection.name, collection.count_documents({}))


if __name__ == "__main__":
    main()
