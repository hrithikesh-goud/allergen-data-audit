"""Run the whole project in the right order with one command.

This is where the three members' parts become one project.

  python -m src.run_pipeline                    # clean -> match -> evaluate (data already downloaded)
  python -m src.run_pipeline --ingest 2000      # download all three datasets first
  python -m src.run_pipeline --extract          # also run the GLiNER extractor (about 10-20 min on a laptop CPU)
"""
import argparse
import logging

from src import clean, evaluate, extract, ingest_off, ingest_usda, match
from src.config import COLLECTIONS
from src.db import get_db

log = logging.getLogger(__name__)

DATASETS = ["us", "usda", "uk_ie"]  # Hrithikesh, Durga, Shain


def ingest_all(db, max_products: int):
    ingest_off.ingest(db[COLLECTIONS["us"]], "us", max_products)
    ingest_usda.ingest(db[COLLECTIONS["usda"]], max_products)
    ingest_off.ingest(db[COLLECTIONS["uk_ie"]], "uk_ie", max_products)


def clean_all(db) -> list:
    reports = []
    for dataset in DATASETS:
        if db[COLLECTIONS[dataset]].count_documents({}) == 0:
            log.warning("Skipping %s: no raw data yet", dataset)
            continue
        reports.append(clean.run_cleaning(db, dataset))
    return reports


def main():
    parser = argparse.ArgumentParser(description="Run the allergen audit pipeline")
    parser.add_argument("--ingest", type=int, metavar="N", help="download N records per dataset first")
    parser.add_argument("--extract", action="store_true", help="run the GLiNER extractor on both regions")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = get_db()
    if args.ingest:
        ingest_all(db, args.ingest)
    for report in clean_all(db):
        clean.print_report(report)

    # Stage 3: matching (only possible once both US datasets are cleaned)
    if db["clean_off_us"].count_documents({}) and db["clean_usda"].count_documents({}):
        r = match.match_products(db)
        log.info("Matched %s US products with USDA by barcode", r["matched"])

    # Stage 4: AI extractor (slow, so only when asked)
    if args.extract:
        model = extract.load_model()
        for dataset in ("us", "uk_ie"):
            if db[extract.CLEAN_COLLECTIONS[dataset]].count_documents({}):
                counts = extract.run_extraction(db, dataset, extract.GlinerExtractor(model, dataset))
                log.info("Extractor on %s: %s", dataset, counts)

    # Stage 6: evaluation (Part B appears once hand labels exist)
    if db["allergen_predictions"].count_documents({}):
        results = evaluate.evaluate(db)
        evaluate.OUT.mkdir(exist_ok=True)
        (evaluate.OUT / "results.md").write_text(evaluate.write_markdown(results), encoding="utf-8")
        log.info("Evaluation written to reports/results.md")


if __name__ == "__main__":
    main()
