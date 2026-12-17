"""Demo queries.

Query 1 (raw data):         python -m src.queries --region us
Query 2 (AI predictions):   python -m src.queries --region us --query 2 --category en:snacks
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


def query2_category_mismatches(predictions, region: str, category: str, limit: int = 20) -> list:
    """Query 2: products in one category where the AI found an allergen that the tags do not list.

    'categories' is an array, and MongoDB matches a value inside an array directly:
    {"categories": "en:snacks"} means "the array contains en:snacks".
    """
    query = {"region": region, "categories": category, "mismatch": True}
    projection = {"product_name": 1, "tags": 1, "missing_from_tags": 1, "confidence": 1}
    return list(predictions.find(query, projection).sort("confidence", -1).limit(limit))


def top_categories(predictions, region: str, n: int = 10) -> list:
    """Aggregation: which categories have the most mismatches? (useful for choosing --category)"""
    pipeline = [
        {"$match": {"region": region, "mismatch": True}},
        {"$unwind": "$categories"},
        {"$group": {"_id": "$categories", "mismatches": {"$sum": 1}}},
        {"$sort": {"mismatches": -1}},
        {"$limit": n},
    ]
    return list(predictions.aggregate(pipeline))


def main_query2(db, region: str, category: str):
    predictions = db["allergen_predictions"]
    results = query2_category_mismatches(predictions, region, category)
    print(f"\nQuery 2 on allergen_predictions: '{category}' products ({region}) whose tags miss an allergen\n")
    for doc in results:
        print(f"- {doc['_id']} | {doc.get('product_name') or '(no name)'}")
        print(f"    tags: {doc['tags']}   missing: {doc['missing_from_tags']}   confidence: {doc['confidence']}")
    print(f"\n{len(results)} product(s) found. Categories with most mismatches:")
    for row in top_categories(predictions, region):
        print(f"  {row['_id']:<40}{row['mismatches']:>5}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", choices=["us", "uk_ie"], default="us")
    parser.add_argument("--query", type=int, choices=[1, 2], default=1)
    parser.add_argument("--category", default="en:snacks")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.query == 2:
        return main_query2(get_db(), args.region, args.category)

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
