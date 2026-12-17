# AI usage log

Permission: the module lecturer confirmed AI may be used to build the project, provided it is declared on the AI usage form.
Tool used: Claude (Anthropic). Add a row every time AI is used.

| Date | Stage | What the AI did | What we did ourselves |
|---|---|---|---|
| 11 Dec 2026 | Stage 1 for 3 members: setup and ingestion of all three datasets | Generated the project structure, config, database connection, shared API helper, allergen lists, the Open Food Facts (US and UK/Ireland) and USDA ingestion scripts, Query 1, tests, Docker Compose file, README and study notes; explained each line | Ran the code on our machines, checked the downloaded data in MongoDB, reviewed and understood each line |
| 11 Dec 2026 | Stage 2: cleaning and pipeline runner | Generated `clean.py`, `run_pipeline.py`, their tests and the team task guides; explained each line | Ran cleaning on our own datasets, checked the counts per step, reviewed the code |
| 17 Dec 2026 | Stages 3 to 6: matching, targeted USDA lookup, GLiNER extractor and keyword baseline, Query 2, Streamlit app (product check, overview, labelling page), labelling tools, evaluation (recall/precision/F1, bootstrap CI, kappa, charts), tests, README and study notes | Generated the code, tests and documentation; explained each part | [Fill in honestly after doing it, e.g. who ran which stage on real data, who labelled how many products, who wrote the interpretation] |
