# Task Guide: Durga BhanuPrasad Chowdary Vemulapalli (x26150255)

**Allergen Data Audit, H9PAI.** Role: Dataset 2 (USDA FoodData Central, Branded Foods) and barcode matching.

{{SHARED}}

## Why your dataset matters
Open Food Facts ingredient text is typed in by volunteers. USDA Branded Foods ingredient text comes **from the manufacturers**. For the same barcode, your data is the independent cross-check: if USDA says "milk" and Open Food Facts doesn't tag milk, that's strong evidence of a missed warning.

## Your tasks, in order

### Task 1: Get a free USDA API key (5 minutes)
1. Sign up at https://fdc.nal.usda.gov/api-key-signup. The key arrives by email.
2. **Never share it or put it in code.** It only goes in your `.env` file.

The DEMO_KEY allows only about 30 requests an hour. Your own key allows 1,000 an hour, and going over blocks it for 1 hour.

### Task 2: Set up the project
```powershell
git clone https://github.com/hrithikesh-goud/allergen-data-audit.git
cd allergen-data-audit
git checkout -b durga/usda-ingestion
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # add your USDA_API_KEY and email
docker compose up -d
pytest                          # expect: 21 passed
```

### Task 3: Understand your script, `src/ingest_usda.py`
Read the Explanations PDF section on it first. In short:
- It searches **Branded** foods with common words (snack, cereal, cookie...), 200 per page.
- Each food is saved with **`_id` = FDC ID**, USDA's unique number. The barcode stays in `raw.gtinUpc`.
- The same cookie can come back under "snack" and "cookie". The upsert stores it once, which is why the script counts distinct documents.

### Task 4: Test with 200 foods, then the full 2,000
```powershell
python -m src.ingest_usda --max-products 200
python -m src.ingest_usda --max-products 2000
```
**Check on the first run:** do pages 1 and 2 bring different foods? The docs show page numbers starting at both 0 and 1. If the "saved" count stops growing, tell the team.

Record in the README: access date, pages, received, saved, distinct total.

### Task 5: Look at your data in MongoDB
```powershell
docker exec -it allergen-mongo mongosh
```
```
use allergen_audit
db.raw_usda.countDocuments()
db.raw_usda.findOne()
db.raw_usda.countDocuments({"raw.gtinUpc": {"$exists": true}})
db.raw_usda.countDocuments({"raw.ingredients": {"$in": [null, ""]}})
```
Write down how many have a barcode and how many have empty ingredients. Those are your "before cleaning" numbers.

### Task 6: Stage 2, clean your dataset
Put the shared Atlas connection string from Hrithikesh into `MONGO_URI` in your `.env`, then run:
```powershell
python -m src.clean --dataset usda
```
What it does for you:
1. Removes foods with no `gtinUpc` barcode or no ingredients.
2. Removes duplicate barcodes, keeping the newest `publishedDate` (USDA can hold several submissions per product).
3. Normalises the barcode: digits only, leading zeros removed.
4. Prints and saves the count removed by each step. Copy them into the README.

### Task 7: Stage 3, barcode matching (you lead)
**Problem:** Open Food Facts stores many US barcodes as 13 digits with a leading 0, while USDA uses 12 to 14 digits. `0012345678905` and `012345678905` are the same product.
**Plan:** normalise both sides (remove leading zeros), join on the result, and save matches into `clean_products`.
**The big unknown from the plan:** how many US barcodes appear in both sources. Report this number early, because it decides whether the cross-source comparison is a main or secondary result.

### Task 8: Finish
- Push your branch and open a pull request. Hrithikesh reviews it.
- Fill in your row in the AI usage declaration document.

## Done when
- [ ] API key in `.env` (not on GitHub)
- [ ] `raw_usda` holds 2,000 distinct foods and the counts are in the README
- [ ] Cleaning counts recorded (`clean_usda` built)
- [ ] Pull request opened

## Viva questions for your part
- **Why is the FDC ID the `_id` and not the barcode?** USDA can hold more than one record per barcode, so the FDC ID is the only guaranteed unique key. We deduplicate by barcode during cleaning.
- **USDA search needs a word. How did you get a broad sample?** By searching ten common food types until 2,000 distinct foods were stored. Limitation: the sample depends on the words chosen.
- **How did you respect the rate limit?** Your own key, 200 foods per page, and 4 seconds between pages, far under 1,000 requests an hour.
- **Why normalise barcodes?** The two sources write the same code with different numbers of leading zeros. Without normalising, matches would be missed.
