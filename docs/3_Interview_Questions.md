# Allergen Data Audit: Interview and Viva Questions

*Updated: Stage 1, 3-person version (11 Dec 2026). ⭐⭐⭐ must know, ⭐⭐ likely, ⭐ good to know*

## Project design

**⭐⭐⭐ Why three datasets?**
Each of the three members owns one dataset of at least 2,000 records: Open Food Facts US (the data being audited),
USDA Branded Foods (an independent manufacturer source for the same US barcodes) and Open Food Facts UK/Ireland
(the same audit under the 14 UK/EU allergen rules).

**⭐⭐⭐ Datasets 1 and 3 both come from Open Food Facts. Why are they separate datasets?**
They contain different products, sold in different countries, labelled under different laws (9 US allergens against
14 UK/EU allergens), acquired by different members into different collections. We confirmed the choice with the
lecturer and list it as a limitation.

**⭐⭐ Why UK and Ireland rather than all of the EU?**
English labels. Our NER model and keyword baseline work best on English text, so the US vs UK comparison tests the
allergen rules, not a language problem.

**⭐⭐ What new question does the third dataset add?**
Whether tags are less reliable for the five UK/EU-only allergens (celery, lupin, molluscs, mustard, sulphites),
which are rarer words the tagging parser may miss.

## Tool choices

**⭐⭐⭐ Why MongoDB and not PostgreSQL?**
All three APIs return nested JSON whose fields vary between products. MongoDB stores each response as a document
without a fixed schema, so we keep raw data unchanged and design the clean structure later.

**⭐⭐⭐ What is an upsert and why use it?**
"Update if it exists, insert if not" in one operation (`replace_one(filter, doc, upsert=True)`). Re-running ingestion
updates products instead of duplicating them.

**⭐⭐ Why barcode as `_id` for Open Food Facts but FDC ID for USDA?**
Each is the unique key in its own source. USDA can list more than one record per barcode (different submissions),
so the FDC ID is safer as `_id`; the barcode stays in `raw.gtinUpc` for matching.

**⭐⭐ Why Docker?**
All three members and the marker start the same MongoDB version with `docker compose up -d`.

**⭐⭐ Why a shared `http_utils.get_json`?**
Three scripts call APIs. Putting retries and error handling in one function avoids repeating code (DRY) and means a
fix helps all three.

## The APIs

**⭐⭐⭐ How did you respect each API's limits?**
Open Food Facts: custom User-Agent, 100 products per page, 7 s between pages (limit 10 searches a minute).
USDA: personal API key in `.env`, 200 per page, 4 s between pages (limit 1,000 requests an hour).

**⭐⭐ USDA search needs a search word. How did you get a broad sample?**
We searched ten common food types in turn (snack, cereal, cookie...) until 2,000 distinct foods were stored. Upserts
on FDC ID remove overlaps between searches. Limitation: the sample depends on the chosen words.

**⭐⭐ What happens if an API fails?**
Three attempts with growing waits, then `ApiError` stops the run with a clear message, never continuing silently.

## Data handling

**⭐⭐⭐ Why store raw data before cleaning?**
An audit trail: cleaning can be rerun without calling the APIs again, and anyone can check what the source said.

**⭐⭐ Why store `acquired_at` and `region`?**
The sources change daily, so the timestamp records which version we used. `region` labels the rules each product
falls under.

**⭐⭐ What problem do you expect when matching barcodes?**
Different lengths: Open Food Facts often stores 13 digits with a leading zero, USDA 12 to 14. We normalise by removing
leading zeros before matching.

## Queries and testing

**⭐⭐⭐ Explain Query 1 and its weakness.**
It finds products whose ingredients contain the word "milk" (regex, word boundaries, ignore case) but whose tags lack
`en:milk`. It also flags "coconut milk", so it is a baseline the AI must beat.

**⭐⭐⭐ How did you test without internet or Docker?**
`mongomock` gives an in-memory MongoDB and fake session classes pretend to be the APIs. 11 tests cover duplicates,
missing IDs, target limits, the UK-to-Ireland switch, API failure and database failure.

## Stage 2: cleaning and teamwork (added 11 Dec 2026)

**⭐⭐⭐ How did three people's work become one project?**
One GitHub repo (each person's branch merged through reviewed pull requests), one shared MongoDB Atlas database (same
`MONGO_URI` for everyone), and `run_pipeline.py`, which runs every stage in order on all three datasets.

**⭐⭐⭐ What cleaning steps did you apply, and how do you prove no record was lost silently?**
Remove records with no barcode, remove stubs with no ingredient text, remove duplicate barcodes. Each step's count is
logged and saved in `cleaning_reports`, and raw minus clean always equals the sum of the removed counts (a test checks
it).

**⭐⭐⭐ Why normalise barcodes?**
Open Food Facts often stores a 13-digit code with a leading zero; USDA stores 12 to 14 digits. Keeping digits only
and removing leading zeros makes the same product match across sources.

**⭐⭐ Why keep the newest USDA record for a duplicate barcode?**
USDA can hold several submissions of one product over time. The newest reflects the current label.

**⭐⭐ Why does cleaning empty and rebuild the clean collection?**
The clean data is fully derived from raw, so rebuilding guarantees it always matches the current code and never
duplicates. The raw data is untouched.

**⭐⭐ Why prefer `ingredients_text_en` for UK/Ireland products?**
Some products have several languages. English text keeps the comparison with US products fair for the model.

**⭐⭐ Why do listed allergens depend on the region?**
The same tag means different things under different laws: `en:celery` is a declared allergen under UK/EU rules but not
under the US list.

**⭐ Why MongoDB Atlas for the team but Docker for the marker?**
Atlas puts everyone's data in one place while we build. Docker lets anyone reproduce everything locally from the code
alone.

---

# Stages 3 to 6 (17 Dec 2026)

## Matching
**⭐⭐⭐ How do you match products across Open Food Facts and USDA?**
By barcode. Both cleaners normalise it (digits only, leading zeros removed) and use it as `_id`, so a match is the
same `_id` in both collections. A Python set makes each check instant.

**⭐⭐ Your first USDA download barely overlapped with OFF. What did you do?**
A word search returns random products. We added a targeted lookup: search USDA for each OFF barcode and keep only exact
barcode matches, pausing 3.7 s per call to stay under 1,000 requests an hour.

**⭐ What is Jaccard similarity and why use it?**
Shared words ÷ all words. It shows how close the volunteer text is to the manufacturer text, cheaply and transparently.

## The AI component
**⭐⭐⭐ What is GLiNER and why did you choose it?**
A zero-shot named-entity recognition model: we describe the entity types in plain English and it finds them without
training. We have no labelled training data, it is Apache-2.0 licensed, and the small version runs on a laptop CPU.

**⭐⭐⭐ Why do you need a baseline?**
A score alone means nothing. If a keyword list gets 90% recall, a model with 85% is worse, however clever. We compare
against the existing tags and a keyword list on the same labelled products.

**⭐⭐⭐ How does your mismatch flag work?**
Allergens GLiNER finds in the text, minus the allergens in the tags. If anything is left, `mismatch` is true and the
app shows a warning.

**⭐⭐ What are the decoy labels?**
Extra types like "plant-based milk alternative". They give look-alikes such as coconut milk a better label than
"dairy", reducing false alarms. Decoy results are never counted as allergens.

**⭐⭐ Why split the ingredient text into chunks?**
GLiNER reads about 384 tokens at once. We split at commas so no ingredient is cut in half.

**⭐⭐ Why store spans above 0.3 if the threshold is 0.5?**
Running the model is the slow part. Storing weaker spans lets us test other thresholds in evaluation without re-running.

**⭐⭐ Why is the prediction `_id` "us:barcode" and not just the barcode?**
The same product can be sold in the US and the UK and is judged under different allergen rules, so it needs one
prediction per region.

**⭐ What are GLiNER's limitations here?**
It was not trained on food labels, can confuse similar words, inherits typing/OCR errors in the text, and works best in
English.

## MongoDB
**⭐⭐⭐ Explain Query 2.**
`find({"region": "us", "categories": "en:snacks", "mismatch": True})` sorted by confidence. `categories` is an array,
and MongoDB matches a value inside it directly.

**⭐⭐ Explain your aggregation pipeline.**
`$match` mismatched products, `$unwind` categories into one row each, `$group` and count, `$sort` descending, `$limit` 10.
It's the MongoDB version of SQL `GROUP BY ... ORDER BY ... LIMIT`.

**⭐⭐ How does the app return results in under two seconds?**
It reads stored predictions (the model isn't run live) and there is an index on `barcode`, so MongoDB jumps straight
to the document.

## App
**⭐⭐⭐ What happens if a user types letters or nothing?**
`validate_barcode` rejects it before any database query and shows a message. Tests cover empty, letters, too short and
too long.

**⭐⭐ Why is the logic in `app_logic.py` and not in `app.py`?**
So it can be tested with pytest without a browser. `app.py` only does layout.

**⭐⭐ Why does the labelling page hide the typed text and AI answer?**
The typed text is what we're testing, and seeing the AI's answer would bias the labeller. The answer key must come from
the photo.

## Evaluation
**⭐⭐⭐ Precision vs recall, and which matters more here?**
Precision: of what we flagged, how much was right. Recall: of what was really there, how much we found. Recall matters
more, because a missed allergen can cause a reaction; a false alarm only causes caution.

**⭐⭐⭐ Where does your ground truth come from?**
Hand labels made from the label photos on Open Food Facts, not the typed text. "May contain" is labelled separately and
left out of the main score; unreadable photos are excluded.

**⭐⭐⭐ What is Cohen's kappa?**
Agreement between two labellers beyond what chance would give: (observed − expected) / (1 − expected). 1 is perfect,
0 is chance. We compute it on the shared products for each allergen yes/no decision.

**⭐⭐ Why a bootstrap confidence interval?**
With 150 products per region, one recall number looks more certain than it is. Resampling the products 1,000 times
shows the range the true recall probably sits in.

**⭐⭐ What does the threshold sweep show?**
How recall and precision trade off as GLiNER's confidence threshold changes, so we can choose a safety-first setting.

**⭐⭐ Micro vs macro average?**
Micro adds up all counts across allergens, so common allergens weigh more. Macro averages per-allergen scores equally.
We report micro overall plus every allergen separately, because rare allergens have very few examples.

**⭐ What if the AI doesn't beat the tags?**
That's still a finding: it would mean crowdsourced tags are more reliable than expected. The plan says we did not
assume the AI would win.

**⭐⭐⭐ The Open Food Facts search API failed during acquisition. How did you handle it?**
We diagnosed it with a single test request: search failed but single-product lookup returned HTTP 200. So the code
tries three search services in turn, and for US products we switched to looking up each USDA barcode on Open Food
Facts. A 404 means "not in Open Food Facts" and is counted, not retried. A side effect is that every US product has a
USDA match, which strengthens the cross-source comparison. We report this as a change from the plan.
