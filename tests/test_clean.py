"""Tests for Stage 2 (cleaning) and the pipeline runner."""
import mongomock
import pytest

from src import clean, run_pipeline
from src.allergens import UK_EU_ALLERGENS, US_ALLERGENS


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_db"]


# ---------- Helpers ----------

def test_normalise_barcode_removes_leading_zeros_and_symbols():
    assert clean.normalise_barcode("0012345678905") == "12345678905"
    assert clean.normalise_barcode(" 012-345 ") == "12345"
    assert clean.normalise_barcode(None) == ""


def test_normalise_text():
    assert clean.normalise_text("  Sugar,   MILK\n powder ") == "sugar, milk powder"


def test_listed_allergens_depends_on_rules():
    tags = ["en:milk", "en:celery"]
    assert clean.listed_allergens(tags, US_ALLERGENS) == ["milk"]              # celery is not a US allergen
    assert clean.listed_allergens(tags, UK_EU_ALLERGENS) == ["celery", "milk"]


# ---------- Cleaning steps ----------

def rec(barcode, ingredients="sugar, milk", date=""):
    return {"barcode": barcode, "ingredients": ingredients, "published_date": date}


def test_clean_records_counts_every_removed_record():
    records = [rec("1"), rec(""), rec("2", ""), rec("1"), rec("3")]
    kept, report = clean.clean_records(records, "us")
    assert [r["barcode"] for r in kept] == ["1", "3"]
    assert report == {"raw": 5, "removed_no_barcode": 1, "removed_no_ingredients": 1,
                      "removed_duplicate_barcode": 1, "clean": 2}
    assert report["raw"] - report["clean"] == (report["removed_no_barcode"] + report["removed_no_ingredients"]
                                               + report["removed_duplicate_barcode"])


def test_usda_duplicates_keep_newest():
    records = [rec("5", "old text", "2021-01-01"), rec("5", "new text", "2025-06-01")]
    kept, _ = clean.clean_records(records, "usda")
    assert kept[0]["ingredients"] == "new text"


# ---------- Full run on fake MongoDB ----------

def test_run_cleaning_off_uk_prefers_english_text(db):
    db["raw_off_uk"].insert_many([
        {"_id": "0501", "raw": {"ingredients_text": "Wasser, Sellerie", "ingredients_text_en": "Water, CELERY",
                                "allergens_tags": ["en:celery"]}},
        {"_id": "0502", "raw": {"ingredients_text": ""}},  # stub
    ])
    report = clean.run_cleaning(db, "uk_ie")
    doc = db["clean_off_uk"].find_one({"_id": "501"})
    assert doc["ingredients"] == "water, celery"
    assert doc["listed_allergens"] == ["celery"]
    assert report["clean"] == 1 and report["removed_no_ingredients"] == 1
    assert db["cleaning_reports"].find_one({"_id": "uk_ie"})["clean"] == 1


def test_run_cleaning_usda(db):
    db["raw_usda"].insert_many([
        {"_id": 1, "raw": {"gtinUpc": "012345678905", "ingredients": "Flour, Milk", "publishedDate": "2024-01-01"}},
        {"_id": 2, "raw": {"gtinUpc": None, "ingredients": "Salt"}},
    ])
    report = clean.run_cleaning(db, "usda")
    assert report["clean"] == 1 and report["removed_no_barcode"] == 1
    assert db["clean_usda"].find_one({"_id": "12345678905"})["fdc_id"] == 1


def test_rerunning_cleaning_does_not_duplicate(db):
    db["raw_off_us"].insert_one({"_id": "1", "raw": {"ingredients_text": "milk"}})
    clean.run_cleaning(db, "us")
    clean.run_cleaning(db, "us")
    assert db["clean_off_us"].count_documents({}) == 1


def test_cleaning_empty_raw_collection_gives_clear_error(db):
    with pytest.raises(RuntimeError, match="Run the ingestion"):
        clean.run_cleaning(db, "us")


def test_pipeline_cleans_whatever_has_been_downloaded(db):
    db["raw_off_us"].insert_one({"_id": "1", "raw": {"ingredients_text": "milk"}})
    reports = run_pipeline.clean_all(db)  # USDA and UK not downloaded yet: skipped, no crash
    assert [r["dataset"] for r in reports] == ["us"]
