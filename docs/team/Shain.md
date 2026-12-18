# Task Guide: Shain

**Allergen Data Audit, H9PAI.** Role: Dataset 3 (Open Food Facts, UK and Ireland) and the UK/EU allergen rules.

*Please send Hrithikesh your full name and NCI student number for the README and cover page.*

{{SHARED}}

## Why your dataset matters
The US law lists **9** major allergens. The UK and EU list **14**. The extra 5 are **celery, lupin, molluscs, mustard and sulphites**. These are rarer words, so the Open Food Facts tagger may miss them more often. Your dataset lets the project ask: **are allergen tags less reliable under UK/EU rules?** That's the project's new research angle.

We use the UK and Ireland, not the whole EU, because their labels are in **English**. That keeps the comparison fair for our AI model.

## Your tasks, in order

### Task 1: Set up the project
```powershell
git clone https://github.com/hrithikesh-goud/allergen-data-audit.git
cd allergen-data-audit
git checkout -b shain/uk-ingestion
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # put your email in OFF_USER_AGENT
docker compose up -d
pytest                          # expect: 21 passed
```
You need Docker Desktop installed and running first.

### Task 2: Understand your script
You use the **same** script as Hrithikesh, `src/ingest_off.py`, with `--region uk_ie`:
- It downloads UK products first, then Irish ones if more are needed.
- Each product's barcode becomes its `_id`, so running it twice never duplicates.
- It waits 7 seconds between pages because Open Food Facts allows 10 searches a minute.

Also read `src/allergens.py`. Your 14 allergens are in `UK_EU_ALLERGENS`.

### Task 3: Test with 100 products, then the full 2,000
```powershell
python -m src.ingest_off --region uk_ie --max-products 100
python -m src.queries --region uk_ie
python -m src.ingest_off --region uk_ie --max-products 2000
```
Takes about 3 minutes. Record in the README: access date, pages, received, saved, skipped.

### Task 4: Explore your data in MongoDB
```powershell
docker exec -it allergen-mongo mongosh
```
```
use allergen_audit
db.raw_off_uk.countDocuments()
db.raw_off_uk.countDocuments({"raw.allergens_tags": "en:celery"})
db.raw_off_uk.countDocuments({"raw.allergens_tags": "en:mustard"})
db.raw_off_uk.countDocuments({"raw.ingredients_text": {"$regex": "\\bcelery\\b", "$options": "i"}})
```
Compare the last two kinds of numbers: how many products **mention** celery against how many are **tagged** celery. That's your first finding.

### Task 5: Write your own query (with Claude)
Build **Query 3** in `src/queries.py`: UK products whose ingredients mention any of the 5 UK-only allergens but whose tags don't include it. Add a pytest test for it, like the Query 1 test.

### Task 6: Stage 2, clean your dataset
Put the shared Atlas connection string from Hrithikesh into `MONGO_URI` in your `.env`, then run:
```powershell
python -m src.clean --dataset uk_ie
```
It prefers the **English** ingredient text when a product has several languages, maps tags to the **14** UK/EU allergens, and prints the count removed by each step. Copy the numbers into the README.

### Task 7: Finish
- Push your branch and open a pull request. Hrithikesh reviews it.
- Fill in your row in the AI usage declaration document.

## Done when
- [ ] Name and student number sent to Hrithikesh
- [ ] `pytest` shows 21 passed
- [ ] `raw_off_uk` holds 2,000 products and the counts are in the README
- [ ] Celery and mustard "mentioned vs tagged" numbers recorded
- [ ] Query 3 written and tested
- [ ] `clean_off_uk` built and the cleaning counts are in the README
- [ ] Pull request opened

## Viva questions for your part
- **Your data and Hrithikesh's come from the same source. Why are they separate datasets?** Different products, countries, laws (14 vs 9 allergens) and owners, stored in a separate collection. The lecturer confirmed the choice.
- **Why UK and Ireland, not the whole EU?** English labels, so the comparison tests the allergen rules and not a language problem.
- **Which allergens are UK/EU-only?** Celery, lupin, molluscs, mustard and sulphites.
- **What is an upsert?** Update if the document exists, insert if it doesn't, so re-running never duplicates products.
