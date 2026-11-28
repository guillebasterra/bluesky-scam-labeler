# CS 5342 A3 — Political Deepfake Investment Scam Labeler (Team 4)

Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang

**Start here: [`docs/TEAM_HANDOFF.md`](docs/TEAM_HANDOFF.md)** ([PDF](docs/TEAM_HANDOFF.pdf); results, architecture, dataset, demo script). Video demo: `bash scripts/demo.sh`. written from committed runs. Spec: [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md).

## Setup
```bash
cp .env-TEMPLATE .env   # fill in Bluesky handle, app password, Gemini API key
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python get_post_test.py  # should print "Successfully loaded post"
```

## Run
```bash
python -m scripts.make_sample_images   # rebuild synthetic images (already committed; downloads PD portraits)
python -m scripts.show_posts          # print every data.csv row + Stage 1 result (real rows need .env)
pytest                                # offline unit tests

python evaluate.py --label <name>     # full eval on the dev split → results/runs/<YYYYMMDD-HHMM>_<name>/ (commit it)
python evaluate.py --label stage1-only --no-llm   # Stage 1 only
python -m scripts.make_figures        # PNGs in results/figures/ from saved runs only
python -m scripts.explain <id>        # one post's decision trail from the latest run
python -m scripts.compare_runs <before> <after>  # metric deltas for ITERATION_LOG.md
```

### Demo dashboard (local only)
```bash
streamlit run scripts/dashboard.py            # opens http://localhost:8501
# deep link that opens a post already run:  http://localhost:8501/?post=syn-pos-024
```
Three tabs: **Check a post** (any data.csv row through Stage 1 → Stage 2 → label, from saved verdicts, so it's
instant), **Try your own** (upload an image + type text; one live, uncached Gemini call if Stage 1 flags it),
and **Run the test set** (the saved final-run numbers, plus a fresh run over dev or test through
`evaluate.evaluate_row`). The LLM cache is read but never written, no run folder is saved, and nothing is posted.
Keep it local: it shows the synthetic scam images, which must never be published (so no hosted/Pages version).

### Course harness
The starter's `test_labeler.py` (unchanged) tests the starter `AutomatedLabeler`. To run the same loop on our labeler:
```bash
python run_course_harness.py labeler-inputs data/real_post_urls.csv
python run_course_harness.py --export-urls   # regenerate data/real_post_urls.csv from data.csv's real rows
```
It never emits labels (no `--emit_labels`). Stage 2 verdicts come from `cache/llm/` when cached.

### Free tier
`.env` sets `LLM_MODEL=gemini-3.5-flash-lite` (one model for all evaluated runs) and `LLM_MAX_RPM=10`.
Calls are counted per day in `cache/usage.json`. If the daily quota runs out, `evaluate.py` stops cleanly and
the next run resumes from cache; set `LLM_PROVIDER_FALLBACK=ollama` to finish on a local model instead
(recorded per post and in the manifest).

Evidence rules (plan §6.1): every eval run folder and `cache/` are committed, so results reproduce
without an API key and the report is written from saved runs only.

## Files
- `data.csv` — test set (schema in plan §5)
- `data/images/` — synthetic post images (committed; private repo, never post them) and the public-domain portraits; `SOURCES.md` lists sources + licenses
- `scripts/make_sample_images.py` — builds the synthetic images
- `policy_proposal_labeler.py` — `PolicyProposalLabeler(client, input_dir)`: `moderate_post(url)`, `moderate_record(post)`, `decide`, `explain`
- `evaluate.py` — runs the eval and writes a run folder (manifest, decisions, metrics, errors)
- `labeler/llm_judge.py` — Stage 2 judge (Gemini / Ollama), retries, fallback, strict JSON
- `labeler/cache.py` — committed disk cache of Stage 2 judgments (`cache/llm/`)
- `labeler/snapshots.py` — committed snapshots of real posts (`cache/posts/<id>/`), used if a post is deleted
- `labeler/usage.py` — RPM pacing and the daily call counter (`cache/usage.json`)
- `run_course_harness.py`, `data/real_post_urls.csv` — course harness wrapper and its URL list
- `labeler/dataset.py` — data.csv schema, dev/test split; `scripts/assign_splits.py`
- `scripts/collect_real_posts.py` → `data/candidates.csv` — real-post candidates for human review
- `data/shortlist.csv`, `scripts/add_reviewed_candidates.py` — reviewed shortlist → data.csv rows (snapshotted on add)
- `scripts/synthetic_specs.py`, `scripts/image_templates.py`, `scripts/portraits.py`, `scripts/add_synthetic_rows.py` — synthetic rows
- `docs/LABELING_PROCESS.md` — how `expected_labels` were assigned
- `scripts/dashboard.py`, `scripts/dashboard_helpers.py`, `.streamlit/config.toml` — local demo dashboard
- `scripts/export_annotation_sheet.py`, `scripts/merge_annotations.py`, `labeler/agreement.py` — **optional** blind two-annotator check (kappa, adjudication); not used for the current labels
- `docs/ANNOTATOR_INSTRUCTIONS.md`, `annotations/A.csv`, `annotations/B.csv` — one-page instructions and the blind sheets (packets with images: `annotations/packets/`, gitignored, sent privately)
- `labeler/metrics.py`, `labeler/run_artifacts.py` — metrics from decision records; run folders
- `results/runs/` — saved eval runs; `results/figures/` — report figures; `results/ITERATION_LOG.md`; `results/paid_rates.json`
- `scripts/explain.py`, `scripts/compare_runs.py`, `scripts/make_figures.py`, `scripts/run_tables.py` — read saved runs only
- `scripts/demo.sh`, `scripts/judge_live.py` — video demo (cached steps + one live uncached Gemini call); `scripts/export_handoff_pdf.py` — TEAM_HANDOFF.md → PDF
- `labeler/loader.py` — `Post` dataclass; loaders for Bluesky URLs (images via CDN) and local `data.csv` rows
- `labeler/lexicon.py` — loads the term lists and matches phrases (whole words, normalized)
- `labeler/signals.py` — Stage 1: figure / financial / wallet / CTA signals, scope rules, flag rule
- `labeler-inputs/` — `political_figures.csv`, `financial_terms.csv`, `cta_phrases.csv`
- `docs/ANNOTATION_RUBRIC.md` — how `expected_labels` are assigned
- `scripts/show_posts.py` — loads every `data.csv` row and prints it with its Stage 1 result
- `tests/` — pytest unit tests

Starter code (`pylabel/`, `test_labeler.py`, `get_post_test.py`) is from the [course repo](https://github.com/tomrist/cs5342-fall2025/tree/main/bluesky-assign3).
