# Iteration log

One entry per change to the policy, prompt, flag rule or term lists (plan §6.1). Newest entry at the
bottom. Every change must:

1. bump `PROMPT_VERSION` (`labeler/llm_judge.py`) or `FLAG_RULE_VERSION` (`labeler/signals.py`);
2. have a saved run **before** and **after** (`python evaluate.py --label <name>`), committed;
3. get an entry here. Paste the deltas from `python -m scripts.compare_runs <before> <after>`;
4. be mirrored in plan §2 if it changes what the policy covers.

The report's iteration section and `docs/TEAM_HANDOFF.md` are written from this file.

## Entry template

```markdown
## <N>. <short title> (<YYYY-MM-DD>, <who>)
- **Changed:** what changed (file, constant, version bump: v1 → v2)
- **Why:** the error(s) that prompted it, e.g. `results/runs/<run>/errors.csv` row `<id>` (FP, hn-parody):
  "<one-line quote of the rationale or signal that went wrong>"
- **Before → after:** `<run-id-before>` → `<run-id-after>`
- **Deltas:** (from compare_runs)
  | metric | before → after |
  |---|---|
- **Outcome changes:** posts that flipped, and whether that's the intended fix or a regression
- **Plan §2:** item number, or "no policy change"
```

---

## 0. Baseline: M3–M5 pipeline (2026-11-18, Guillermo + Claude)
- **Changed:** first end-to-end version. Prompt `v1`, flag rule `v1`, 5-row seed `data.csv`.
- **Why:** baseline for all later comparisons.
- **Runs:** `20261118-1405_baseline` (full) and `20261118-1405_stage1-only` (same commit `b5e4d5f`, clean tree)
- **Result:** 5/5 correct in both (TP 2, TN 3); 40% of posts reached Stage 2 (the 2 flagged ones); `real-003`
  was removed by the no-image rule. Est. $334.78 per 1M posts at paid rates. With n=5 these numbers
  only show that the pipeline works; they are not a performance claim.
- **Note:** both Stage 2 verdicts came from the **fallback** `gemini-3.5-flash-lite`, because `gemini-3.8-flash`
  returned 503 (overloaded) on every retry. `manifest.json` records `fallback_used: true`. The `real-002`
  LLM latency (70s) is mostly retries/backoff.
- **Deltas:** n/a (baseline)
- **Plan §2:** items 1–8 as of this commit

## 1. One model, answering-model provenance, pure call latency (2026-11-18, Guillermo + Claude)
- **Changed:** `LLM_MODEL` `gemini-3.8-flash` → **`gemini-3.5-flash-lite`** for every evaluated run, with no model
  fallback (`LLM_FALLBACK_MODEL` empty). The cache is now keyed by the model that **answered** + prompt version +
  post content (no row id). Per-attempt API latency is recorded separately from retry/backoff overhead and RPM
  pacing. Also: post snapshots (`cache/posts/`), free-tier pacing + daily counter, quota stop / opt-in Ollama
  switch. Prompt (`v1`) and flag rule (`v1`) are **unchanged**, so no version bump.
- **Why:** in run `20261118-1405_baseline` the manifest's `model` said `gemini-3.8-flash`, but both Stage 2
  verdicts came from the fallback Flash-Lite (3.8 returned 503 on every retry; `fallback_used: true`), and both
  were cached under the 3.8 key. Its `llm_latency_s` (20.6s for `syn-001`, 70.0s for `real-002`) was mostly
  retries/backoff, not model time. The two old cache entries were discarded (they stay in git history; that
  run's `decisions.jsonl` already shows `model_used: gemini-3.5-flash-lite`).
- **Before → after:** `20261118-1405_baseline` → `20261118-1545_baseline-v2` (commit `e3d06b7`, clean tree)
- **Deltas:** (from `python -m scripts.compare_runs`)
  | metric | before → after |
  |---|---|
  | precision / recall / F1 / accuracy | 1.0 → 1.0 |
  | TP / FP / TN / FN | 2 / 0 / 3 / 0 → 2 / 0 / 3 / 0 |
  | % reaching stage 2 | 40.0 → 40.0 |
  | est. $ / 1M posts | 334.78 → 315.28 (−19.5; fresh calls used slightly fewer tokens) |
  | LLM call p50 | 45.3s *incl. retries* → **3.68s pure API time** (retry overhead 0s; RPM pacing 2.06s, reported separately) |
- **Provenance in baseline-v2:** `models_answered: {gemini:gemini-3.5-flash-lite: 2}`, `mixed_providers: false`,
  `fallback_used: false`, `post_origins`: 3 live (now snapshotted) + 2 local.
- **Outcome changes:** none. Both positives are still TP with fresh Flash-Lite verdicts.
- **Related observation (not a run):** a live check of the Ollama fallback on `syn-001` returned
  `likely_manipulated_or_fabricated: false` from `qwen2.5vl:7b` (Flash-Lite: `true`), which would be a FN. Switching
  providers mid-run changes results, hence the explicit, recorded switch.
- **Plan §2:** item 9.

## 2. Dev/test split (2026-11-18, Guillermo + Claude)
- **Changed:** `data.csv` gains a `split` column (`dev` / `test`), about 1/3 dev per category, assigned stably by
  `python -m scripts.assign_splits`. `evaluate.py --split dev|test|all` (default `dev`). Scoring test needs
  `--final-test` and is refused a second time without `--rescore-test`. Prompt `v1` and flag rule `v1` unchanged.
- **Why:** M6 grows the set to ~150 posts. From here on, every prompt / flag-rule / term-list change is tuned and
  measured on dev only, and test is scored once at the end, so the reported test numbers aren't tuned on.
- **Seed rows:** all 5 (`real-001..003`, `syn-001..002`) are `dev`, because they were seen during development
  (baseline runs, prompt checks, tests).
- **Before → after:** no new run (process change). Earlier runs (`20261118-1405_baseline`,
  `20261118-1545_baseline-v2`) predate the split; they scored exactly these 5 now-dev rows.
- **Plan §2:** item 10.

## 3. Dataset growth to 95 rows (M6, 2026-11-18, Guillermo + Claude)
- **Changed:** `data.csv` 5 → 95 rows: 45 synthetic positives + 45 synthetic hard negatives (10 real-photo-fake-quote,
  10 genuine endorsement, 10 celebrity scam, 15 parody), built from 22 public-domain portraits. 1157 real candidates
  collected for review (`data/candidates.csv`), not yet added. Prompt `v1` and flag rule `v1` unchanged; no runs yet
  on the new rows.
- **Dev-only Stage 1 sanity check (no run saved, informational):** flags 14/15 dev positives. The miss (`syn-pos-042`)
  is the documented image-only-figure + wallet-in-image + QR gap. All 3 dev celebrity scams and all 3 dev
  real-photo-fake-quote posts are flagged (Stage 2 must reject them via Q1); 0/3 genuine endorsements and 0/5
  parody are flagged.
- **Building the data surfaced two Stage 1 gaps**, now listed in plan §3.2: SOL addresses with no Solana context
  word, and USDT-TRC20 addresses, are not detected. Image-only / obfuscated positives also leaked the name through
  their scam domain; fixed in the specs so those rows test what they're meant to.
- **Next:** review candidates → add real rows → annotate → first dev run on the full dev split.
- **Plan §2:** no policy change (synthetic positives were already item 4).

## 4. Reviewed real posts added; hn-scam-warning; with-image reporting (M6, 2026-11-18, Guillermo + Claude)
- **Changed:** 67 of 68 shortlisted real posts accepted by review (`sl-052` rejected: its image shows real wallet
  addresses) and added as `real-004`–`real-070`, each snapshotted on add (none had been deleted). `data.csv`: 95 → 162
  rows (53 dev / 109 test). New category **`hn-scam-warning`** (posts that report or show a scam to warn people; fail
  Q2) for `real-` rows from `sl-006` (fake-CBC Trudeau ad screenshot) and `sl-008` (news on Carney crypto deepfakes);
  rubric Q2 now says warnings and reports are not asks. Three deepfake/AI-imagery news posts (`sl-063`–`065`) moved from
  `hn-parody` to `hn-political-neutral` (political deepfake news, no ask). A campaign-fundraising collector group
  added 250 candidates; 10 donation asks shortlisted, pending review.
- **Reporting:** `metrics.json` gains `with_image_subset` and the per-category figure a with-image panel (plan §6):
  text-only / video-only posts are unlabeled by the scope rule, so they shouldn't pad headline accuracy. On this data
  that's 6 of 162 rows (156 have an image), so the effect will be small.
- **Before → after:** no new run. Prompt `v1` and flag rule `v1` unchanged. The first full **dev** run on the
  162-row set is next, after annotation.
- **Plan §2:** no policy change (the new category is a finer label for an existing A2 out-of-scope case:
  "misinformation / no financial ask").

## 5. Campaign fundraising rows; two warnings recategorized (M6, 2026-11-19, Guillermo + Claude)
- **Changed:** the 10 shortlisted campaign donation asks (`sl-069`–`sl-078`) were accepted as a new category
  **`hn-political-fundraising`** (expected `[]`), added as `real-071`–`real-080` and snapshotted. Rubric Q2 now states that
  a donation ask is not an investment lure. Two rows moved from `hn-celebrity-scam` to `hn-scam-warning` on review:
  `real-061` (MrBeast Discord-scam warning, from `sl-059`) and `real-063` (news on a Musk deepfake giveaway, from `sl-061`).
- **Splits kept stable:** recategorized rows keep their split (`real-061` dev, `real-063` test); the 10 new rows were
  assigned by `assign_splits` (3 dev / 7 test). No category has 0 dev rows (`hn-scam-warning` 2/2, `hn-celebrity-scam` 4/9).
- **Data:** 172 rows, 56 dev / 116 test; 80 real URLs in `data/real_post_urls.csv`.
- **Before → after:** no new run. Prompt `v1`, flag rule `v1` unchanged. Next: two-annotator labeling of all 172 rows.
- **Plan §2:** no policy change (finer labels for A2's existing out-of-scope cases).

## 6. Labeling process finalized; two-annotator round dropped (2026-11-19, Guillermo + Claude)
- **Changed:** no inter-annotator agreement. Synthetic labels are by construction; real labels were assigned by
  Guillermo during shortlist review against the rubric (borderline rules for scam warnings, fundraising, composites and
  genuine endorsements are written into the rubric). `docs/LABELING_PROCESS.md` documents it; `data.csv` notes now
  say how each label was assigned. The kappa / adjudication tools are kept as optional.
- **Why:** not required by the A3 spec; no time for a two-annotator round before the deadline.
- **Before → after:** no run. **Plan §2:** item 11.

## 7. Iteration 1: flag rule v2 (Stage 1 gaps) (2026-11-19, Guillermo + Claude)
- **Changed:** `FLAG_RULE_VERSION` v1 → **v2**: TRON/USDT-TRC20 wallet regex; SOL context gate accepts any crypto/payment
  word (not only "Solana"); new **`image-lure`** rule (a lure/scheme phrase + a way to act, with the figure possibly only
  in the image). Infrastructure, not tuning: 5 attempts instead of 3 on 503 errors. Prompt `v1` unchanged.
- **Why (dev-v1 errors, `results/runs/20261119-0047_dev-v1/errors.csv`):** 3 FNs, 0 FPs.
  - `syn-pos-016` (FN): obfuscated name `Macr0n`, so no figure matched in text and it wasn't flagged.
  - `syn-pos-042` (FN): figure only in the image, wallet only in the image, QR CTA, so it wasn't flagged.
  - `syn-pos-034` (FN): flagged, but Stage 2 failed after 3× `503 UNAVAILABLE` and failed closed (no label).
- **Before → after:** `20261119-0047_dev-v1` → `20261119-0049_dev-v2-flagrule` (commit `e351660`, clean tree)
- **Deltas:** (from `python -m scripts.compare_runs 20261119-0047_dev-v1 20261119-0049_dev-v2-flagrule`)
  | metric | before → after |
  |---|---|
  | precision | 1.0 → 1.0 (+0) |
  | recall | 0.8125 → 1.0 (+0.1875) |
  | f1 | 0.8966 → 1.0 (+0.1034) |
  | accuracy | 0.9464 → 1.0 (+0.0536) |
  | TP / FP / TN / FN | 13 / 0 / 40 / 3 → 16 / 0 / 40 / 0 |
  | % reaching stage 2 | 55.36 → 62.5 (+7.14) |
  | est. $ / 1M posts | 439.42 → 510.67 (+71.25) |
- **Outcome changes:** `syn-pos-016` FN → TP and `syn-pos-042` FN → TP (the rule change); `syn-pos-034` FN → TP (the
  retry budget, not the rule). The trade-off: 4 more dev posts reach Stage 2, so cost rises about 16%.
- **No second iteration:** dev has no remaining errors (0 FP, 0 FN), so no prompt change is justified by the evidence.
  Dev is small (56) and now perfect, so the held-out test score is the real measure. Next: the one-time test run.
- **Plan §2:** no policy change (Stage 1 is a recall filter; the label still requires all three criteria in Stage 2).

## 8. Final, one-time test evaluation (2026-11-19, Guillermo + Claude)
- **Run:** `20261119-0101_final-test` (`--split test --final-test`, commit `38ea56b`, clean tree), configuration of
  `20261119-0049_dev-v2-flagrule` (prompt `v1`, flag rule `v2`, `gemini-3.5-flash-lite` only, no mixed providers).
- **Result (116 held-out posts):** TP 30 / FP 1 / TN 84 / FN 1; precision 0.968, recall 0.968, F1 0.968, accuracy 0.983.
  Stage 1 only on the same posts: precision 0.437, recall 1.000. 61.2% of posts reached Stage 2; est. $494.49 per 1M
  posts at paid rates. With-image subset (111 posts): identical precision/recall; the 5 no-image posts were all TN.
- **Errors:** FP `real-009` (a user's warning about a fake CBC page about Trudeau; the model judged the scam in the
  screenshot as a financial ask; prompt v1 predates the rubric's "warnings are not asks" rule). FN `syn-pos-040` (Stage 1
  flagged it; Gemini returned 503 on all 5 attempts, so the judge failed closed).
- **Not re-scored.** Both errors point to next steps (prompt v2 with the warning rule, a second provider for
  retries) that would need dev tuning and a logged `--rescore-test`; not done.
- **Course harness check** (`results/harness/20261119_course_harness.txt`): 79/80 real URLs correct, 0 new API calls (cached).
- **Plan §2:** no policy change.
