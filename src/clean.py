"""Stage 2 - Validation and cleaning. Each member cleans their own dataset.

Hrithikesh:  python -m src.clean --dataset us     raw_off_us -> clean_off_us
Durga:       python -m src.clean --dataset usda   raw_usda   -> clean_usda
Shain:       python -m src.clean --dataset uk_ie  raw_off_uk -> clean_off_uk

Every step logs how many records it removed, and the counts are saved in the
cleaning_reports collection for the report.
"""
import argparse
import logging
import re
from datetime import datetime, timezone

from src.allergens import UK_EU_ALLERGENS, US_ALLERGENS
from src.config import COLLECTIONS
from src.db import get_db

log = logging.getLogger(__name__)

CLEAN_COLLECTIONS = {"us": "clean_off_us", "usda": "clean_usda", "uk_ie": "clean_off_uk"}
RULES = {"us": US_ALLERGENS, "uk_ie": UK_EU_ALLERGENS, "usda": US_ALLERGENS}


# ---------- Small helpers (shared by all three datasets) ----------

def normalise_barcode(code) -> str:
    """Keep digits only and drop leading zeros, so '0012345678905' and '12345678905' match."""
    digits = re.sub(r"\D", "", str(code or ""))
    return digits.lstrip("0")


def normalise_text(text) -> str:
    """Lower case, one space between words, no spaces at the ends."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def listed_allergens(tags: list, rules: dict) -> list:
    """Turn Open Food Facts tags (en:milk) into our allergen names (milk) under one set of rules."""
    tags = set(tags or [])
    return sorted(name for name, tag in rules.items() if tag in tags)


# ---------- Turning one raw document into one clean record ----------

def extract_off(doc: dict, dataset: str) -> dict:
    raw = doc.get("raw", {})
    # UK/Ireland products can carry several languages; prefer the English text when present
    text = raw.get("ingredients_text_en") or raw.get("ingredients_text")
    return {
        "barcode_raw": doc["_id"],
        "barcode": normalise_barcode(doc["_id"]),
        "product_name": (raw.get("product_name") or "").strip(),
        "brand": (raw.get("brands") or "").strip(),
        "ingredients": normalise_text(text),
        "allergen_tags": raw.get("allergens_tags") or [],
        "trace_tags": raw.get("traces_tags") or [],
        "listed_allergens": listed_allergens(raw.get("allergens_tags"), RULES[dataset]),
        "categories": raw.get("categories_tags") or [],
        "source": "open_food_facts",
        "region": dataset,
        "rules": "US-9" if dataset == "us" else "UK/EU-14",
    }


def extract_usda(doc: dict) -> dict:
    raw = doc.get("raw", {})
    return {
        "fdc_id": doc["_id"],
        "barcode_raw": raw.get("gtinUpc"),
        "barcode": normalise_barcode(raw.get("gtinUpc")),
        "product_name": (raw.get("description") or "").strip(),
        "brand": (raw.get("brandOwner") or raw.get("brandName") or "").strip(),
        "ingredients": normalise_text(raw.get("ingredients")),
        "published_date": raw.get("publishedDate") or "",
        "source": "usda_fdc_branded",
        "region": "us",
        "rules": "US-9",
    }


# ---------- The cleaning steps ----------

def clean_records(records: list, dataset: str) -> tuple[list, dict]:
    """Apply the cleaning steps in order and count what each step removes."""
    report = {"raw": len(records)}

    step = [r for r in records if r["barcode"]]
    report["removed_no_barcode"] = len(records) - len(step)

    before = len(step)
    step = [r for r in step if len(r["ingredients"]) >= 3]  # empty or 1-2 characters = a "stub"
    report["removed_no_ingredients"] = before - len(step)

    # Remove duplicate barcodes. USDA can hold several submissions of one product: keep the newest.
    before = len(step)
    if dataset == "usda":
        step.sort(key=lambda r: r["published_date"], reverse=True)
    seen, unique = set(), []
    for r in step:
        if r["barcode"] not in seen:
            seen.add(r["barcode"])
            unique.append(r)
    report["removed_duplicate_barcode"] = before - len(unique)

    report["clean"] = len(unique)
    return unique, report


def run_cleaning(db, dataset: str) -> dict:
    raw_collection = db[COLLECTIONS[dataset]]
    clean_collection = db[CLEAN_COLLECTIONS[dataset]]

    raw_docs = list(raw_collection.find({}))
    if not raw_docs:
        raise RuntimeError(f"{raw_collection.name} is empty. Run the ingestion for '{dataset}' first.")

    extract = extract_usda if dataset == "usda" else (lambda d: extract_off(d, dataset))
    records, report = clean_records([extract(d) for d in raw_docs], dataset)

    cleaned_at = datetime.now(timezone.utc)
    clean_collection.delete_many({})  # rebuild from raw every time, so the result always matches the code
    for r in records:
        r["_id"] = r["barcode"]
        r["cleaned_at"] = cleaned_at
    if records:
        clean_collection.insert_many(records)

    report.update({"_id": dataset, "dataset": dataset, "cleaned_at": cleaned_at})
    db["cleaning_reports"].replace_one({"_id": dataset}, report, upsert=True)
    return report


def print_report(report: dict):
    print(f"\nCleaning report: {report['dataset']}")
    for key in ("raw", "removed_no_barcode", "removed_no_ingredients", "removed_duplicate_barcode", "clean"):
        print(f"  {key:<28}{report[key]:>6}")


def main():
    parser = argparse.ArgumentParser(description="Clean one dataset")
    parser.add_argument("--dataset", choices=list(CLEAN_COLLECTIONS), required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print_report(run_cleaning(get_db(), args.dataset))


if __name__ == "__main__":
    main()
