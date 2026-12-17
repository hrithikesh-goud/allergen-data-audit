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

---

# Stages 3 to 6 (17 Dec 2026): matching, AI, app, evaluation

## The whole journey of one product, now complete

```
API -> raw_* -> clean_* -> matched_products (US only) -> allergen_predictions -> app
                                                               |
                                           label_sample -> labels -> evaluate -> reports/
```

Think of a school exam. **Cleaning** tidies the answer sheets. **Matching** finds the same student in two classes.
**The extractor** is the student answering. **The hand labels** are the teacher's answer key. **Evaluation** is the
marking. The tags in Open Food Facts are a second "student", and the keyword list is a third.

## Stage 3: barcode matching (`src/match.py`)

**Problem statement:** Open Food Facts text is typed by volunteers. Can we check it against a second, independent
source for the *same* product?

**Why:** USDA's text comes from the manufacturer. If both say "milk", we trust it more. If they disagree, one of them
is wrong, and that is worth knowing.

**How it works, simply:** both cleaners already turned every barcode into the same shape (digits only, no leading
zeros) and used it as `_id`. So matching is just "which `_id`s appear in both collections?". A **set** in Python
(`off_ids`) answers "is this barcode in there?" instantly, the way a dictionary finds a word without reading every page.

- `ingredient_set` splits text into words longer than 2 letters ("sugar, milk powder" -> {sugar, milk, powder}).
- `jaccard` = shared words ÷ all words. 1.0 means the same words; 0.0 means nothing in common. It tells us how
  similar the volunteer text and the manufacturer text are.
- The report saves how many matched and the average similarity in `cleaning_reports`.

**Targeted lookup (`ingest_usda --targeted N`):** a word search ("snack") gives random USDA products that rarely share
barcodes with OFF. So we search USDA *by each OFF barcode*, keep only exact barcode matches, and wait 3.7 s between
calls (USDA allows 1,000 an hour). This solves the plan's "biggest unresolved question" directly.

**Real world:** banks match customers across systems by a shared ID (like a PPS number); Amazon matches seller listings
to one product page by barcode (GTIN). Same idea.

## Stage 4: the AI extractor (`src/extract.py`)

**Problem statement:** given the ingredient text of one product, which of the 9 (US) or 14 (UK/EU) allergens are in
it, and how sure are we?

### Three methods side by side
| Method | Like... | Strength | Weakness |
|---|---|---|---|
| **tags** (Open Food Facts) | the answer someone else already wrote | already there | misses words not in its list, misspellings |
| **keyword** (our baseline) | Ctrl+F for a list of words | simple, transparent | "coconut milk" looks like milk; "peanut butter" looks like dairy |
| **GLiNER** (the AI) | a reader who understands what words mean in context | finds variants, uses context | can be unsure; slower; not trained on food labels |

A **baseline** is the simple method you must beat. Without one, "the AI got 85%" means nothing: maybe Ctrl+F gets 90%.

### Keyword baseline line by line
- `_keyword_pattern` builds one regular expression per allergen. `\b` means "word edge", so `nuts` does not match
  inside `peanuts` or `nutmeg`. `(?:e?s)?` allows plurals (almond -> almonds).
- Longer words go first (`sorted(..., key=len, reverse=True)`) so "milk fat" is tried before "milk".
- Coconut is left out of tree nuts because the FDA removed it in January 2025.

### GLiNER, explained simply
**NER** (named-entity recognition) = finding "things" in text and saying what type they are. Normal NER models only
know fixed types (person, place). **GLiNER is zero-shot**: you *tell it* the types in plain English ("tree nut",
"sulphite preservative") and it finds them, with no training. That's why we chose it: we have no labelled training data.

- `GLINER_LABELS` (in `allergens.py`) are those plain-English type names. Wording matters: "milk or dairy ingredient"
  helps it catch whey and casein.
- **Decoy labels** ("plant-based milk alternative", "flavouring"): if the only box available is "dairy", the model
  may force "coconut milk" into it. Giving it a better box reduces false alarms. Decoy results are never allergens.
- `chunk_text`: GLiNER reads about 384 tokens at a time. Long lists are cut **at commas**, so no ingredient is split.
- `predict_entities(chunk, labels, threshold=0.3)` returns spans like
  `{"text": "whey", "label": "milk or dairy ingredient", "score": 0.91}`.
- We **store** spans ≥ 0.3 but **count** an allergen only at ≥ 0.5. Storing the weaker ones lets evaluation test other
  thresholds without running the model again (it's the slow part).
- One score per allergen = the strongest span found for it.

### `build_prediction`: the audit for one product
- `missing_from_tags` = found by GLiNER **minus** what the tags list. This is the whole research question in one line.
- `mismatch = True` if anything is missing. `confidence` = the lowest score among found allergens (the weakest link).
- `_id` is `us:<barcode>` or `uk_ie:<barcode>` because the same chocolate bar can be sold in both countries, judged
  under different rules.
- For matched US products we also run GLiNER on the USDA text and save it under `usda`.
- Saved with `replace_one(..., upsert=True)`: running again updates, never duplicates.

### Query 2 (`src/queries.py`)
`{"region": "us", "categories": "en:snacks", "mismatch": True}`. `categories` is an **array**; MongoDB matches a value
inside an array directly. `top_categories` is an **aggregation pipeline**: `$match` (filter) -> `$unwind` (one row per
category) -> `$group` (count) -> `$sort` -> `$limit`. Like a SQL `GROUP BY ... ORDER BY ... LIMIT`.

**Real world:** banks use NER to pull names, amounts and dates out of contracts; hospitals pull drug names out of
doctors' notes; Amazon and Google use it for search and product attributes.

## Stage 5: the app (`app.py`, `src/app_logic.py`)

**Why Streamlit:** a working web app from Python alone. Every click re-runs the script top to bottom; `st.cache_resource`
keeps the database connection so it is not reopened each time.

- **Logic is separate from layout** (`app_logic.py`), so pytest can test validation and lookups without a browser.
- `validate_barcode` runs **before** any query: empty, letters, or wrong length -> a friendly message and no query.
  (A test plan requirement.)
- `ensure_indexes` creates an index on `barcode`. An index is like the index at the back of a book: MongoDB jumps
  straight to the product instead of reading all 4,000. This is how we meet "under 2 seconds".
- **Check a product:** mismatch warning in red, a table of each method's result, GLiNER confidence bars, the spans the
  model highlighted, and the USDA cross-check.
- **Overview:** Plotly bar chart of which allergens are most often missing from tags, US vs UK.
- **Labelling:** shows the **photo** of the ingredient list from Open Food Facts and hides the typed text and AI answer,
  so the labeller isn't biased.
- The "not medical advice" disclaimer is always shown.

## Stage 6: ground truth and evaluation

### `src/labelling.py`
- `create_sample`: random products with a **fixed seed (42)**, so anyone re-running gets the same products.
- The first `overlap` products are given to **everyone** (for kappa); the rest are shared out in turn.
- It refuses to re-sample once labels exist, so labels can't be orphaned.
- `save_label` checks the name and that every allergen exists under that region's rules.
- `--export` / `--import` save labels to CSV, so the labelled test set goes into the code archive and can be released.

### `src/evaluate.py`: the marking
- **Precision** = of everything we flagged, how much was right. **Recall** = of everything really there, how much we
  found. Example: a product has milk and egg; GLiNER says milk and soy. Recall = 1/2, precision = 1/2.
- **Recall is the main measure**, because a missed allergen can send someone to hospital; a false alarm just annoys.
- **F1** = one number balancing both.
- **Micro average** = add up all TP/FP/FN over all allergens, then compute. Common allergens (milk, wheat) weigh more.
- **Bootstrap 95% CI**: re-draw the labelled products with replacement 1,000 times and see how much recall moves.
  With only 150 products, "0.82" alone sounds more certain than it is; "0.82 (0.75–0.88)" is honest.
- **Threshold sweep**: GLiNER at 0.3 … 0.9. Lower threshold -> more recall, less precision. We can pick the trade-off.
- **Cohen's kappa**: do two labellers agree *more than luck would give*? 1 = perfect, 0 = chance, above 0.8 is very
  good. We compute it on yes/no decisions for each allergen on the shared products.
- **Gold label**: an "adjudicated" label (agreed after discussing a disagreement) wins; otherwise the first label.
- Part A (all products, no labels) says what each method *claims*; Part B (labels) says how much to trust it.

**Real world:** every ML team reports precision/recall on a held-out labelled set; medical tests report
"sensitivity" (= recall). Google and Meta measure annotator agreement (kappa) before trusting crowd labels.
