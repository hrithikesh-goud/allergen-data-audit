"""Tests for Stage 1 (all three datasets). They use mongomock (a fake in-memory MongoDB)
and fake APIs, so they run without Docker or internet."""
from datetime import datetime, timezone

import mongomock
import pytest
import requests

from src import ingest_off, ingest_usda
from src.allergens import UK_EU_ALLERGENS, UK_EU_ONLY, US_ALLERGENS
from src.db import DatabaseUnavailableError, get_db
from src.http_utils import ApiError, get_json
from src.queries import query1_milk_not_tagged

NOW = datetime.now(timezone.utc)


@pytest.fixture
def collection():
    return mongomock.MongoClient()["test_db"]["raw"]


class FakeResponse:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class FakeOffSession:
    """Pretends to be Open Food Facts: {country: [page1, page2, ...]}."""

    def __init__(self, pages_by_country):
        self.pages = pages_by_country

    def get(self, url, params, headers, timeout):
        pages = self.pages.get(params["countries_tags_en"], [])
        page = params["page"]
        return FakeResponse({"products": pages[page - 1] if page <= len(pages) else []})


class FakeUsdaSession:
    """Pretends to be USDA: {query: [page1, ...]} (USDA pages start at 1 here)."""

    def __init__(self, pages_by_query):
        self.pages = pages_by_query

    def get(self, url, params, headers, timeout):
        pages = self.pages.get(params["query"], [])
        page = params["pageNumber"]
        return FakeResponse({"foods": pages[page - 1] if page <= len(pages) else []})


class BrokenSession:
    def get(self, *args, **kwargs):
        raise requests.Timeout("simulated timeout")


# ---------- Shared ----------

def test_api_failure_raises_clear_error(monkeypatch):
    monkeypatch.setattr("src.http_utils.time.sleep", lambda s: None)  # don't wait in tests
    with pytest.raises(ApiError):
        get_json("https://example.org", {}, session=BrokenSession(), retries=2)


def test_database_down_gives_clear_error():
    with pytest.raises(DatabaseUnavailableError):
        get_db("mongodb://localhost:1", "x")  # nothing listens on port 1


def test_allergen_lists():
    assert len(US_ALLERGENS) == 9
    assert len(UK_EU_ALLERGENS) == 14
    assert UK_EU_ONLY == ["celery", "lupin", "molluscs", "mustard", "sulphites"]


# ---------- Datasets 1 and 3: Open Food Facts ----------

def test_same_barcode_twice_is_stored_once(collection):
    product = {"code": "0001", "product_name": "Milk chocolate"}
    ingest_off.save_products(collection, [product], "us", NOW)
    ingest_off.save_products(collection, [product], "us", NOW)
    assert collection.count_documents({}) == 1


def test_products_without_barcode_are_skipped(collection):
    counts = ingest_off.save_products(collection, [{"product_name": "No code"}, {"code": "  "}], "us", NOW)
    assert counts["skipped_no_barcode"] == 2
    assert collection.count_documents({}) == 0


def test_off_stops_at_max_products(collection):
    pages = {"united-states": [[{"code": f"{i:04d}"} for i in range(100)],
                               [{"code": f"{i:04d}"} for i in range(100, 200)]]}
    totals = ingest_off.ingest(collection, "us", 150, session=FakeOffSession(pages), pause=0)
    assert totals["saved"] == 150 and collection.count_documents({}) == 150


def test_uk_ie_moves_to_ireland_when_uk_runs_out(collection):
    pages = {"united-kingdom": [[{"code": "uk1"}, {"code": "uk2"}]], "ireland": [[{"code": "ie1"}]]}
    totals = ingest_off.ingest(collection, "uk_ie", 10, session=FakeOffSession(pages), pause=0)
    assert totals["saved"] == 3
    assert collection.find_one({"_id": "ie1"})["region"] == "uk_ie"


# ---------- Dataset 2: USDA ----------

def test_usda_food_found_by_two_queries_is_stored_once(collection, monkeypatch):
    monkeypatch.setattr(ingest_usda, "USDA_QUERIES", ["snack", "cookie"])
    food = {"fdcId": 123, "description": "Choc chip cookie", "gtinUpc": "012345678905"}
    pages = {"snack": [[food]], "cookie": [[food, {"fdcId": 456}]]}
    totals = ingest_usda.ingest(collection, 10, session=FakeUsdaSession(pages), pause=0)
    assert totals["distinct_in_collection"] == 2


def test_usda_skips_foods_without_fdc_id(collection):
    counts = ingest_usda.save_foods(collection, [{"description": "no id"}], "snack", NOW)
    assert counts["skipped_invalid"] == 1 and collection.count_documents({}) == 0


def test_usda_stops_at_max_products(collection, monkeypatch):
    monkeypatch.setattr(ingest_usda, "USDA_QUERIES", ["snack"])
    pages = {"snack": [[{"fdcId": i} for i in range(200)], [{"fdcId": i} for i in range(200, 400)]]}
    totals = ingest_usda.ingest(collection, 200, session=FakeUsdaSession(pages), pause=0)
    assert totals["distinct_in_collection"] == 200


# ---------- Query 1 ----------

def test_query1_finds_untagged_milk(collection):
    ingest_off.save_products(collection, [
        {"code": "1", "ingredients_text": "Sugar, MILK powder", "allergens_tags": []},      # missed tag
        {"code": "2", "ingredients_text": "Sugar, milk", "allergens_tags": ["en:milk"]},   # tagged correctly
        {"code": "3", "ingredients_text": "Sugar, cocoa", "allergens_tags": []},          # no milk at all
    ], "us", NOW)
    assert [doc["_id"] for doc in query1_milk_not_tagged(collection)] == ["1"]


def test_off_falls_back_to_legacy_search_when_v2_fails(collection, monkeypatch):
    """If the v2 search API is down, the legacy endpoint is used instead of stopping."""
    import src.http_utils as h
    monkeypatch.setattr(h.time, "sleep", lambda s: None)

    class V2DownSession:
        def __init__(self):
            self.legacy_calls = 0

        def get(self, url, params, headers, timeout):
            if "search.pl" not in url:
                raise requests.ConnectionError("v2 overloaded")
            self.legacy_calls += 1
            page = [{"code": "1", "product_name": "A"}, {"code": "2", "product_name": "B"}]
            return FakeResponse({"products": page if params["page"] == 1 else []})

    session = V2DownSession()
    ingest_off.ingest(collection, "us", 10, session=session, pause=0)
    assert collection.count_documents({}) == 2 and session.legacy_calls >= 1


def test_off_resume_counts_products_already_saved(collection):
    collection.insert_one({"_id": "old"})
    session = FakeOffSession({"united-states": [[{"code": "1"}, {"code": "2"}, {"code": "3"}]]})
    ingest_off.ingest(collection, "us", 3, session=session, pause=0)
    assert collection.count_documents({}) == 3   # 1 already there + 2 new, never over the target


class FakeProductResponse:
    def __init__(self, status_code, payload=None):
        self.status_code, self.payload = status_code, payload or {}
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.payload


class FakeProductSession:
    """Pretends to be the Open Food Facts single-product API: only knows some barcodes."""

    def __init__(self, known):
        self.known, self.calls = known, []

    def get(self, url, params, headers, timeout):
        code = url.rsplit("/", 1)[1]
        self.calls.append(code)
        if code in self.known:
            return FakeProductResponse(200, {"status": 1, "code": code, "product": {"code": code, "product_name": "X"}})
        return FakeProductResponse(404, {"status": 0})


def test_off_code_trims_gtin14_to_13_digits():
    assert ingest_off.off_code("00012345678905") == "0012345678905"
    assert ingest_off.off_code("737628064502") == "737628064502"
    assert ingest_off.off_code(None) == ""


def test_ingest_by_barcode_saves_found_skips_missing_and_stops_at_target(collection):
    session = FakeProductSession({"111111111111", "333333333333", "444444444444"})
    barcodes = ["111111111111", "222222222222", "111111111111", "333333333333", "444444444444", None]
    totals = ingest_off.ingest_by_barcode(collection, barcodes, 2, session=session, pause=0)
    assert collection.count_documents({}) == 2                  # stopped at the target
    assert totals["found"] == 2 and totals["not_in_off"] == 1   # 404 = not in OFF, not an error
    assert session.calls.count("111111111111") == 1             # duplicate barcode looked up once
    assert "444444444444" not in session.calls


def test_ingest_by_barcode_does_not_refetch_stored_products(collection):
    collection.insert_one({"_id": "111111111111"})
    session = FakeProductSession({"111111111111"})
    totals = ingest_off.ingest_by_barcode(collection, ["111111111111"], 10, session=session, pause=0)
    assert totals["already_stored"] == 1 and session.calls == []


def test_all_search_services_down_gives_clear_error(monkeypatch):
    import src.http_utils as h
    monkeypatch.setattr(h.time, "sleep", lambda s: None)
    with pytest.raises(ApiError, match="from-usda-barcodes"):
        ingest_off.fetch_page("united-states", 1, session=BrokenSession())


def test_searchalicious_hits_are_read(monkeypatch):
    import src.http_utils as h
    monkeypatch.setattr(h.time, "sleep", lambda s: None)

    class OnlySearchalicious:
        def get(self, url, params, headers, timeout):
            if "search.openfoodfacts.org" in url:
                return FakeResponse({"hits": [{"code": "5000"}]})
            raise requests.ConnectionError("down")

    assert ingest_off.fetch_page("united-kingdom", 1, session=OnlySearchalicious()) == [{"code": "5000"}]


def test_rate_limit_429_waits_and_continues(monkeypatch):
    """429 = we were too fast: wait and carry on, don't count it as a failure."""
    import src.ingest_off as io
    waits = []
    monkeypatch.setattr(io.time, "sleep", lambda s: waits.append(s))

    class LimitedOnce:
        def __init__(self):
            self.n = 0

        def get(self, url, params, headers, timeout):
            self.n += 1
            if self.n <= 4:   # more 429s than `retries`, still succeeds
                r = FakeProductResponse(429)
                r.headers = {"Retry-After": "30"}
                return r
            return FakeProductResponse(200, {"status": 1, "code": "1", "product": {"code": "1"}})

    assert io.fetch_product("1", session=LimitedOnce(), retries=3)["code"] == "1"
    assert waits == [30, 30, 30, 30]


def test_endless_429_stops_with_clear_message(monkeypatch):
    import src.ingest_off as io
    monkeypatch.setattr(io.time, "sleep", lambda s: None)

    class AlwaysLimited:
        def get(self, url, params, headers, timeout):
            r = FakeProductResponse(429)
            r.headers = {}
            return r

    with pytest.raises(ApiError, match="15 minutes"):
        io.fetch_product("1", session=AlwaysLimited(), max_rate_limit_waits=3)


def test_search_page_is_retried_after_a_wait(monkeypatch):
    import src.ingest_off as io
    sleeps, calls = [], {"n": 0}
    monkeypatch.setattr(io.time, "sleep", lambda s: sleeps.append(s))

    def flaky(country, page, session=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ApiError("all down")
        return [{"code": "1"}]

    monkeypatch.setattr(io, "fetch_page", flaky)
    assert io.fetch_page_patiently("united-kingdom", 7) == [{"code": "1"}]
    assert sleeps == [120, 120]


def test_search_page_gives_resume_hint_when_it_keeps_failing(monkeypatch):
    import src.ingest_off as io
    monkeypatch.setattr(io.time, "sleep", lambda s: None)
    monkeypatch.setattr(io, "fetch_page", lambda *a, **k: (_ for _ in ()).throw(ApiError("down")))
    with pytest.raises(ApiError, match="--start-page 7"):
        io.fetch_page_patiently("united-kingdom", 7, rounds=2)


def test_ingest_by_category_dedupes_skips_failures_and_stops(collection, monkeypatch):
    import src.ingest_off as io
    monkeypatch.setattr(io.time, "sleep", lambda s: None)
    monkeypatch.setattr(io, "OFF_CATEGORIES", ["snacks", "broken", "dairies"])

    def fake(country, page, session=None, rounds=2, wait=60, category=None):
        if category == "broken":
            raise ApiError("down")
        if page > 1:
            return []
        return {"snacks": [{"code": "1"}, {"code": "2"}], "dairies": [{"code": "2"}, {"code": "3"}]}[category]

    monkeypatch.setattr(io, "fetch_page_patiently", fake)
    totals = io.ingest_by_category(collection, "uk_ie", 10, pause=0)
    assert collection.count_documents({}) == 3           # product "2" in two categories stored once
    assert totals["categories_skipped"] == 2             # "broken" skipped for both countries, run continued


def test_category_filter_reaches_every_search_service():
    seen = []

    class Recorder:
        def get(self, url, params, headers, timeout):
            seen.append((url, dict(params)))
            raise requests.ConnectionError("down")

    import src.http_utils as h
    original = h.time.sleep
    h.time.sleep = lambda s: None
    try:
        with pytest.raises(ApiError):
            ingest_off.fetch_page("united-kingdom", 1, session=Recorder(), category="snacks")
    finally:
        h.time.sleep = original
    assert any(p.get("categories_tags_en") == "snacks" for _, p in seen)
    assert any('categories_tags:"en:snacks"' in p.get("q", "") for _, p in seen)
    assert any(p.get("tag_1") == "snacks" for _, p in seen)
