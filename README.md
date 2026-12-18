# Auditing Crowdsourced Allergen Data in Open Food Facts (US vs UK/Ireland)

NCI Programming for Artificial Intelligence (H9PAI) group project

| Member | Student number | Dataset owned | MongoDB collection |
|---|---|---|---|
| Hrithikesh Manthuri | 26162270 | 1. Open Food Facts, United States | `raw_off_us` |
| Durga BhanuPrasad Chowdary Vemulapalli | x26150255 | 2. USDA FoodData Central, Branded Foods | `raw_usda` |
| Shain [surname TBC] | [TBC] | 3. Open Food Facts, UK and Ireland | `raw_off_uk` |

The project checks how often allergen tags in Open Food Facts miss allergens written in the ingredient text,
under two sets of rules: the **9 US major allergens** and the **14 UK/EU allergens**. It compares a zero-shot
NER model (GLiNER) with the existing tags and a keyword list. USDA data gives an independent,
manufacturer-supplied ingredient text for US products with the same barcode.

> Not medical advice. Always read the product label.

## Status

| Stage | Status |
|---|---|
| 1. MongoDB setup + ingestion of all 3 datasets + Query 1 | Built, tested |
| 2. Validation and cleaning (`clean_off_us`, `clean_usda`, `clean_off_uk`) | Built, tested |
| 3. Barcode matching OFF US with USDA (`matched_products`) | Built, tested |
| 4. Allergen extractors: GLiNER + keyword baseline + tags (`allergen_predictions`), Query 2 | Built, tested |
| 5. Streamlit app: product check, overview charts, labelling page | Built, tested |
| 6. Hand labels (`labels`) and evaluation (`reports/`) | Built, tested; labelling is done by people |

## Prerequisites

- Python 3.11 or newer, Docker Desktop, Git
- A free USDA API key: https://fdc.nal.usda.gov/api-key-signup

## Setup (Windows PowerShell)

```powershell
git clone <repo-url>
cd allergen-data-audit
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then add your email and USDA key
docker compose up -d          # starts MongoDB on localhost:27017
pytest                        # 50 tests should pass (no Docker or internet needed)
```

On macOS/Linux use `source .venv/bin/activate` and `cp` instead of `copy`.

## Run, in this order

```powershell
# First demo: 100 products each
python -m src.ingest_off  --region us    --max-products 100
python -m src.ingest_off  --region uk_ie --max-products 100
python -m src.ingest_usda --max-products 200
python -m src.queries --region us
python -m src.queries --region uk_ie

# Full datasets: 2,000 records each (Open Food Facts about 3 minutes each, USDA about 1 minute)
python -m src.ingest_off  --region us    --max-products 2000
python -m src.ingest_off  --region uk_ie --max-products 2000
python -m src.ingest_usda --max-products 2000
```

Running any script again does not create duplicates: each product's barcode (Open Food Facts) or FDC ID (USDA)
is its `_id`, and products are saved with an upsert.

### If Open Food Facts search is down

The script tries three search services in turn (v2 search, Search-a-licious, legacy search). If all of them fail,
US products can be collected **by barcode** instead, using the barcodes already downloaded from USDA. This uses the
single-product API (a different, lighter part of Open Food Facts) and means every US product also has a USDA match:

```powershell
python -m src.ingest_usda --max-products 3000
python -m src.ingest_off --region us --max-products 3000 --from-usda-barcodes   # ~0.7 s per barcode
```
Barcodes Open Food Facts does not have are skipped and counted (`not_in_off`). If the collection is still short,
download more USDA products (e.g. `--max-products 6000`) and run the barcode step again; it skips products it already has.

## Clean the data (Stage 2)

```powershell
python -m src.clean --dataset us       # Hrithikesh
python -m src.clean --dataset usda     # Durga
python -m src.clean --dataset uk_ie    # Shain
python -m src.run_pipeline             # or: clean every dataset that has been downloaded
```

Each run prints how many records each step removed. The counts are also saved in the `cleaning_reports` collection.

## Stages 3 to 6: matching, AI, app, evaluation

```powershell
# Stage 3: match US products with USDA by barcode
python -m src.ingest_usda --targeted 300      # look up 300 OFF US barcodes in USDA (~20 min, 1,000 req/hour limit)
python -m src.clean --dataset usda
python -m src.match                           # -> matched_products, prints the match rate

# Stage 4: run the three methods on every cleaned product (first run downloads GLiNER, ~600 MB)
python -m src.extract --dataset us --limit 50 # quick check first
python -m src.extract --dataset us            # ~2,000 products, roughly 10-20 min on a laptop CPU
python -m src.extract --dataset uk_ie
python -m src.queries --region us --query 2 --category en:snacks

# Stage 5: the app (opens http://localhost:8501)
streamlit run app.py

# Stage 6: hand labels, then evaluation
python -m src.labelling --sample --per-region 150 --overlap 25 --labellers Hrithikesh Durga Shain
#   ...label in the app (Labelling page), looking at the PHOTO, not the typed text...
python -m src.labelling --export data/labels/labels.csv   # keep the labels in the code archive
python -m src.evaluate                                     # -> reports/results.md, results.json, figures/
```

Or run everything after the downloads in one go: `python -m src.run_pipeline --extract`.

### What each stage produces

| Collection / file | One document = | Made by |
|---|---|---|
| `matched_products` | one barcode found in both OFF US and USDA, with both ingredient texts and their word overlap | `src/match.py` |
| `allergen_predictions` | one product in one region (`_id` = `us:<barcode>` or `uk_ie:<barcode>`): tags, keyword result, GLiNER result with scores and highlighted spans, mismatch flag, model name | `src/extract.py` |
| `label_sample` | one product chosen for labelling (fixed random seed 42), who must label it, whether it is a shared (kappa) product | `src/labelling.py` |
| `labels` | one person's answer for one product: allergens, "may contain" (scored separately), unreadable flag | the app |
| `reports/results.md` | the evaluation tables: recall (with 95% bootstrap CI), precision, F1 per method and allergen, threshold sweep, kappa, USDA cross-check | `src/evaluate.py` |

### The AI component in one paragraph

GLiNER (`urchade/gliner_small-v2.1`, Apache-2.0) is a zero-shot named-entity recognition model: we give it the
names of the entity types we want ("milk or dairy ingredient", "tree nut", "sulphite preservative"...) and it finds
matching spans without any training. Long ingredient lists are split at commas into chunks the model can read. Two
"decoy" labels ("plant-based milk alternative", "flavouring") give look-alikes such as *coconut milk* somewhere else
to go. Every span with confidence ≥ 0.3 is stored; an allergen counts as found at ≥ 0.5, and evaluation also tries
0.3 to 0.9. Labels in the US and UK/EU lists have different names, so both are translated through one shared vocabulary
in `src/allergens.py`.

### Honest limits of the evaluation

- Ground truth comes from label photos, which can be old, blurry or missing (those are marked unreadable and left out).
- Rare allergens (lupin, molluscs) may have no positive examples in 150 products; their recall is then shown as "–".
- Cohen's kappa needs at least two people labelling the shared products. If only one person labels, the report says so.
- Coconut is not counted as a tree nut (FDA guidance, January 2025).

## Running from the included sample (no API key, no internet for the data)

```powershell
python -m src.sample_data --load              # 100 records per dataset from data/sample/
python -m src.run_pipeline --extract          # clean -> match -> extract -> evaluate
streamlit run app.py
```
To refresh the sample from your full database: `python -m src.sample_data --export 100`.

## Working as a team: one shared database

With local Docker, each member's data stays on their own laptop. For team work we use one free **MongoDB Atlas** (M0)
cluster, so all three raw collections end up in the same database:

1. One member creates the cluster at https://www.mongodb.com/atlas and adds a database user for each member.
2. Under Network Access, each member adds their own IP address.
3. Each member sets `MONGO_URI=mongodb+srv://<user>:<password>@<cluster-address>/` in their own `.env`.

No code changes are needed, because every script reads `MONGO_URI` from `.env`. Markers can still run everything
locally with `docker compose up -d` and `python -m src.run_pipeline --ingest 2000`.

## Project structure

```
src/config.py        settings read from .env; collection names; API limits
src/db.py            MongoDB connection with a clear error if it is down
src/http_utils.py    shared API helper with retries and a clear error
src/allergens.py     US (9) and UK/EU (14) allergen lists
src/ingest_off.py    datasets 1 and 3: Open Food Facts -> raw_off_us / raw_off_uk
src/ingest_usda.py   dataset 2: USDA FoodData Central -> raw_usda
src/queries.py       Query 1 (raw data) and Query 2 (category mismatches, plus an aggregation)
src/clean.py         Stage 2: validation and cleaning, with counts per step
src/match.py         Stage 3: barcode matching OFF US <-> USDA
src/extract.py       Stage 4: GLiNER extractor, keyword baseline, mismatch flag
src/app_logic.py     Stage 5: input validation and lookups used by the app
app.py               Stage 5: Streamlit app (streamlit run app.py)
src/labelling.py     Stage 6: reproducible sample, saving/exporting hand labels
src/evaluate.py      Stage 6: recall/precision/F1, bootstrap CI, kappa, charts
src/run_pipeline.py  runs all stages in order (the three parts become one project here)
tests/               pytest tests (fake MongoDB and fake APIs; no Docker or internet needed)
```

## Data sources and licences

| Dataset (owner) | Source and how it was collected | Licence | Accessed | Raw | Clean |
|---|---|---|---|---|---|
| 1. Open Food Facts US (Hrithikesh) | https://world.openfoodfacts.org, v2 single-product API, looked up by USDA barcodes (search API was failing; 100 from search) | Open Database Licence (ODbL); photos CC BY-SA | 17 Dec 2026 | 2,260 | 2,113 |
| 2. USDA FoodData Central Branded Foods (Durga) | https://fdc.nal.usda.gov, search API (query "snack") | US government public data (CC0) | 17 Dec 2026 | 6,000 | 5,998 |
| 3. Open Food Facts UK/Ireland (Shain) | https://world.openfoodfacts.org, search API split by 22 food categories | ODbL; photos CC BY-SA | 17 Dec 2026 | 3,000 | 2,943 |
| AI model | GLiNER `urchade/gliner_small-v2.1`, https://huggingface.co/urchade/gliner_small-v2.1 | Apache-2.0 | 17 Dec 2026 | | |
| Reference labels | Google Gemini `gemini-3.5-flash-lite` reading the ingredient photos (`src/ai_prelabel.py`) | Google API terms | 18 Dec 2026 | 200 | |

**One record is** one food product (barcode, name, brand, ingredient text, allergen tags, categories, countries).
**Cleaning removed** products with no barcode, no ingredient text, or a duplicate barcode (counts in `cleaning_reports`).
**Matching:** 1,174 US products found in both Open Food Facts and USDA (mean ingredient word overlap 0.94).
**Labelling sample:** 100 products per region with an ingredients photo (US: 236 checked, 42% had a photo; UK/IE:
102 checked, 98% had one). Labels in `data/labels/labels.csv` were produced by Gemini from the photos; the labeller
column shows which came from the AI ("Gemini (auto)") and which from a person.

Open Food Facts allows 10 search requests a minute, so the script waits 7 seconds between pages and sends a custom
User-Agent. USDA allows 1,000 requests an hour per key; the script waits 4 seconds between pages of 200.
