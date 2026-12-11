## Team at a glance

| Member | Dataset (min. 2,000 records) | Collection | Own stages |
|---|---|---|---|
| Hrithikesh Manthuri (26162270) | Open Food Facts, United States | `raw_off_us` | Repo + MongoDB setup, US ingestion and cleaning, Query 1 demo, team coordination |
| Durga BhanuPrasad Chowdary Vemulapalli (x26150255) | USDA FoodData Central, Branded Foods | `raw_usda` | USDA ingestion and cleaning, barcode matching with US products |
| Shain (surname and student number to add) | Open Food Facts, UK and Ireland | `raw_off_uk` | UK/Ireland ingestion and cleaning, UK/EU 14-allergen rules, UK-only allergen query |

**Joint work (all three):** the GLiNER allergen extractor, the Streamlit app, the hand-labelled test set, evaluation, the report and the final recorded demo. Everyone explains their own part in the demo.

## How the three parts become one project

1. **Code:** everyone works on their own branch, and pull requests merge it all into `main` in one GitHub repo.
2. **Data:** everyone points `MONGO_URI` at the **same shared MongoDB Atlas database**, so all three collections sit side by side.
3. **One command:** `python -m src.run_pipeline` runs every stage in order on all three datasets. Later stages (matching, AI, evaluation) are added to it as they're built.
4. **Credit:** Git history shows who wrote what, and the report has a contribution table. In the demo, each person explains their own part.

## Project phases

| Phase | What | Who |
|---|---|---|
| 1. Setup and acquisition | Repo, MongoDB, download 2,000 records each | Each member, own dataset |
| 2. Validation and cleaning | Counts before and after each cleaning step | Each member, own dataset |
| 3. Integration | Match US barcodes with USDA; build `clean_products` | Durga leads, Hrithikesh helps |
| 4. AI extractor | GLiNER on all clean products, saved to `allergen_predictions` | Joint |
| 5. App | Streamlit: barcode in, allergens and mismatch warning out | Joint |
| 6. Labelling and evaluation | 300 products: 100 each, plus 50 labelled by everyone for agreement | Joint |
| 7. Report and demo | Write-up, README test on a clean machine, recorded walkthrough | Joint |

## Rules for everyone

1. **Never commit `.env`.** Your email and API key stay on your laptop. Only `.env.example` goes to GitHub.
2. **Work on your own branch** (`git checkout -b <your-name>/<task>`), then open a pull request. Someone else reviews it before it's merged into `main`.
3. **Run `pytest` before every push.** All tests must pass.
4. **Record numbers as you go:** the access date, records received, saved and skipped. The report needs them.
5. **Add a row to `AI_USAGE_LOG.md`** every time you use AI. The lecturer requires the AI usage form.
