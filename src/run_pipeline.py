"""Run the whole project in the right order with one command.

This is where the three members' parts become one project.

  python -m src.run_pipeline                    # clean all three datasets (data already downloaded)
  python -m src.run_pipeline --ingest 2000      # download all three datasets first, then clean

Later stages (matching, AI extractor, evaluation) are added to STAGES as they are built.
"""
import argparse
import logging

from src import clean, ingest_off, ingest_usda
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
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = get_db()
    if args.ingest:
        ingest_all(db, args.ingest)
    for report in clean_all(db):
        clean.print_report(report)


if __name__ == "__main__":
    main()
