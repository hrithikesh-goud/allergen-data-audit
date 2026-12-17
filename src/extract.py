"""Stage 4 - The AI component: find allergens in ingredient text and compare them with the tags.

Run:
  python -m src.extract --dataset us        clean_off_us -> allergen_predictions (plus USDA text for matches)
  python -m src.extract --dataset uk_ie     clean_off_uk -> allergen_predictions
  python -m src.extract --dataset us --limit 50     quick test on 50 products

Three methods are saved side by side for every product, so they can be compared fairly:
  1. tags     - the allergen tags already in Open Food Facts (what we are auditing)
  2. keyword  - a simple keyword list (baseline)
  3. gliner   - a pretrained zero-shot NER model (the AI method)
"""
import argparse
import logging
import re
import time
from datetime import datetime, timezone

from src.allergens import GLINER_DECOY_LABELS, GLINER_LABELS, KEYWORDS, concepts_for, to_rule_names
from src.db import get_db

log = logging.getLogger(__name__)

DEFAULT_MODEL = "urchade/gliner_small-v2.1"  # Apache-2.0 licence, ~170M parameters, runs on a laptop CPU
DEFAULT_THRESHOLD = 0.5   # a span counts as an allergen when the model is at least 50% confident
STORE_THRESHOLD = 0.3     # we also STORE weaker spans, so evaluation can try other thresholds without re-running
CLEAN_COLLECTIONS = {"us": "clean_off_us", "uk_ie": "clean_off_uk"}


# ---------------------------------------------------------------------------
# Method 2: keyword baseline
# ---------------------------------------------------------------------------

def _keyword_pattern(words: list) -> re.Pattern:
    # \b = word boundary, so "nuts" does not match inside "peanuts" or "nutmeg";
    # (?:e?s)? allows a plural: almond/almonds, anchovy... (irregular plurals are listed separately)
    alternatives = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"\b(?:{alternatives})(?:e?s)?\b", re.IGNORECASE)


KEYWORD_PATTERNS = {concept: _keyword_pattern(words) for concept, words in KEYWORDS.items()}


def keyword_extract(text: str, dataset: str) -> dict:
    """Return {concept: [matched words]} for every allergen concept whose keyword appears in the text."""
    found = {}
    for concept in concepts_for(dataset):
        hits = KEYWORD_PATTERNS[concept].findall(text or "")
        if hits:
            found[concept] = sorted({h.lower() for h in hits})
    return found


# ---------------------------------------------------------------------------
# Method 3: GLiNER (zero-shot NER)
# ---------------------------------------------------------------------------

def load_model(name: str = DEFAULT_MODEL):
    """Download (first time only, ~600 MB) and load the GLiNER model. Imported here so tests don't need it."""
    try:
        from gliner import GLiNER
    except ImportError as err:
        raise RuntimeError("GLiNER is not installed. Run: pip install -r requirements.txt") from err
    log.info("Loading GLiNER model %s (the first run downloads it)...", name)
    return GLiNER.from_pretrained(name)


def chunk_text(text: str, max_words: int = 150) -> list:
    """GLiNER reads at most ~384 tokens at once, and long ingredient lists can be longer.
    Split at commas into chunks of at most max_words words, never cutting an ingredient in half."""
    chunks, current, count = [], [], 0
    for part in re.split(r"(?<=,)\s*", text or ""):
        n = len(part.split())
        if current and count + n > max_words:
            chunks.append(" ".join(current))
            current, count = [], 0
        current.append(part)
        count += n
    if current:
        chunks.append(" ".join(current))
    return [c for c in chunks if c.strip()]


class GlinerExtractor:
    """Wraps the model: ingredient text in, allergen concepts with confidence scores out."""

    def __init__(self, model, dataset: str, threshold: float = DEFAULT_THRESHOLD, model_name: str = DEFAULT_MODEL):
        self.model, self.dataset, self.threshold, self.model_name = model, dataset, threshold, model_name
        self.concepts = concepts_for(dataset)
        self.label_to_concept = {GLINER_LABELS[c]: c for c in self.concepts}
        self.labels = list(self.label_to_concept) + GLINER_DECOY_LABELS

    def extract(self, text: str) -> dict:
        spans = []
        for chunk in chunk_text(text):
            for ent in self.model.predict_entities(chunk, self.labels, threshold=STORE_THRESHOLD):
                concept = self.label_to_concept.get(ent["label"])  # None for decoy labels
                spans.append({"text": ent["text"], "label": ent["label"], "concept": concept,
                              "score": round(float(ent["score"]), 4)})
        # One confidence per allergen = the strongest span found for it
        scores = {}
        for s in spans:
            if s["concept"]:
                scores[s["concept"]] = max(scores.get(s["concept"], 0.0), s["score"])
        found = sorted(c for c, sc in scores.items() if sc >= self.threshold)
        return {"allergens": found, "scores": scores, "spans": spans}


# ---------------------------------------------------------------------------
# Putting the three methods together for one product
# ---------------------------------------------------------------------------

def build_prediction(product: dict, dataset: str, extractor: GlinerExtractor, usda_text: str | None = None) -> dict:
    text = product["ingredients"]
    g = extractor.extract(text)
    k = keyword_extract(text, dataset)
    tagged = set(product.get("listed_allergens", []))            # already in this rule set's names
    found_ai = set(to_rule_names(g["allergens"], dataset))
    found_kw = set(to_rule_names(k, dataset))

    doc = {
        "_id": f"{dataset}:{product['_id']}",   # region + barcode: the same product can be sold in US and UK
        "barcode": product["_id"],
        "barcode_raw": product.get("barcode_raw", product["_id"]),  # as printed, for the Open Food Facts link
        "region": dataset,
        "rules": product.get("rules"),
        "product_name": product.get("product_name", ""),
        "brand": product.get("brand", ""),
        "categories": product.get("categories", []),
        "ingredients": text,
        "tags": sorted(tagged),
        "keyword": {"allergens": sorted(found_kw), "matches": k},
        "gliner": {"allergens": sorted(found_ai), "concepts": g["allergens"], "scores": g["scores"],
                   "spans": g["spans"]},
        # The audit question: what did the AI find in the text that the tags do not list?
        "missing_from_tags": sorted(found_ai - tagged),
        "extra_in_tags": sorted(tagged - found_ai),
        "keyword_missing_from_tags": sorted(found_kw - tagged),
        "mismatch": bool(found_ai - tagged),
        "confidence": round(min((g["scores"][c] for c in g["allergens"]), default=1.0), 4),
        "model": extractor.model_name,
        "threshold": extractor.threshold,
        "predicted_at": datetime.now(timezone.utc),
    }
    if usda_text:  # independent manufacturer text for the same barcode (US only)
        u = extractor.extract(usda_text)
        doc["usda"] = {"ingredients": usda_text, "gliner": sorted(to_rule_names(u["allergens"], dataset)),
                       "keyword": sorted(to_rule_names(keyword_extract(usda_text, dataset), dataset))}
    return doc


def run_extraction(db, dataset: str, extractor: GlinerExtractor, limit: int = 0) -> dict:
    source = db[CLEAN_COLLECTIONS[dataset]]
    if source.count_documents({}) == 0:
        raise RuntimeError(f"{source.name} is empty. Run the cleaning for '{dataset}' first.")
    matched = {}
    if dataset == "us":
        matched = {m["_id"]: m["usda_ingredients"] for m in db["matched_products"].find({}, {"usda_ingredients": 1})}

    out = db["allergen_predictions"]
    counts = {"products": 0, "mismatch": 0, "with_usda": 0}
    start = time.time()
    cursor = source.find({}).sort("_id", 1)
    if limit:
        cursor = cursor.limit(limit)
    for product in cursor:
        doc = build_prediction(product, dataset, extractor, matched.get(product["_id"]))
        out.replace_one({"_id": doc["_id"]}, doc, upsert=True)   # re-running updates, never duplicates
        counts["products"] += 1
        counts["mismatch"] += doc["mismatch"]
        counts["with_usda"] += "usda" in doc
        if counts["products"] % 100 == 0:
            log.info("%s products done (%.0f s)", counts["products"], time.time() - start)
    counts["seconds"] = round(time.time() - start, 1)
    return counts


def main():
    parser = argparse.ArgumentParser(description="Run the allergen extractors on cleaned products")
    parser.add_argument("--dataset", choices=list(CLEAN_COLLECTIONS), required=True)
    parser.add_argument("--limit", type=int, default=0, help="only the first N products (0 = all)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = get_db()
    extractor = GlinerExtractor(load_model(args.model), args.dataset, args.threshold, args.model)
    c = run_extraction(db, args.dataset, extractor, args.limit)
    print(f"\n{c['products']} products processed in {c['seconds']} s; "
          f"{c['mismatch']} have an allergen in the text that the tags do not list; "
          f"{c['with_usda']} also checked against USDA text.")


if __name__ == "__main__":
    main()
