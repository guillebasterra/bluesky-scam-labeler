# CS 5342 A3 — Political Deepfake Investment Scam Labeler (Team 4)

Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang

Work in progress. See [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) for the spec.

## Setup
```bash
cp .env-TEMPLATE .env   # fill in Bluesky handle, app password, Gemini API key
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python get_post_test.py  # should print "Successfully loaded post"
```

## Run
```bash
python -m scripts.make_sample_images   # build synthetic images (gitignored; downloads PD portraits)
python -m scripts.show_posts          # print every data.csv row + Stage 1 result (real rows need .env)
pytest                                # offline unit tests

python evaluate.py --label <name>     # full eval → results/runs/<YYYYMMDD-HHMM>_<name>/ (commit it)
python evaluate.py --label stage1-only --no-llm   # Stage 1 only
python -m scripts.make_figures        # PNGs in results/figures/ from saved runs only
python -m scripts.explain <id>        # one post's decision trail from the latest run
python -m scripts.compare_runs <before> <after>  # metric deltas for ITERATION_LOG.md
```

Evidence rules (plan §6.1): every eval run folder and `cache/` are committed, so results reproduce
without an API key and the report is written from saved runs only.

## Files
- `data.csv` — test set (schema in plan §5)
- `data/images/` — synthetic post images, built locally and gitignored; `SOURCES.md` lists portrait sources + licenses
- `scripts/make_sample_images.py` — builds the synthetic images
- `policy_proposal_labeler.py` — `PolicyProposalLabeler(client, input_dir)`: `moderate_post(url)`, `moderate_record(post)`, `decide`, `explain`
- `evaluate.py` — runs the eval and writes a run folder (manifest, decisions, metrics, errors)
- `labeler/llm_judge.py` — Stage 2 judge (Gemini / Ollama), retries, fallback, strict JSON
- `labeler/cache.py` — committed disk cache of Stage 2 judgments (`cache/llm/`)
- `labeler/metrics.py`, `labeler/run_artifacts.py` — metrics from decision records; run folders
- `results/runs/` — saved eval runs; `results/figures/` — report figures; `results/ITERATION_LOG.md`; `results/paid_rates.json`
- `scripts/explain.py`, `scripts/compare_runs.py`, `scripts/make_figures.py` — read saved runs only
- `labeler/loader.py` — `Post` dataclass; loaders for Bluesky URLs (images via CDN) and local `data.csv` rows
- `labeler/lexicon.py` — loads the term lists and matches phrases (whole words, normalized)
- `labeler/signals.py` — Stage 1: figure / financial / wallet / CTA signals, scope rules, flag rule
- `labeler-inputs/` — `political_figures.csv`, `financial_terms.csv`, `cta_phrases.csv`
- `docs/ANNOTATION_RUBRIC.md` — how `expected_labels` are assigned
- `scripts/show_posts.py` — loads every `data.csv` row and prints it with its Stage 1 result
- `tests/` — pytest unit tests

Starter code (`pylabel/`, `test_labeler.py`, `get_post_test.py`) is from the [course repo](https://github.com/tomrist/cs5342-fall2025/tree/main/bluesky-assign3).
