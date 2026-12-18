"""AI-assisted labelling: a vision AI reads each ingredient PHOTO and suggests allergens; a person confirms.

  python -m src.ai_prelabel                 suggest labels for every product in label_sample
  python -m src.ai_prelabel --limit 5       try 5 first

Why this is still a fair test:
  - The AI reads the photo of the pack, NOT the typed Open Food Facts text that we are auditing.
  - The AI used here (Google Gemini) is a different model from the one we evaluate (GLiNER).
  - A person checks every suggestion against the photo before it is saved; the app records whether
    the suggestion was accepted unchanged or corrected, so we can report how often the AI was wrong.
This method ("model-assisted annotation") must be declared in the report and the AI usage log.

Needs a free Gemini API key from https://aistudio.google.com/apikey in .env as GEMINI_API_KEY=...
"""
import argparse
import base64
import json
import logging
import os
import re
import time

import requests

from src.allergens import RULE_SETS
from src.config import OFF_USER_AGENT
from src.db import get_db

log = logging.getLogger(__name__)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
OFF_PRODUCT_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"

PROMPT = """You are reading a photo of a food product's packaging.
Find the INGREDIENTS list in the photo and report which of these allergens are present in it:
{allergens}

Rules:
- Use only what is printed in the ingredient list in the photo. Do not guess from the product name.
- "May contain" / "made in a factory that handles" statements go in "may_contain", not "allergens".
- If the ingredient list is not visible or not readable, set "readable" to false.
- Use exactly the allergen names given above.
Reply with JSON only, like:
{{"readable": true, "allergens": ["milk"], "may_contain": ["peanuts"], "ingredients_seen": "first few words"}}"""


def parse_reply(text: str, region: str) -> dict:
    """Pull the JSON out of the model's reply and keep only valid allergen names for this region."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        raise ValueError("No JSON in the AI reply")
    data = json.loads(match.group(0))
    valid = set(RULE_SETS[region])
    return {
        "readable": bool(data.get("readable", False)),
        "allergens": sorted(set(data.get("allergens") or []) & valid),
        "may_contain": sorted(set(data.get("may_contain") or []) & valid),
        "ingredients_seen": str(data.get("ingredients_seen", ""))[:200],
    }


def ingredient_photo(code: str, session) -> bytes | None:
    """Download the ingredients photo of one product from Open Food Facts (None if there is none)."""
    r = session.get(OFF_PRODUCT_URL.format(code=code), params={"fields": "image_ingredients_url"},
                    headers={"User-Agent": OFF_USER_AGENT}, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    url = (r.json().get("product") or {}).get("image_ingredients_url")
    if not url:
        return None
    img = session.get(url, headers={"User-Agent": OFF_USER_AGENT}, timeout=60)
    img.raise_for_status()
    return img.content


def ask_gemini(image: bytes, region: str, api_key: str, session, model: str = DEFAULT_MODEL) -> dict:
    body = {
        "contents": [{"parts": [
            {"text": PROMPT.format(allergens=", ".join(sorted(RULE_SETS[region])))},
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image).decode()}},
        ]}],
        "generationConfig": {"temperature": 0, "response_mime_type": "application/json"},
    }
    r = session.post(GEMINI_URL.format(model=model), params={"key": api_key}, json=body, timeout=120)
    r.raise_for_status()
    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    return parse_reply(text, region)


def with_retries(fn, what: str, tries: int = 6):
    """Rate limits (429) and network errors: wait and try again instead of giving up."""
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except (requests.RequestException, KeyError, ValueError) as err:
            if attempt == tries:
                raise
            log.warning("%s failed (%s); waiting 30 s and retrying (%s/%s)", what, err, attempt, tries)
            time.sleep(30)


def prelabel(db, api_key: str, limit: int = 0, session=None, pause: float = 4.0, model: str = DEFAULT_MODEL) -> dict:
    session = session or requests.Session()
    todo = list(db["label_sample"].find({"ai_suggestion": {"$exists": False}}).sort([("region", -1), ("order", 1)]))
    if limit:
        todo = todo[:limit]
    counts = {"done": 0, "no_photo": 0, "unreadable": 0}
    for item in todo:
        pred = db["allergen_predictions"].find_one({"_id": item["_id"]}, {"barcode_raw": 1})
        code = pred.get("barcode_raw") or item["barcode"]
        image = with_retries(lambda: ingredient_photo(code, session), f"photo {code}")
        if image is None:
            suggestion = {"readable": False, "allergens": [], "may_contain": [], "ingredients_seen": ""}
            counts["no_photo"] += 1
        else:
            suggestion = with_retries(lambda: ask_gemini(image, item["region"], api_key, session, model),
                                      f"Gemini {code}")
        suggestion["model"] = model
        counts["unreadable"] += not suggestion["readable"]
        db["label_sample"].update_one({"_id": item["_id"]}, {"$set": {"ai_suggestion": suggestion}})
        counts["done"] += 1
        if counts["done"] % 10 == 0:
            log.info("%s of %s products have an AI suggestion", counts["done"], len(todo))
        time.sleep(pause)  # free Gemini tier allows ~10-15 requests a minute
    return counts


def main():
    p = argparse.ArgumentParser(description="AI-suggested labels from ingredient photos (a person confirms)")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--model", default=DEFAULT_MODEL)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise SystemExit("Add GEMINI_API_KEY=... to your .env file (free key: https://aistudio.google.com/apikey)")
    db = get_db()
    if db["label_sample"].count_documents({}) == 0:
        raise SystemExit("No labelling sample yet. Run: python -m src.labelling --sample ... --require-photo")
    print("Done:", prelabel(db, key, a.limit, model=a.model))


if __name__ == "__main__":
    main()
