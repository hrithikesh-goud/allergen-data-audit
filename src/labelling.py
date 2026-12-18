"""Stage 6a - The hand-labelled test set (ground truth).

  python -m src.labelling --sample --per-region 150 --overlap 25 --labellers Hrithikesh Durga Shain
  python -m src.labelling --export data/labels/labels.csv     (save labels to a file for the code archive)
  python -m src.labelling --import data/labels/labels.csv     (load them into a fresh database)

Labels are made in the Streamlit app (Labelling page) by looking at the PHOTO of the ingredient
list, not the typed text - the typed text is what we are testing, so it cannot be the answer key.
"""
import argparse
import csv
import logging
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from src.allergens import RULE_SETS
from src.db import get_db

log = logging.getLogger(__name__)
SEED = 42  # fixed seed: anyone re-running the sample gets exactly the same products


PHOTO_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"


def has_ingredient_photo(db, prediction_id: str, session=None, pause: float = 2.0, max_waits: int = 10) -> bool:
    """Ask Open Food Facts whether this product has a photo of its ingredient list.
    Many US products were imported from USDA by Open Food Facts itself and have typed text but no photo.
    Typed text cannot be the answer key (it is what we are testing), so those products cannot be labelled.

    Answers are saved in the 'photo_checks' collection, so a stopped run carries on where it left off.
    A 429 (too many requests) or a network error is NOT treated as "no photo": we wait and ask again,
    otherwise products would be wrongly skipped."""
    import requests
    from src.config import OFF_USER_AGENT

    cached = db["photo_checks"].find_one({"_id": prediction_id})
    if cached is not None:
        return cached["has_photo"]
    pred = db["allergen_predictions"].find_one({"_id": prediction_id}, {"barcode_raw": 1, "barcode": 1})
    code = pred.get("barcode_raw") or pred["barcode"]
    session = session or requests.Session()
    waits = 0
    while True:
        try:
            r = session.get(PHOTO_URL.format(code=code), params={"fields": "image_ingredients_url"},
                            headers={"User-Agent": OFF_USER_AGENT}, timeout=60)
            if r.status_code == 404:
                has_photo = False
                break
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            has_photo = bool((r.json().get("product") or {}).get("image_ingredients_url"))
            break
        except (requests.RequestException, ValueError) as err:
            waits += 1
            if waits > max_waits:
                raise RuntimeError("Open Food Facts is not answering. Wait 15 minutes and run the same command "
                                   "again; products already checked are remembered.") from err
            log.warning("Photo check for %s failed (%s). Waiting 60 s, then trying again...", code, err)
            time.sleep(60)
    db["photo_checks"].replace_one({"_id": prediction_id}, {"_id": prediction_id, "has_photo": has_photo},
                                   upsert=True)
    time.sleep(pause)  # stay under the Open Food Facts rate limit
    return has_photo


def create_sample(db, per_region: int, overlap: int, labellers: list, seed: int = SEED,
                  require_photo: bool = False, photo_check=None) -> dict:
    """Pick a random, reproducible set of products to label in each region.

    The first `overlap` products in each region are labelled by EVERY labeller (to measure agreement
    with Cohen's kappa). The rest are shared out in turn, so the work is split fairly.
    With require_photo, products are taken in the same random order but only kept if Open Food Facts
    has an ingredients photo for them; how many were checked and skipped is reported.
    """
    if db["labels"].count_documents({}):
        raise RuntimeError("Labels already exist. Changing the sample now would orphan them. "
                           "Delete the 'labels' collection first if you really want a new sample.")
    out = db["label_sample"]
    out.delete_many({})
    counts = {}
    for region in ("us", "uk_ie"):
        ids = sorted(d["_id"] for d in db["allergen_predictions"].find({"region": region}, {"_id": 1}))
        rng = random.Random(f"{seed}-{region}")
        order = rng.sample(ids, len(ids))                      # the whole list, shuffled reproducibly
        if require_photo:
            check = photo_check or (lambda pid: has_ingredient_photo(db, pid))
            chosen, checked = [], 0
            for pid in order:
                if len(chosen) >= per_region:
                    break
                checked += 1
                if check(pid):
                    chosen.append(pid)
                if checked % 10 == 0:
                    log.info("%s: checked %s products, %s have an ingredients photo", region, checked, len(chosen))
            counts[f"{region}_checked"] = checked
        else:
            chosen = order[:per_region]
        docs = []
        for i, pid in enumerate(chosen):
            shared = i < overlap
            docs.append({"_id": pid, "region": region, "barcode": pid.split(":", 1)[1], "order": i,
                         "overlap": shared,
                         "assigned_to": list(labellers) if shared else [labellers[(i - overlap) % len(labellers)]]})
        if docs:
            out.insert_many(docs)
        counts[region] = len(docs)
    return counts


def assign_by_dataset(db, us_owner: str = "Hrithikesh", usda_owner: str = "Durga",
                      uk_owner: str = "Shain") -> dict:
    """Share the labelling out by who owns which dataset:
      - US products that also exist in USDA (matched by barcode) -> the USDA owner
      - all other US products                                     -> the Open Food Facts US owner
      - UK/Ireland products                                       -> the UK owner
    Shared (overlap) products get two people, so agreement (Cohen's kappa) can be measured:
      US shared -> US owner + USDA owner;  UK shared -> UK owner + US owner.
    Only the assignment changes; labels already saved are kept."""
    matched = {m["_id"] for m in db["matched_products"].find({}, {"_id": 1})}
    counts = {}
    for item in db["label_sample"].find({}):
        if item["region"] == "uk_ie":
            people = [uk_owner, us_owner] if item["overlap"] else [uk_owner]
        elif item["overlap"]:
            people = [us_owner, usda_owner]
        else:
            people = [usda_owner] if item["barcode"] in matched else [us_owner]
        db["label_sample"].update_one({"_id": item["_id"]}, {"$set": {"assigned_to": people}})
        for person in people:
            counts[person] = counts.get(person, 0) + 1
    return counts


def save_label(db, labeller: str, prediction_id: str, allergens: list, may_contain: list,
               unreadable: bool = False, note: str = "", ai_suggestion: dict | None = None) -> dict:
    """Save one person's answer for one product. Saving again overwrites (fixing a mistake is allowed)."""
    labeller = (labeller or "").strip()
    if not labeller:
        raise ValueError("Choose your name before labelling.")
    region = prediction_id.split(":", 1)[0]
    valid = set(RULE_SETS[region])
    bad = (set(allergens) | set(may_contain)) - valid
    if bad:
        raise ValueError(f"Not allergens under the {region} rules: {sorted(bad)}")
    doc = {"_id": f"{labeller}|{prediction_id}", "labeller": labeller, "prediction_id": prediction_id,
           "region": region, "allergens": sorted(allergens), "may_contain": sorted(may_contain),
           "unreadable": bool(unreadable), "note": note, "labelled_at": datetime.now(timezone.utc)}
    if ai_suggestion is not None:  # AI-assisted: record what the AI said and whether the person changed it
        doc["ai_assisted"] = True
        doc["ai_allergens"] = sorted(ai_suggestion.get("allergens", []))
        doc["ai_changed"] = (sorted(allergens) != doc["ai_allergens"]
                             or bool(unreadable) != (not ai_suggestion.get("readable", True)))
    db["labels"].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    return doc


AI_LABELLER = "Gemini (auto)"


def auto_accept_ai(db, labeller: str = AI_LABELLER) -> dict:
    """Save every AI suggestion as a label under the name 'Gemini (auto)', WITHOUT a person checking it.
    These are AI reference labels, not human labels: the evaluation reports how many labels came from
    the AI only, and products a person also labelled always use the person's answer."""
    counts = {"saved": 0, "no_suggestion": 0}
    for item in db["label_sample"].find({}):
        ai = item.get("ai_suggestion")
        if not ai:
            counts["no_suggestion"] += 1
            continue
        save_label(db, labeller, item["_id"], ai.get("allergens", []), ai.get("may_contain", []),
                   unreadable=not ai.get("readable", False), note=f"auto from {ai.get('model', 'AI')}")
        counts["saved"] += 1
    return counts


def spot_check_ids(db, n: int = 30, seed: int = SEED) -> list:
    """A random, reproducible set of products for a person to check by hand, to measure the AI's accuracy."""
    ids = sorted(d["_id"] for d in db["label_sample"].find({}, {"_id": 1}))
    return random.Random(f"{seed}-spot").sample(ids, min(n, len(ids)))


def queue_for(db, labeller: str, region: str, everything: bool = False, spot_check: bool = False) -> list:
    """The products this person still has to label, in sample order."""
    query = {"region": region} if everything else {"region": region, "assigned_to": labeller}
    if spot_check:
        query = {"region": region, "_id": {"$in": spot_check_ids(db)}}
    done = {d["prediction_id"] for d in db["labels"].find({"labeller": labeller}, {"prediction_id": 1})}
    return [d for d in db["label_sample"].find(query).sort("order", 1) if d["_id"] not in done]


def export_labels(db, path: str) -> int:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    rows = list(db["labels"].find({}).sort("_id", 1))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["labeller", "prediction_id", "allergens", "may_contain", "unreadable", "note"])
        for r in rows:
            w.writerow([r["labeller"], r["prediction_id"], ";".join(r["allergens"]), ";".join(r["may_contain"]),
                        int(r["unreadable"]), r.get("note", "")])
    return len(rows)


def import_labels(db, path: str) -> int:
    n = 0
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            split = lambda s: [x for x in (s or "").split(";") if x]  # noqa: E731
            save_label(db, row["labeller"], row["prediction_id"], split(row["allergens"]),
                       split(row["may_contain"]), row["unreadable"] == "1", row.get("note", ""))
            n += 1
    return n


def main():
    p = argparse.ArgumentParser(description="Hand-labelled test set")
    p.add_argument("--sample", action="store_true")
    p.add_argument("--per-region", type=int, default=150)
    p.add_argument("--overlap", type=int, default=25)
    p.add_argument("--labellers", nargs="+", default=["Hrithikesh"])
    p.add_argument("--require-photo", action="store_true",
                   help="only sample products that have an ingredients photo on Open Food Facts")
    p.add_argument("--assign-by-dataset", action="store_true",
                   help="share the sample out by dataset owner (US / USDA-matched / UK)")
    p.add_argument("--auto-accept-ai", action="store_true",
                   help="save every AI suggestion as a label under 'Gemini (auto)' (no human check)")
    p.add_argument("--export", metavar="CSV")
    p.add_argument("--import", dest="import_", metavar="CSV")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db = get_db()
    if a.sample:
        print("Sample created:", create_sample(db, a.per_region, a.overlap, a.labellers,
                                                  require_photo=a.require_photo))
    if a.auto_accept_ai:
        print("AI labels saved:", auto_accept_ai(db))
    if a.assign_by_dataset:
        print("Products to label per person:", assign_by_dataset(db))
    if a.export:
        print(f"{export_labels(db, a.export)} labels written to {a.export}")
    if a.import_:
        print(f"{import_labels(db, a.import_)} labels loaded from {a.import_}")


if __name__ == "__main__":
    main()
