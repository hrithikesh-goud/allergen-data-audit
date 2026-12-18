"""Tests for Stage 3 (matching), 4 (extractor), 5 (app logic) and 6 (labelling and evaluation).

GLiNER is replaced by a FakeModel that behaves like it (same method, same output shape),
so the tests run in seconds with no 600 MB download and no internet.
"""
import re
from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from src import app_logic, evaluate, extract, labelling, match
from src.allergens import GLINER_LABELS, to_rule_names


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_db"]


class FakeModel:
    """Pretends to be GLiNER: finds fixed words and returns them as entities with a score."""
    WORDS = {
        GLINER_LABELS["milk"]: (["whey", "milk"], 0.9),
        GLINER_LABELS["tree_nuts"]: (["almonds"], 0.8),
        GLINER_LABELS["soy"]: (["soy lecithin"], 0.45),           # below the 0.5 threshold on purpose
        "plant-based milk alternative": (["coconut milk"], 0.95),  # decoy label
    }

    def __init__(self):
        self.calls = 0

    def predict_entities(self, text, labels, threshold=0.5):
        self.calls += 1
        out = []
        for label, (words, score) in self.WORDS.items():
            if label not in labels:
                continue
            for w in words:
                if re.search(rf"\b{w}\b", text) and score >= threshold:
                    if w == "milk" and "coconut milk" in text:
                        continue
                    out.append({"text": w, "label": label, "score": score, "start": 0, "end": 1})
        return out


# ---------------------------------------------------------------- Stage 3
def test_matching_joins_on_normalised_barcode_and_reports(db):
    db["clean_off_us"].insert_many([
        {"_id": "111", "ingredients": "sugar, milk powder", "product_name": "A", "listed_allergens": ["milk"]},
        {"_id": "222", "ingredients": "salt", "product_name": "B"},
    ])
    db["clean_usda"].insert_many([
        {"_id": "111", "ingredients": "sugar, milk powder, salt", "product_name": "A USDA", "fdc_id": 9},
        {"_id": "999", "ingredients": "water"},
    ])
    r = match.match_products(db)
    assert r["matched"] == 1 and r["off_us_clean"] == 2 and r["match_rate_of_off"] == 0.5
    m = db["matched_products"].find_one({"_id": "111"})
    assert m["fdc_id"] == 9 and 0 < m["text_similarity"] < 1
    match.match_products(db)  # re-running rebuilds, never duplicates
    assert db["matched_products"].count_documents({}) == 1


def test_matching_needs_both_datasets(db):
    with pytest.raises(RuntimeError, match="empty"):
        match.match_products(db)


# ---------------------------------------------------------------- Stage 4
def test_keyword_baseline_whole_words_only():
    found = extract.keyword_extract("peanuts, nutmeg, almond flour, whey", "us")
    assert set(found) == {"peanuts", "tree_nuts", "milk"}   # "nutmeg" is not a nut, "peanuts" not a tree nut
    assert found["tree_nuts"] == ["almond"]


def test_keyword_baseline_false_alarm_on_coconut_milk():
    # The baseline is naive on purpose: this is the weakness the AI should fix
    assert "milk" in extract.keyword_extract("coconut milk, water", "us")


def test_uk_rules_include_celery_but_us_rules_do_not():
    assert "celery" in extract.keyword_extract("water, celery, salt", "uk_ie")
    assert "celery" not in extract.keyword_extract("water, celery, salt", "us")


def test_rule_names_differ_by_region():
    assert to_rule_names(["egg", "soy"], "us") == ["egg", "soy"]
    assert to_rule_names(["egg", "soy"], "uk_ie") == ["eggs", "soybeans"]


def test_chunking_keeps_ingredients_whole():
    text = ", ".join(f"ingredient{i} word" for i in range(200))
    chunks = extract.chunk_text(text, max_words=50)
    assert len(chunks) > 1 and all(len(c.split()) <= 50 for c in chunks)
    assert " ".join(chunks).replace(" ", "") == text.replace(" ", "")


def test_gliner_extractor_threshold_and_decoy():
    ex = extract.GlinerExtractor(FakeModel(), "us")
    r = ex.extract("whey, almonds, soy lecithin, coconut milk")
    assert r["allergens"] == ["milk", "tree_nuts"]          # soy (0.45) is stored but below threshold
    assert r["scores"]["soy"] == 0.45
    assert any(s["concept"] is None for s in r["spans"])     # coconut milk went to the decoy label


def product(barcode="123", text="whey, almonds", tags=None, region="us"):
    return {"_id": barcode, "barcode_raw": "0" + barcode, "ingredients": text, "listed_allergens": tags or [],
            "product_name": "Test bar", "categories": ["en:snacks"], "rules": "US-9" if region == "us" else "UK/EU-14"}


def test_prediction_flags_allergen_missing_from_tags():
    ex = extract.GlinerExtractor(FakeModel(), "us")
    doc = extract.build_prediction(product(tags=["milk"]), "us", ex)
    assert doc["_id"] == "us:123" and doc["barcode_raw"] == "0123"
    assert doc["missing_from_tags"] == ["tree nuts"] and doc["mismatch"] is True
    assert doc["confidence"] == 0.8


def test_run_extraction_saves_every_product_once_with_usda(db):
    db["clean_off_us"].insert_many([product("1", tags=["milk", "tree nuts"]), product("2", text="water")])
    db["matched_products"].insert_one({"_id": "1", "usda_ingredients": "whey, almonds, soy lecithin"})
    ex = extract.GlinerExtractor(FakeModel(), "us")
    counts = extract.run_extraction(db, "us", ex)
    extract.run_extraction(db, "us", ex)  # second run updates instead of duplicating
    assert db["allergen_predictions"].count_documents({}) == 2
    assert counts["products"] == 2 and counts["mismatch"] == 0 and counts["with_usda"] == 1
    assert db["allergen_predictions"].find_one({"_id": "us:1"})["usda"]["gliner"] == ["milk", "tree nuts"]


def test_extraction_on_empty_collection_gives_clear_error(db):
    with pytest.raises(RuntimeError, match="cleaning"):
        extract.run_extraction(db, "uk_ie", extract.GlinerExtractor(FakeModel(), "uk_ie"))


def test_query2_finds_category_mismatches(db):
    from src.queries import query2_category_mismatches, top_categories
    ex = extract.GlinerExtractor(FakeModel(), "us")
    db["allergen_predictions"].insert_one(extract.build_prediction(product(), "us", ex))
    assert len(query2_category_mismatches(db["allergen_predictions"], "us", "en:snacks")) == 1
    assert query2_category_mismatches(db["allergen_predictions"], "us", "en:drinks") == []
    assert top_categories(db["allergen_predictions"], "us")[0] == {"_id": "en:snacks", "mismatches": 1}


# ---------------------------------------------------------------- Stage 5
@pytest.mark.parametrize("bad", ["", "   ", "abc123", "12", "123456789012345"])
def test_invalid_barcodes_are_rejected_before_any_query(bad):
    with pytest.raises(app_logic.InvalidBarcode):
        app_logic.validate_barcode(bad)


def test_lookup_finds_product_with_leading_zeros_and_is_fast(db):
    ex = extract.GlinerExtractor(FakeModel(), "us")
    db["allergen_predictions"].insert_one(extract.build_prediction(product("49000006346"), "us", ex))
    found = app_logic.lookup(db, "0049000006346")
    assert len(found["results"]) == 1 and found["seconds"] < 2


def test_name_search_needs_three_letters(db):
    with pytest.raises(ValueError):
        app_logic.search_by_name(db, "ab")


def test_product_images_survives_api_failure():
    class Broken:
        def get(self, *a, **k):
            import requests
            raise requests.ConnectionError("offline")
    import src.http_utils as h
    original = h.time.sleep
    h.time.sleep = lambda s: None
    try:
        assert app_logic.product_images("123", session=Broken()) == {}
    finally:
        h.time.sleep = original


# ---------------------------------------------------------------- Stage 6
def seed_predictions(db, n=10):
    ex = extract.GlinerExtractor(FakeModel(), "us")
    for i in range(n):
        db["allergen_predictions"].insert_one(extract.build_prediction(product(str(100 + i), text="whey, almonds, soy lecithin"), "us", ex))


def test_sample_is_reproducible_and_overlap_goes_to_everyone(db):
    seed_predictions(db)
    labelling.create_sample(db, per_region=6, overlap=2, labellers=["A", "B"])
    first = [d["_id"] for d in db["label_sample"].find().sort("order", 1)]
    labelling.create_sample(db, per_region=6, overlap=2, labellers=["A", "B"])
    assert first == [d["_id"] for d in db["label_sample"].find().sort("order", 1)]
    docs = list(db["label_sample"].find().sort("order", 1))
    assert docs[0]["assigned_to"] == ["A", "B"] and docs[2]["assigned_to"] == ["A"] and docs[3]["assigned_to"] == ["B"]
    assert len(labelling.queue_for(db, "A", "us")) == 4


def test_cannot_resample_once_labels_exist(db):
    seed_predictions(db)
    labelling.create_sample(db, 4, 0, ["A"])
    labelling.save_label(db, "A", "us:100", ["milk"], [])
    with pytest.raises(RuntimeError, match="orphan"):
        labelling.create_sample(db, 4, 0, ["A"])


def test_save_label_validates(db):
    with pytest.raises(ValueError, match="name"):
        labelling.save_label(db, "", "us:1", [], [])
    with pytest.raises(ValueError, match="Not allergens"):
        labelling.save_label(db, "A", "us:1", ["celery"], [])   # celery is not a US allergen


def test_labels_export_import_round_trip(db, tmp_path):
    labelling.save_label(db, "A", "us:1", ["milk", "egg"], ["peanuts"], note="blurry")
    path = tmp_path / "labels.csv"
    assert labelling.export_labels(db, str(path)) == 1
    fresh = mongomock.MongoClient()["other"]
    labelling.import_labels(fresh, str(path))
    lab = fresh["labels"].find_one({})
    assert lab["allergens"] == ["egg", "milk"] and lab["may_contain"] == ["peanuts"]


def test_prf_and_kappa_maths():
    assert evaluate.prf(8, 2, 2) == {"tp": 8, "fp": 2, "fn": 2, "precision": 0.8, "recall": 0.8, "f1": 0.8}
    assert evaluate.prf(0, 0, 0)["recall"] is None
    assert evaluate.cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0]) == 1.0
    # textbook example: 20 items, observed agreement 0.7, chance 0.5 -> kappa 0.4
    a = [1] * 10 + [0] * 10
    b = [1] * 7 + [0] * 3 + [1] * 3 + [0] * 7
    assert evaluate.cohen_kappa(a, b) == 0.4


def test_score_method_counts_misses():
    gold = {"p1": {"milk", "egg"}, "p2": set()}
    pred = {"p1": {"milk"}, "p2": {"egg"}}
    s = evaluate.score_method(gold, pred, ["egg", "milk"])
    assert s["per_allergen"]["egg"] == {"tp": 0, "fp": 1, "fn": 1, "precision": 0.0, "recall": 0.0, "f1": None,
                                        "support": 1}
    assert s["micro"]["recall"] == 0.5


def test_gold_prefers_adjudicated_and_drops_unreadable():
    t = datetime.now(timezone.utc)
    labels = [
        {"prediction_id": "us:1", "labeller": "A", "allergens": ["milk"], "unreadable": False, "labelled_at": t},
        {"prediction_id": "us:1", "labeller": "adjudicated", "allergens": ["milk", "egg"], "unreadable": False,
         "labelled_at": t + timedelta(1)},
        {"prediction_id": "us:2", "labeller": "A", "allergens": [], "unreadable": True, "labelled_at": t},
    ]
    assert evaluate.gold_labels(labels) == {"us:1": {"milk", "egg"}}


def test_full_evaluation_end_to_end(db):
    seed_predictions(db, 4)   # FakeModel finds milk + tree nuts; tags are empty
    labelling.save_label(db, "A", "us:100", ["milk", "tree nuts"], [])
    labelling.save_label(db, "B", "us:100", ["milk"], [])
    labelling.save_label(db, "A", "us:101", ["milk", "tree nuts", "soy"], [])
    res = evaluate.evaluate(db)
    us = res["labelled"]["us"]
    assert us["methods"]["tags"]["micro"]["recall"] == 0.0            # tags list nothing
    assert us["methods"]["gliner"]["micro"]["recall"] == pytest.approx(0.8)   # misses soy (0.45)
    assert us["threshold_sweep"]["0.4"]["recall"] > us["threshold_sweep"]["0.5"]["recall"]
    assert us["tags_miss_rate"]["products_where_tags_miss_one"] == 2
    assert res["agreement"]["A vs B"]["shared_products"] == 1
    assert res["population"]["us"]["gliner_mismatch_rate"] == 1.0
    assert "Recall" in evaluate.write_markdown(res)


def test_evaluation_without_predictions_gives_clear_error(db):
    with pytest.raises(RuntimeError, match="extract"):
        evaluate.evaluate(db)


def test_sample_export_and_load_round_trip(db, tmp_path):
    from src import sample_data
    db["raw_off_us"].insert_many([{"_id": str(i), "raw": {"ingredients_text": "milk"}} for i in range(5)])
    assert sample_data.export_sample(db, 3, tmp_path)["raw_off_us"] == 3
    fresh = mongomock.MongoClient()["fresh"]
    sample_data.load_sample(fresh, tmp_path)
    sample_data.load_sample(fresh, tmp_path)   # loading twice does not duplicate
    assert fresh["raw_off_us"].count_documents({}) == 3


def test_assign_by_dataset_owner(db):
    seed_predictions(db, 6)
    ex = extract.GlinerExtractor(FakeModel(), "uk_ie")
    for i in range(4):
        db["allergen_predictions"].insert_one(extract.build_prediction(product(str(900 + i), region="uk_ie"), "uk_ie", ex))
    labelling.create_sample(db, per_region=6, overlap=1, labellers=["Hrithikesh"])
    us_items = list(db["label_sample"].find({"region": "us", "overlap": False}))
    db["matched_products"].insert_one({"_id": us_items[0]["barcode"]})       # one US product is in USDA
    counts = labelling.assign_by_dataset(db)
    assert db["label_sample"].find_one({"_id": us_items[0]["_id"]})["assigned_to"] == ["Durga"]
    shared_us = db["label_sample"].find_one({"region": "us", "overlap": True})
    shared_uk = db["label_sample"].find_one({"region": "uk_ie", "overlap": True})
    assert shared_us["assigned_to"] == ["Hrithikesh", "Durga"] and shared_uk["assigned_to"] == ["Shain", "Hrithikesh"]
    assert counts["Shain"] == 4 and counts["Durga"] == 2 and counts["Hrithikesh"] == 6


def test_sample_can_require_an_ingredient_photo(db):
    seed_predictions(db, 10)
    with_photo = {"us:101", "us:104", "us:107", "us:109"}
    counts = labelling.create_sample(db, per_region=3, overlap=1, labellers=["A"], require_photo=True,
                                     photo_check=lambda pid: pid in with_photo)
    chosen = {d["_id"] for d in db["label_sample"].find({"region": "us"})}
    assert len(chosen) == 3 and chosen <= with_photo
    assert counts["us"] == 3 and counts["us_checked"] >= 3


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code, self.payload = status, payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.payload


def test_photo_check_waits_on_429_caches_and_never_guesses(db, monkeypatch):
    seed_predictions(db, 2)
    monkeypatch.setattr(labelling.time, "sleep", lambda s: None)

    class Session:
        def __init__(self):
            self.calls = 0

        def get(self, url, params, headers, timeout):
            self.calls += 1
            if self.calls == 1:
                return _Resp(429)                       # rate limited: must retry, not answer "no photo"
            return _Resp(200, {"product": {"image_ingredients_url": "http://img"}})

    s = Session()
    assert labelling.has_ingredient_photo(db, "us:100", session=s) is True
    assert s.calls == 2
    assert labelling.has_ingredient_photo(db, "us:100", session=s) is True   # cached, no new request
    assert s.calls == 2


def test_photo_check_404_means_no_photo(db, monkeypatch):
    seed_predictions(db, 1)
    monkeypatch.setattr(labelling.time, "sleep", lambda s: None)

    class S:
        def get(self, *a, **k):
            return _Resp(404)

    assert labelling.has_ingredient_photo(db, "us:100", session=S()) is False


def test_ai_reply_parsing_keeps_only_valid_allergens():
    from src.ai_prelabel import parse_reply
    r = parse_reply('```json\n{"readable": true, "allergens": ["milk", "celery", "soy"], '
                    '"may_contain": ["peanuts"], "ingredients_seen": "sugar, milk"}\n```', "us")
    assert r["allergens"] == ["milk", "soy"] and r["may_contain"] == ["peanuts"]   # celery is not a US allergen


def test_ai_prelabel_stores_suggestions(db, monkeypatch):
    from src import ai_prelabel
    seed_predictions(db, 3)
    labelling.create_sample(db, 2, 0, ["A"])
    monkeypatch.setattr(ai_prelabel.time, "sleep", lambda s: None)
    monkeypatch.setattr(ai_prelabel, "ingredient_photo", lambda code, session: b"jpg")
    monkeypatch.setattr(ai_prelabel, "ask_gemini", lambda img, region, key, session, model: {
        "readable": True, "allergens": ["milk"], "may_contain": [], "ingredients_seen": "milk"})
    counts = ai_prelabel.prelabel(db, "key", session=object())
    assert counts["done"] == 2
    assert all(d["ai_suggestion"]["allergens"] == ["milk"] for d in db["label_sample"].find())


def test_label_records_whether_ai_suggestion_was_changed(db):
    ai = {"readable": True, "allergens": ["milk"]}
    kept = labelling.save_label(db, "A", "us:1", ["milk"], [], ai_suggestion=ai)
    fixed = labelling.save_label(db, "A", "us:2", ["milk", "egg"], [], ai_suggestion=ai)
    assert kept["ai_changed"] is False and fixed["ai_changed"] is True


def test_auto_accept_ai_and_human_beats_ai_in_gold(db):
    seed_predictions(db, 4)
    labelling.create_sample(db, 3, 0, ["A"])
    db["label_sample"].update_many({}, {"$set": {"ai_suggestion": {"readable": True, "allergens": ["milk"]}}})
    assert labelling.auto_accept_ai(db)["saved"] == 3
    one = db["label_sample"].find_one({})["_id"]
    labelling.save_label(db, "Hrithikesh", one, ["milk", "egg"], [])      # person checks one, later in time
    gold = evaluate.gold_labels(list(db["labels"].find({})))
    assert gold[one] == {"milk", "egg"}                                  # the person's answer wins
    src = evaluate.label_sources(list(db["labels"].find({})))
    assert src == {"human_labelled_products": 1, "ai_only_products": 2}
    assert len(labelling.spot_check_ids(db, n=2)) == 2
