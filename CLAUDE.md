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
  - Never commit `.env`. Synthetic scam content stays local; never post it to Bluesky.
  - Use placeholder wallet addresses and dead domains in synthetic data.
- Style is graded: small helper functions, docstrings, meaningful names, pytest tests for signal logic.
- When we change something from the A2 policy, add it to §2 of the implementation plan.
