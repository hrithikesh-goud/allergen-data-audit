# Allergen Data Audit: Explanations

*Stage 1 for a 3-person team: MongoDB setup, ingestion of all three datasets, Query 1 (11 Dec 2026)*

## What changed now that we are 3 people

The plan says **each member owns one dataset of at least 2,000 records**. A third member means a third dataset:

| Member | Dataset | Collection | Why it matters |
|---|---|---|---|
| Hrithikesh | Open Food Facts, United States | `raw_off_us` | The crowdsourced US tags we audit (9 US allergens) |
| Durga | USDA FoodData Central, Branded Foods | `raw_usda` | Manufacturer-supplied ingredient text for the same US barcodes |
| Shain | Open Food Facts, UK and Ireland | `raw_off_uk` | The same audit under the 14 UK/EU allergen rules |

**New research angle:** are allergen tags more reliable under US rules or UK/EU rules? The UK/EU list adds 5
allergens the US list does not have: **celery, lupin, molluscs, mustard and sulphites**. These are rarer words, so the
tagging parser may miss them more often. That is a testable question.

**Risk to mention in the plan:** datasets 1 and 3 come from the same database and API. We justify them as separate
because they cover different products (different countries), different regulations and different owners. The
lecturer should confirm this is acceptable.

**Why UK and Ireland, not the whole EU?** Their labels are in English. GLiNER and our keyword baseline work best on
English text, so the comparison is fair. French or German labels would mix a language problem into the allergen
problem.

## The big picture

```
Open Food Facts API (US)      -> ingest_off.py --region us     -> raw_off_us  \
USDA FoodData Central API     -> ingest_usda.py                -> raw_usda     > cleaning -> matching -> AI -> app
Open Food Facts API (UK + IE) -> ingest_off.py --region uk_ie  -> raw_off_uk  /
```

## Why each tool

| Tool | Simple explanation | Why we use it | Alternative |
|---|---|---|---|
| MongoDB | A box of index cards: every card can hold different things | API products have different fields; we keep them unchanged | PostgreSQL: needs a fixed table design first |
| Docker | A sealed box with MongoDB already inside | Same database on all 3 laptops with one command | MongoDB Atlas: needs account and internet |
| PyMongo | Carries data between Python and MongoDB | Official MongoDB driver | MongoEngine: extra ORM layer we don't need |
| requests | The delivery van that fetches data from a website | Simple HTTP with timeouts | httpx: only useful for async |
| python-dotenv | Reads settings from a private `.env` file | Keeps the USDA key and emails out of the code | Hard-coding: unsafe |
| pytest + mongomock | A robot checker and a pretend MongoDB | Tests run without Docker or internet | A real test database: slower |

## File by file

### `src/config.py`: the settings shelf
- `COLLECTIONS` names one raw collection per dataset, so each member's data is clearly separate.
- `OFF_REGIONS` says which countries each Open Food Facts dataset covers: `us` and `uk_ie` (UK first, then Ireland).
- Rate limits: Open Food Facts search allows 10 requests a minute, so 100 products per page and 7 seconds between
  pages. USDA allows 1,000 requests an hour, so 200 per page and 4 seconds is very safe.
- `USDA_QUERIES`: USDA search needs search words, so we use common food types (snack, cereal, cookie...) to collect a
  broad mix of packaged foods.

### `src/db.py`: opening the cupboard
MongoDB connects lazily (only when first used), so we send `ping` straight away. If it fails we raise
`DatabaseUnavailableError` with a hint (`docker compose up -d`) instead of a confusing crash later.

### `src/http_utils.py`: one safe way to call any API (new)
All three scripts call APIs, so the retry logic lives in one place (the DRY rule: don't repeat yourself).
`get_json` tries up to 3 times, waiting 10 then 20 seconds (backoff), and raises `ApiError` if all attempts fail.
`raise_for_status()` turns HTTP errors like 403 or 503 into Python errors we can catch.

### `src/allergens.py`: the rules (new)
- `US_ALLERGENS`: the 9 US major allergens mapped to Open Food Facts tags (milk becomes `en:milk`).
- `UK_EU_ALLERGENS`: the 14 UK/EU allergens.
- `UK_EU_ONLY`: the 5 extra UK/EU allergens, calculated with a set difference.

### `src/ingest_off.py`: datasets 1 and 3
- `--region us` or `--region uk_ie` chooses the dataset; the same code serves both.
- `fetch_page(country, page)` asks for one page of products sold in that country, most-scanned first.
- `save_products(...)` stores each product as `{_id: barcode, source, region, acquired_at, raw}` with
  `replace_one(..., upsert=True)`. **Upsert** = update if it exists, insert if not, so reruns never duplicate.
- `ingest(...)` loops country by country and page by page until it has `max_products`, cutting the last page so it
  never goes over the target, and sleeping between pages.

### `src/ingest_usda.py`: dataset 2
- `fetch_page(query, page)` searches Branded foods with one search word, 200 per page.
- `_id` is the **FDC ID**, USDA's own unique number. The barcode (`gtinUpc`) stays inside `raw` and is used for
  matching later.
- The same cookie can appear under "snack" and "cookie". The upsert stores it once, which is why the loop counts
  distinct documents in the collection, not results received.
- A warning is logged when `DEMO_KEY` is used, because it allows only about 30 requests an hour.

### `src/queries.py`: Query 1
```python
{"raw.ingredients_text": {"$regex": r"\bmilk\b", "$options": "i"},
 "raw.allergens_tags": {"$ne": "en:milk"}}
```
Finds products whose ingredients contain the whole word "milk" (any case) but whose tag list has no `en:milk`. On a
list, `$ne` means "no item equals." It also flags "coconut milk": that weakness is why it is a baseline.

### `tests/test_ingest.py`: 11 tests
| Test | What it proves |
|---|---|
| API failure | clear `ApiError` after retries |
| database down | clear `DatabaseUnavailableError` |
| allergen lists | 9 US, 14 UK/EU, and the 5 UK/EU-only allergens are correct |
| same barcode twice | stored once |
| no barcode | skipped and counted |
| OFF stops at max | never downloads more than asked |
| UK runs out, moves to Ireland | the region loop works |
| USDA food under two searches | stored once |
| USDA without FDC ID | skipped |
| USDA stops at max | target respected |
| Query 1 | finds only the untagged milk product |

## Things to check on the first real run
1. USDA `pageNumber`: the docs show examples starting at 0 and at 1. If page 1 repeats page 0 the upsert prevents
   duplicates, but check the counts in the log.
2. Barcode formats differ: Open Food Facts often uses 13 digits (with a leading 0) and USDA 12 to 14. Matching in
   Stage 3 will remove leading zeros before comparing.

## Stage 2: cleaning, and how the three parts join (added 11 Dec 2026)

**Problem statement:** raw data has stubs (products with no ingredients), duplicates and messy text. Before the AI
can read it, each dataset needs a clean version, and the report must show how many records each step removed.

### How the three members' work becomes one project
- **Code** joins in one GitHub repo through pull requests.
- **Data** joins in one shared **MongoDB Atlas** database: everyone puts the same `MONGO_URI` in their `.env`.
  With only local Docker, each person's data would stay on their own laptop.
- **`run_pipeline.py`** runs every stage in order on all three datasets. It is the single "play" button.

### `src/clean.py`, line by line in plain words
- `normalise_barcode`: `re.sub(r"\D", "", ...)` deletes everything that is not a digit, and `.lstrip("0")` drops
  leading zeros. Now `0012345678905` (Open Food Facts) and `012345678905` (USDA) both become `12345678905` and can match.
- `normalise_text`: `\s+` means "one or more spaces, tabs or new lines"; we swap them for one space, trim the ends
  and use lower case. "Sugar,   MILK" becomes "sugar, milk".
- `listed_allergens`: turns tags like `en:milk` into names like `milk`, **under the right rules**. A product tagged
  `en:celery` lists celery under UK/EU rules but nothing under US rules, because celery is not a US allergen.
- `extract_off` / `extract_usda`: pick the fields we need from the nested `raw` document into one flat, tidy record.
  For UK/Ireland we prefer `ingredients_text_en`, because some products have several languages.
- `clean_records`: the cleaning steps, in order, each with a count:
  1. no barcode, removed (can't match or use as `_id`)
  2. ingredients shorter than 3 characters, removed (stubs; nothing for the AI to read)
  3. duplicate barcodes, removed (for USDA we first sort newest first, so the newest submission is kept)
  The counts always add up: raw - clean = the sum of the removed counts. A test checks this.
- `run_cleaning`: reads the raw collection, cleans it, **empties and rebuilds** the clean collection (so it always
  matches the current code and never duplicates), and saves the counts in `cleaning_reports`.
- If the raw collection is empty it stops with "Run the ingestion first", the plan's "fail clearly" rule.

### `src/run_pipeline.py`
- `clean_all` cleans every dataset that has data and skips (with a warning) any that hasn't been downloaded yet, so
  one member can test before the others finish.
- `--ingest 2000` downloads all three datasets first. That's how a marker reproduces the whole project.
