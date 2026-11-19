# CLAUDE.md

CS 5342 Assignment 3: a Bluesky labeler for political deepfake investment scams.

- Read `docs/IMPLEMENTATION_PLAN.md` first. It is the spec. `docs/*.pdf` are the original A2 proposal and A3 assignment.
- Label: `potential-political-investment-scam`. Applied only when all three A2 criteria hold (synthetic political likeness, financial lure + call to action, false endorsement).
- Scope: images + text only. No audio/video.
- Hard constraints:
  - Implementation lives in `policy_proposal_labeler.py`; test set in `data.csv`.
  - Keep the starter's `__init__(client, input_dir)` and `moderate_post(url) -> List[str]` signatures.
  - `pylabel/`, `test_labeler.py`, `get_post_test.py` are course starter code. Don't change their behavior.
  - Never emit labels to Bluesky during development (no `--emit_labels`).
  - Never commit `.env`. The GitHub repo is **private**: synthetic scam images (`data/images/`) are committed so cached
    verdicts reproduce byte-for-byte, but synthetic scam content must never be posted to Bluesky or anywhere public.
  - Use placeholder wallet addresses and dead domains in synthetic data.
- Style is graded: small helper functions, docstrings, meaningful names, pytest tests for signal logic.
- When we change something from the A2 policy, add it to §2 of the implementation plan.

## Evidence & reproducibility (plan §6.1)
Goal: the team writes the report and the handoff from saved artifacts, without ever rerunning anything.
- Every eval run writes a **committed** folder `results/runs/<YYYYMMDD-HHMM>_<label>/` (`manifest.json`, `decisions.jsonl`, `metrics.json`, `errors.csv`). Never edit or delete a run folder. Commit it together with the code change it measures.
- `cache/` is committed, so LLM results reproduce without an API key. Never hand-edit it.
- Any change to the policy, prompt, flag rule or term lists: bump `PROMPT_VERSION` (`labeler/llm_judge.py`) or `FLAG_RULE_VERSION` (`labeler/signals.py`), do a run before and after, add an entry to `results/ITERATION_LOG.md`, and keep plan §2 in sync.
- Figures come only from saved runs (`scripts/make_figures.py`), never from ad-hoc runs. Every number in the report cites a run ID.
- Commit eval runs from a clean tree, because `manifest.json` records the git SHA and whether the tree was dirty.
