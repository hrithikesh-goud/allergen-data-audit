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
| 1. MongoDB setup + ingestion of all 3 datasets + Query 1 | Built, tests pass; full downloads to run |
| 2. Validation and cleaning (`clean_off_us`, `clean_usda`, `clean_off_uk`) | Built, tests pass |
| 3. Barcode matching (OFF US with USDA) | To do |
| 4. GLiNER allergen extractor (`allergen_predictions`) | To do |
| 5. Streamlit app | To do |
| 6. Evaluation on hand-labelled products | To do |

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
pytest                        # 21 tests should pass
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

## Clean the data (Stage 2)

```powershell
python -m src.clean --dataset us       # Hrithikesh
python -m src.clean --dataset usda     # Durga
python -m src.clean --dataset uk_ie    # Shain
python -m src.run_pipeline             # or: clean every dataset that has been downloaded
```

Each run prints how many records each step removed. The counts are also saved in the `cleaning_reports` collection.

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
src/queries.py       Query 1 (Query 2 comes after the extractor)
src/clean.py         Stage 2: validation and cleaning, with counts per step
src/run_pipeline.py  runs all stages in order (the three parts become one project here)
tests/               pytest tests (fake MongoDB and fake APIs; no Docker or internet needed)
```

## Data sources and licences

| Dataset | Source | Licence | Access date |
|---|---|---|---|
| 1 and 3 | Open Food Facts, https://world.openfoodfacts.org | Open Database Licence (ODbL), with attribution | record on first run |
| 2 | USDA FoodData Central, https://fdc.nal.usda.gov | US government public data | record on first run |

Open Food Facts allows 10 search requests a minute, so the script waits 7 seconds between pages and sends a custom
User-Agent. USDA allows 1,000 requests an hour per key; the script waits 4 seconds between pages of 200.
