"""Demo queries on the raw data.

Run:  python -m src.queries --region us      (or uk_ie)
"""
import argparse
import logging

from src.config import COLLECTIONS
from src.db import get_db

log = logging.getLogger(__name__)


def query1_milk_not_tagged(collection, limit: int = 20) -> list:
    """Query 1: ingredient text mentions 'milk' but the allergen tags do not include en:milk.

    This simple word match also catches 'coconut milk' - exactly the kind of
    false alarm our AI extractor must handle better.
    """
    query = {
        "raw.ingredients_text": {"$regex": r"\bmilk\b", "$options": "i"},
        "raw.allergens_tags": {"$ne": "en:milk"},
    }
    projection = {"raw.product_name": 1, "raw.ingredients_text": 1, "raw.allergens_tags": 1}
    return list(collection.find(query, projection).limit(limit))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", choices=["us", "uk_ie"], default="us")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    collection = get_db()[COLLECTIONS[args.region]]
    total = collection.count_documents({})
    results = query1_milk_not_tagged(collection)
    print(f"\nQuery 1 on {collection.name}: mentions milk but NOT tagged en:milk "
          f"(up to 20 shown, {total} products stored)\n")
    for doc in results:
        raw = doc["raw"]
        print(f"- {doc['_id']} | {raw.get('product_name', '(no name)')}")
        print(f"    tags: {raw.get('allergens_tags', [])}")
        print(f"    ingredients: {(raw.get('ingredients_text') or '')[:120]}...")
    print(f"\n{len(results)} product(s) found.")


if __name__ == "__main__":
    main()
