# Allergen Data Audit: Cheat Sheet

*Updated: Stage 1, 3-person version (11 Dec 2026)*

## Docker
| Command | What it does |
|---|---|
| `docker compose up -d` | Start MongoDB in the background |
| `docker compose ps` | Is the container running? |
| `docker compose down` | Stop it (data is kept in the volume) |
| `docker compose down -v` | Stop it **and delete the data** |
| `docker exec -it allergen-mongo mongosh` | Open the MongoDB shell inside the container |

## Python environment (Windows)
| Command | What it does |
|---|---|
| `python -m venv .venv` | Create a private Python for the project |
| `.venv\Scripts\activate` | Switch to it (look for `(.venv)`) |
| `pip install -r requirements.txt` | Install the pinned libraries |
| `pytest` / `pytest -v` | Run the tests / with names |

## Project commands
| Who | Command | Collection |
|---|---|---|
| Hrithikesh | `python -m src.ingest_off --region us --max-products 2000` | `raw_off_us` |
| Durga | `python -m src.ingest_usda --max-products 2000` | `raw_usda` |
| Shain | `python -m src.ingest_off --region uk_ie --max-products 2000` | `raw_off_uk` |
| Anyone | `python -m src.queries --region us` (or `uk_ie`) | Query 1 |

## PyMongo basics
```python
from pymongo import MongoClient
db = MongoClient("mongodb://localhost:27017")["allergen_audit"]
col = db["raw_off_us"]

col.replace_one({"_id": "123"}, doc, upsert=True)   # insert or update
col.find_one({"_id": "123"})                        # one document
col.count_documents({})                             # how many
list(col.find({"region": "uk_ie"}).limit(5))        # first 5 matches
```

## MongoDB query operators
| Operator | Meaning | Example |
|---|---|---|
| plain value | equals (on a list: any item equals) | `{"raw.allergens_tags": "en:celery"}` |
| `$ne` | not equal (on a list: no item equals) | `{"raw.allergens_tags": {"$ne": "en:milk"}}` |
| `$regex` + `$options: "i"` | text pattern, ignore case | `{"raw.ingredients_text": {"$regex": "\\bmustard\\b", "$options": "i"}}` |
| `$in` | equals any of | `{"raw.allergens_tags": {"$in": ["en:milk", "en:eggs"]}}` |
| `$exists` | field is present | `{"raw.gtinUpc": {"$exists": True}}` |
| dot notation | look inside nested fields | `"raw.product_name"` |

## mongosh (inside the container)
```
use allergen_audit
show collections
db.raw_off_uk.countDocuments()
db.raw_usda.findOne()
db.raw_off_uk.find({"raw.allergens_tags": "en:celery"}).limit(3)
```

## APIs
| | Open Food Facts | USDA FoodData Central |
|---|---|---|
| Endpoint | `/api/v2/search` | `/fdc/v1/foods/search` |
| Key | none, but a custom User-Agent | free API key in `.env` |
| Limit | 10 search requests/minute | 1,000 requests/hour (DEMO_KEY about 30) |
| Page size used | 100 | 200 (maximum) |
| Our `_id` | barcode (`code`) | FDC ID (`fdcId`) |
| Barcode field | `code` | `gtinUpc` |

## Allergen rules
- **US (9):** milk, egg, fish, shellfish, tree nuts, peanuts, wheat, soy, sesame
- **UK/EU (14):** the above (with "cereals containing gluten" for wheat), plus **celery, lupin, molluscs, mustard, sulphites**
- Open Food Facts tags: `en:milk`, `en:eggs`, `en:gluten`, `en:nuts`, `en:celery`, `en:mustard`, `en:sulphur-dioxide-and-sulphites`...

## Stage 2 commands
| Who | Command | Output collection |
|---|---|---|
| Hrithikesh | `python -m src.clean --dataset us` | `clean_off_us` |
| Durga | `python -m src.clean --dataset usda` | `clean_usda` |
| Shain | `python -m src.clean --dataset uk_ie` | `clean_off_uk` |
| Anyone | `python -m src.run_pipeline` | cleans everything downloaded |
| Marker | `python -m src.run_pipeline --ingest 2000` | downloads and cleans all three |

## Shared database (MongoDB Atlas)
```
MONGO_URI=mongodb+srv://<user>:<password>@<cluster-address>/
```
Put this in `.env` only. Each member adds their IP under Network Access.

## Useful regex in Python
| Pattern | Meaning | Example |
|---|---|---|
| `\D` | any non-digit | `re.sub(r"\D", "", "012-34")` gives `"01234"` |
| `\s+` | one or more spaces/tabs/new lines | `re.sub(r"\s+", " ", "a   b")` gives `"a b"` |
| `\b` | word boundary | `\bmilk\b` matches "milk", not "buttermilky" |

## Checking cleaning results in mongosh
```
db.cleaning_reports.find()
db.clean_off_uk.find({"listed_allergens": "celery"}).limit(3)
db.clean_usda.countDocuments()
```

---

## Stages 3 to 6 (17 Dec 2026)

| Command | What it does |
|---|---|
| `python -m src.ingest_usda --targeted 300` | Look up 300 OFF US barcodes in USDA (~20 min) |
| `python -m src.match` | Join OFF US and USDA on barcode -> `matched_products` |
| `python -m src.extract --dataset us --limit 50` | Quick extractor test on 50 products |
| `python -m src.extract --dataset us` / `uk_ie` | Run tags + keyword + GLiNER on all products |
| `python -m src.queries --region us --query 2 --category en:snacks` | Query 2 + top categories |
| `streamlit run app.py` | Open the app at http://localhost:8501 |
| `python -m src.labelling --sample --per-region 150 --overlap 25 --labellers Hrithikesh Durga Shain` | Choose products to label |
| `python -m src.labelling --export data/labels/labels.csv` | Save labels to CSV |
| `python -m src.evaluate` | Write `reports/results.md`, `.json`, charts |
| `python -m src.run_pipeline --extract` | Clean -> match -> extract -> evaluate in one go |

### Key code patterns
| Pattern | Example | Why |
|---|---|---|
| Whole-word regex | `\b(?:almond|cashew)(?:e?s)?\b` | "nuts" must not match "peanuts" |
| GLiNER call | `model.predict_entities(text, labels, threshold=0.3)` | Zero-shot NER, returns text/label/score |
| Set difference | `found_ai - tagged` | What the tags miss |
| Upsert | `replace_one({"_id": id}, doc, upsert=True)` | Re-running never duplicates |
| Array match | `{"categories": "en:snacks"}` | Matches inside an array |
| Aggregation | `$match -> $unwind -> $group -> $sort -> $limit` | SQL-style GROUP BY |
| Index | `create_index("barcode")` | Fast lookup (< 2 s) |
| Fixed seed | `random.Random("42-us")` | Same sample every time |

### Formulas
| Measure | Formula | Plain words |
|---|---|---|
| Precision | TP / (TP + FP) | Of what we flagged, how much was right |
| Recall | TP / (TP + FN) | Of what was there, how much we found |
| F1 | 2PR / (P + R) | Balance of both |
| Jaccard | \|A ∩ B\| / \|A ∪ B\| | Word overlap of two texts |
| Kappa | (observed − chance) / (1 − chance) | Agreement beyond luck |

### MongoDB collections (final)
`raw_off_us`, `raw_usda`, `raw_off_uk` -> `clean_off_us`, `clean_usda`, `clean_off_uk` -> `matched_products` ->
`allergen_predictions` -> `label_sample`, `labels`; counts in `cleaning_reports`.

### When Open Food Facts search is down (17 Dec 2026)
| Command | What it does |
|---|---|
| `python -m src.ingest_off --region us --max-products 3000 --from-usda-barcodes` | Look up USDA barcodes one by one on OFF (single-product API) |
| `python -m src.ingest_off --region uk_ie --max-products 3000` | Tries v2 search -> Search-a-licious -> legacy search |
| `python -m src.ingest_off --region uk_ie --max-products 3000 --start-page 12` | Resume a stopped download |
