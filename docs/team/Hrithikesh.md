# Task Guide: Hrithikesh Manthuri (26162270)

**Allergen Data Audit, H9PAI.** Role: Dataset 1 (Open Food Facts, United States) and team coordinator.

{{SHARED}}

## Your tasks, in order

### Task 1: Create the shared GitHub repository (do this first, today)
**Why:** Durga and Shain can't start until the code is somewhere they can download it.

1. Unzip `allergen-data-audit.zip` and open the folder in VS Code.
2. Create a **private** GitHub repo called `allergen-data-audit`.
3. Push the code:
   ```powershell
   git init
   git add .
   git commit -m "Stage 1: project setup and ingestion for all three datasets"
   git branch -M main
   git remote add origin https://github.com/hrithikesh-goud/allergen-data-audit.git
   git push -u origin main
   ```
4. In GitHub, go to Settings, then Collaborators, and **add Durga and Shain**.
5. Send them their task guides and the repo link.

**Check:** run `git status`. It should not list `.env`.

### Task 2: Set up and test on your laptop
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # put your email in OFF_USER_AGENT
docker compose up -d
pytest                          # expect: 21 passed
```

### Task 3: First demo, 100 US products and Query 1
```powershell
python -m src.ingest_off --region us --max-products 100
python -m src.queries --region us
```
**Expected:** the log ends with `raw_off_us now holds 100 products`, and Query 1 lists products that mention milk but aren't tagged `en:milk`.

**Your check:** run the ingestion again. The count must stay at 100, which proves the upsert works.

### Task 4: Full Dataset 1 download
```powershell
python -m src.ingest_off --region us --max-products 2000
```
Takes about 3 minutes. Record in the README:
- access date and time
- pages fetched, products received, saved and skipped (from the last log line)

### Task 5: Update the project plan for 3 people
The plan PDF still says 2 people. Update section 1.3 (objectives: three datasets), 1.4 (the research question now adds US vs UK/EU rules), 2 (add a third dataset column) and 11 (next tasks for three people). Ask Claude for the new text.

### Task 6: Create the shared team database (MongoDB Atlas)
**Why:** with Docker, each person's data stays on their own laptop. A shared Atlas database puts all three collections in one place, so the joint stages (matching, AI, app) can use everything.
1. Create a free **M0** cluster at https://www.mongodb.com/atlas (region: Ireland or London).
2. Under Database Access, add a user for each of you. Under Network Access, each person adds their own IP.
3. Send each teammate their connection string **privately** (not on GitHub or in a group chat screenshot).
4. Everyone puts it in `MONGO_URI` in their own `.env`. No code changes are needed.

### Task 7: Stage 2, clean your dataset
```powershell
python -m src.clean --dataset us
```
It prints how many records each step removed (no barcode, no ingredients, duplicate barcode) and saves the counts in `cleaning_reports`. Copy the numbers into the README. When all three datasets are downloaded, `python -m src.run_pipeline` cleans everything in one go.

### Task 8: Coordination (ongoing)
- Run a 15-minute check-in twice a week: what's done, what's blocking.
- Review Durga's and Shain's pull requests.
- Keep the README status table up to date.

## Done when
- [ ] Repo created and both teammates added
- [ ] `pytest` shows 21 passed on your laptop
- [ ] `raw_off_us` holds 2,000 products and the counts are in the README
- [ ] Plan updated for 3 people
- [ ] Shared Atlas database created and teammates connected
- [ ] `clean_off_us` built and the cleaning counts are in the README
- [ ] AI usage log row added

## Viva questions for your part
- **Why is the barcode the `_id`?** Running the ingestion again updates products instead of duplicating them, and it's the key we use to match USDA records.
- **How did you respect the API's limits?** A custom User-Agent, 100 products per page, and 7 seconds between pages to stay under 10 searches a minute.
- **Why store raw data before cleaning?** It's an audit trail: cleaning can be re-run without calling the API again.
