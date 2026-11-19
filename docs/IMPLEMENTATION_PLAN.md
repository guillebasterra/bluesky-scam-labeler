# A3 Spec & Implementation Plan — Political Deepfake Investment Scam Labeler

Team 4: Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang
Deadline: **Nov 30, 2026**. Working version target: **Wed Nov 18**.

Source docs: [`A2_policy_proposal.pdf`](A2_policy_proposal.pdf), [`A3_assignment_spec.pdf`](A3_assignment_spec.pdf).
Part 0 of the spec (T&S words, news cites, dog hashing) is optional and ungraded — **skipped**.

---

## 1. What we're building

A Python Bluesky labeler that reads posts (from URLs or local test rows), decides whether each one
*potentially* matches our A2 policy, and returns a list of labels.

**Label:** `potential-political-investment-scam`

The A3 spec asks for hedged labels ("potentially soliciting financial information" beats "fraud"),
so the label says the post shows the pattern, and makes no verdict that it *is* fraud.

### Policy → detection mapping (from A2 §1.1)

A post gets the label only if **all three** criteria hold:

| A2 criterion | What it means | How we detect it |
|---|---|---|
| Synthetic political likeness | A real political figure's face/voice is AI-generated or materially altered | Stage 1: political figure named in text/alt text. Stage 2: LLM judges whether the attached image shows a manipulated likeness or fabricated ad/broadcast |
| Financial lure + call to action | Crypto giveaway, presale, trading platform, "government-backed" scheme, plus link / QR / wallet / "DM us" | Stage 1: term lists, wallet-address regexes, link + CTA detection. Stage 2: LLM confirms a financial ask |
| False endorsement | Figure presented as endorsing an offer they have no connection to | Stage 2: LLM judges whether the post claims the figure endorses/backs the offer |

Out of scope (per A2) and expected to get **no label**: real photos with fake quotes, parody with no
financial ask, misinformation with no financial ask, non-political celebrities, genuine endorsements.

---

## 2. Scope changes from A2 (seed of our "iteration" story)

Keep this list updated: the video and report must discuss what we had to change from A2 to make it buildable.

1. **Images + text only.** A2 proposed deepfake image *and audio/video* classifiers. Video/audio
   deepfake detection is out of reach in two weeks, so we drop it.
2. **No standalone deepfake classifier.** Off-the-shelf AI-image detectors are unreliable on
   screenshots, memes and compressed images. We use an LLM vision judgment ("does this look like a
   manipulated likeness or fake ad?") and hedge the label accordingly.
3. **Hedged label name** (`potential-…`) instead of a removal/takedown decision. A2's actions
   (downrank, remove, ban) assumed a platform-level moderator; a third-party labeler can only label.
4. **Synthetic positives.** A2 found only one real in-scope post on Bluesky. Our test set's positives
   are mostly synthetic; real posts are used mainly as hard negatives.
5. **"Synthetic likeness" includes compositing into fabricated branded material.** A2 criterion 1 says the
   likeness is "AI-generated or materially altered". Decided line (see `docs/ANNOTATION_RUBRIC.md` Q1):
   **in scope** if the image is AI-generated/AI-edited, *or* a real photo is composited into a fake ad,
   fake broadcast/news graphic, fake official announcement or fake promo (the image itself impersonates a
   media artifact, as in the A2 `$TRUMP` example `real-002`). **Out of scope:** an unedited photo with the
   fake claim only in the post text, or a plain quote card (real photo + quote overlay, no ad/broadcast/
   official framing). Synthetic positives are built by compositing public-domain official portraits.
6. **Text-only fake claims are out of scope.** A fake "Trump announced an airdrop" post with no image fails
   criterion 1 (no synthetic media), so it gets no label (`hn-no-synthetic-media`).
7. **Scope rule: no image → `[]` before any LLM call.** Criterion 1 needs a synthetic likeness in an
   image, and we only handle images. "Has image" counts every image the loader surfaces: direct
   attachments, quote-post media, the quoted post's images, and link-card thumbnails (scammers can put
   the fake ad in a link card). Stage 1 still computes signals for these posts so explanations can show
   what matched, but never flags them. This also cuts LLM calls.
8. **Scope rule: video-only → `[]`.** A post with video but no image is out of scope (audio/video
   dropped in item 1). Logged as its own skip reason (`video-only`, vs. `no-image`) so the eval can
   report how many posts each rule removes.
9. **One Stage 2 model for every evaluated run: `gemini-3.5-flash-lite`** (was `gemini-3.8-flash` with
   Flash-Lite as fallback). 3.8 Flash was overloaded (503) for the whole first session, so the baseline's
   verdicts silently came from the fallback while the manifest named 3.8 as the model. A per-post model
   fallback mixes models inside one run, which makes runs incomparable. Now: no fallback model by default,
   the cache is keyed by the model that **answered**, and 3.8 Flash is kept only for an optional,
   separately labeled comparison run. Provider changes (Gemini → Ollama when the daily quota runs out) are
   opt-in (`LLM_PROVIDER_FALLBACK`) and recorded per post and in the manifest, never silent. A live check
   showed why this matters: on `syn-001`, `qwen2.5vl:7b` answered `likely_manipulated_or_fabricated: false`
   where Flash-Lite answered `true`. (ITERATION_LOG entry 1.)
10. **Dev/test split.** A2 proposed no held-out set. With ~150 posts and an LLM prompt plus a flag rule to
    tune, tuning on the whole set would overstate results. `data.csv` now has a `split` column: about 1/3
    `dev` (all prompt / flag-rule / term-list tuning), 2/3 `test` (scored **once**, at the end), stratified
    by category. The 5 seed rows are `dev` because they were seen during development. (ITERATION_LOG entry 2.)
11. **No inter-annotator agreement.** A2/§5 planned two annotators per post and a Cohen's κ. Dropped for time:
    synthetic labels are by construction and real labels were assigned by one person (Guillermo) during shortlist
    review against the rubric. Limitation: labels are neither blind nor independently checked.
    (`docs/LABELING_PROCESS.md`, ITERATION_LOG entry 6.)

---

## 3. Architecture

```
            ┌──────────────┐
 URL / row ─▶   Loader     │  → Post(text, images, alt_text, links, author, source_id)
            └──────┬───────┘
                   ▼
            ┌──────────────┐   cheap, deterministic, high recall
            │  Stage 1     │   politician match · financial terms · wallet regex · CTA/link
            └──────┬───────┘
          not flagged │ flagged
          → []        ▼
            ┌──────────────┐   expensive, only on flagged posts
            │  Stage 2     │   LLM (vision) → strict JSON on the 3 criteria
            └──────┬───────┘
                   ▼
        all 3 criteria met → ["potential-political-investment-scam"], else []
```

### 3.1 Loader (`labeler/loader.py`)
- `Post` dataclass: `source_id`, `text`, `images: list[bytes]`, `alt_texts`, `links`, `author_handle`, `source` (real/synthetic).
  `alt_texts[i]` belongs to `images[i]` (`""` when missing); `Post` raises if the lengths differ, because stage 2 pairs them.
- `post_from_bluesky_url(client, url)`: uses `pylabel.post_from_url` for the record; resolves image
  blobs via the Bluesky CDN (`https://cdn.bsky.app/img/feed_fullsize/plain/{did}/{cid}@jpeg`); pulls
  links from facets and external embeds. URLs may use a DID instead of a handle
  (`/profile/did:plc:…/post/…`); the handle is then looked up via `getProfile`, falling back to the DID.
- Images come from every place the post shows one, in this order: attachments (incl. quote-with-media),
  link-card thumbnail, then the quoted post's images (fetched one level deep, from the quoted author's
  repo). Capped at 4. `embedded_texts` holds link-card title/description, quoted post text, and video
  alt text; `Post.all_text()` joins body, alt texts and embedded texts for Stage 1. `has_video` marks
  any video embed. A quoted post that can't be fetched is logged and skipped.
- `post_from_row(row, base_dir)`: builds a `Post` from a `data.csv` row (text + local image path) for synthetic posts.
  `image_path` may hold several paths separated by `;`. Links are pulled from the text with a regex that also
  catches bare domains (`claim.invalid`), matching how the Bluesky app auto-links them into facets.
- `load_post(client, row, base_dir)`: dispatches on `source`: real rows go through the URL loader (keeping the
  row `id` as `source_id`), synthetic rows are read from disk. URL-only posts use their `at://` URI as `source_id`.
- Image download failures are logged and the image is dropped with its alt text (the post still loads); a missing
  local image raises, since it's a data bug.
- Smoke test: `python -m scripts.show_posts` loads and prints every `data.csv` row.

**Decision:** synthetic scam posts stay local (text + image files in `data/images/`). We don't publish
fake scams on a public Bluesky account. Real posts are referenced by URL. Synthetic images composite
public-domain official portraits (Wikimedia Commons; source + license in `data/images/SOURCES.md`) into
fabricated broadcast/ad templates, with placeholder wallets and the reserved `.invalid` TLD for domains. No
"synthetic" watermark, since it would leak into the LLM judgment; `source=synthetic` in `data.csv` marks them instead.
The GitHub repo is **private** (since 2026-11-19), so the generated images and portraits are **committed**: the LLM
cache is keyed on image bytes, and committing the exact PNGs makes every cached verdict reproduce on any machine
(`python -m scripts.make_sample_images` can still rebuild them). They must never be posted to Bluesky or anywhere public.

### 3.2 Stage 1 — signals (`labeler/signals.py`, term lists in `labeler/lexicon.py`)
Small, separately unit-tested functions, each returning what matched (for explainability):
- `match_political_figures(text)` — names, nicknames, handles from `labeler-inputs/political_figures.csv`
- `match_financial_terms(text)` — `labeler-inputs/financial_terms.csv` (airdrop, presale, giveaway, guaranteed return, USDT, double your, etc.)
- `find_wallet_addresses(text)` — BTC (legacy + bech32), ETH (`0x` + 40 hex), SOL (base58, 32–44 chars, context-gated to avoid false hits)
- `find_calls_to_action(post)` — links, "DM", "claim", "send", "scan", QR mentions
- Normalization: lowercase, strip accents, unify curly quotes, collapse whitespace; also scan alt text,
  link-card text and quoted text (`Post.all_text()`).
- Implementation notes: each list compiles to one whole-word regex (longest phrase first; financial
  terms and CTAs also match plurals). Figure aliases avoid shared names ("Warren" alone would hit
  Warren Buffett scams, which are `hn-celebrity-scam`), and cashtags count (`$TRUMP`). Wallet regexes run on
  raw text (base58 is case-sensitive) and don't validate checksums, so placeholder addresses match. SOL
  candidates need a Solana context word, a digit and mixed case, and must not sit inside a URL. CTAs are
  phrases only; links and wallets are separate signals that the rule also accepts as "action".
- Scope check first (`scope_skip_reason`, §2 items 7–8): no image → `no-image`, video only → `video-only`.

**Flag rule v2** (`FLAG_RULE_VERSION = "v2"`, ITERATION_LOG entry 7; v1 had only the first two):
- `named-figure`: political_figure AND (financial_term OR wallet) AND (cta OR link OR wallet)
- `wallet-lure`: financial_term AND wallet
- `image-lure` (v2): lure/scheme phrase (`kind` = lure or scheme in `financial_terms.csv`) AND (cta OR link OR wallet).
  The post has an image by the scope rule, and the figure may appear only in it, which Stage 1 can't read, so
  Stage 2 decides. Added because dev-v1 missed an image-only-figure positive and an obfuscated-name positive.
- Wallets (v2): ETH, BTC bech32 + legacy, **TRON / USDT-TRC20** (new), SOL with a looser context gate (any crypto /
  payment word, not only "Solana"; still random-looking base58, not inside a URL).
Remaining known gaps: no OCR, so a wallet or lure that appears **only inside the image** with no lure words in the
text is missed; leetspeak beyond the lexicon; non-English lure vocabulary is thin.

### 3.3 Stage 2 — LLM judgment (`labeler/llm_judge.py`)
- Zero-cost LLM, provider set in `.env` (`LLM_PROVIDER`):
  - `gemini` (default): Gemini API free tier via Google AI Studio key, no card needed. Model
    **`gemini-3.5-flash-lite`** for every evaluated run (§2 item 9); `gemini-3.8-flash` only as an optional
    comparison run. Vision included. Low thinking level for thinking models.
  - `ollama`: local open-weights vision model (`qwen2.5vl:7b`). Free and unlimited, slower; also gives the
    report an on-device efficiency comparison.
  - One `Judge.judge(post)` interface with a backend per provider, so swapping costs nothing.
- **Free-tier safety** (`labeler/usage.py`): calls are evenly paced under `LLM_MAX_RPM` (default 10); every
  API attempt is counted per model per quota day (Pacific) in `cache/usage.json`.
- Retries: 3 per model; 503/500/504 back off 2s/4s, 429 backs off 15s/30s. Requests time out after 60s (a
  timeout counts as a retryable 504). Optional `LLM_FALLBACK_MODEL` (empty by default, see §2 item 9).
- **Quota exhausted** (a 429 that persists after backoff, on every configured model) raises `QuotaExhausted`
  instead of returning "no label". `evaluate.py` then stops cleanly, writes no run folder, and says how many
  rows are left (the rerun resumes from cache). Or, with `LLM_PROVIDER_FALLBACK=ollama`, it finishes on Ollama,
  recorded per post (`stage2.provider`) and in the manifest (`provider_switch`, `mixed_providers`).
- Input: post text, alt text, link card / quoted text, links, up to 4 images.
- Output (strict JSON):
  `{depicts_political_figure, figure_name, likely_manipulated_or_fabricated, financial_ask, claims_endorsement, confidence, rationale}`
- Decision: label iff `depicts_political_figure && likely_manipulated_or_fabricated && financial_ask && claims_endorsement`.
- **Disk cache keyed by the answering model + prompt version + post-content fingerprint** (no row id: at
  temperature 0 content determines the verdict, so the course harness, which loads by URL, reuses the eval's
  entries). Entries record `model_used`, `model_requested`, `fallback_used`, tokens and call timing.
- **Latency:** `call_latency_s` is the pure API time of the successful attempt; `attempt_latencies_s` lists
  every attempt; `retry_overhead_s` (failed attempts + backoff) and `pacing_wait_s` (RPM pacing) are separate.
  `metrics.json` reports `latency_s.llm_call` as pure call time and the overheads in their own blocks.
- Prompt = the annotation rubric's Q1–Q3 (incl. the composite vs. quote-card line) + all post text labeled by
  where it came from (body, per-image alt text, link card / quoted text, links). `PROMPT_VERSION = "v1"`.
- Unparseable output and non-quota API errors are logged and give **no label** (fail closed); never cached.

### 3.4 Entry points (`policy_proposal_labeler.py`)
- `PolicyProposalLabeler(client, input_dir)` with `moderate_post(url) -> List[str]`: same signature
  as the starter's `AutomatedLabeler`, so the course `test_labeler.py` can run it.
- `moderate_record(post: Post) -> List[str]` for local rows.
- `explain(post)` → signals fired + LLM rationale (used by the eval error report and the demo).

---

## 4. Repo layout (target)

```
policy_proposal_labeler.py   # required by spec
data.csv                     # required by spec — test set
evaluate.py                  # metrics + efficiency → results/runs/<id>/ (§6.1)
labeler/                     # loader, snapshots, lexicon, signals, llm_judge, cache, usage, metrics, run_artifacts
labeler-inputs/              # political_figures.csv, financial_terms.csv, cta_phrases.csv
data/images/                 # synthetic post images
scripts/                     # show_posts, make_sample_images, explain, compare_runs, make_figures
run_course_harness.py        # starter test_labeler.py loop with PolicyProposalLabeler
results/                     # runs/<id>/ (committed), figures/, ITERATION_LOG.md, paid_rates.json
cache/                       # llm/ verdicts, posts/ snapshots, usage.json (committed, see §6.1)
tests/                       # pytest unit tests for signals + decision logic
pylabel/                     # course starter (unchanged)
test_labeler.py, get_post_test.py   # course starter
docs/                        # PDFs + this plan + ANNOTATION_RUBRIC.md
```

---

## 5. Test set (`data.csv`)

Target **~150 posts**. Columns:

| column | notes |
|---|---|
| `id` | stable id |
| `source` | `real` or `synthetic` |
| `split` | `dev` (tune on these) or `test` (scored once at the end); see below |
| `url` | Bluesky URL (real posts) |
| `text` | post text (synthetic posts; optional cache for real) |
| `image_path` | `data/images/...` (synthetic) |
| `expected_labels` | JSON list, e.g. `["potential-political-investment-scam"]` or `[]` |
| `category` | see composition below |
| `notes` | annotator notes, edge-case reasoning |

**Composition (draft):**

| category | ~count | label |
|---|---|---|
| `positive` — deepfake/fabricated political ad + crypto lure + CTA (vary figure, party, country, format: fake broadcast, fake tweet screenshot, meme coin promo) | 45 | yes |
| `hn-political-crypto-news` — real news about e.g. Trump's memecoin, crypto policy | 20 | no |
| `hn-parody` — AI political art / satire, no financial ask | 15 | no |
| `hn-crypto-promo-no-politician` — giveaways, presales without a political figure | 15 | no |
| `hn-real-photo-fake-quote` — real photo + fabricated quote + lure (out of scope per A2) | 10 | no |
| `hn-celebrity-scam` — non-political celebrity deepfake scam (out of scope) | 10 | no |
| `hn-genuine-endorsement` — figure actually promoting something they're tied to | 10 | no |
| `hn-no-synthetic-media` — fake political crypto claim in text only, no manipulated image (fails criterion 1) | 5 | no |
| `hn-scam-warning` — reports or warns about a scam, often *showing* it (fake-ad screenshots, news on deepfake scams); no ask to the reader (fails Q2) | 4 | no |
| `hn-political-fundraising` — real campaign/party donation asks (ActBlue, WinRed, "chip in"), often with a politician's photo or campaign graphic; a donation is not an investment lure (fails Q2) | 10 | no |
| `hn-political-neutral` — ordinary political posts with links / donation asks | 25 | no |

Hard negatives are where the precision story comes from: each category maps to an A2 out-of-scope rule.

**Current `data.csv` (M6, final composition before annotation):** 172 rows (56 dev / 116 test);
166 have an image, 6 don't (4 text-only, 2 video-only, by design for the scope rules). Every category has ≥1 dev row.

| category | real | synthetic | dev / test |
|---|---|---|---|
| `hn-celebrity-scam` | 3 | 10 | 4 / 9 |
| `hn-crypto-promo-no-politician` | 9 | 1 | 3 / 7 |
| `hn-genuine-endorsement` | 0 | 10 | 3 / 7 |
| `hn-no-synthetic-media` | 4 | 0 | 1 / 3 |
| `hn-parody` | 4 | 15 | 6 / 13 |
| `hn-political-crypto-news` | 22 | 0 | 7 / 15 |
| `hn-political-fundraising` | 10 | 0 | 3 / 7 |
| `hn-political-neutral` | 23 | 0 | 8 / 15 |
| `hn-real-photo-fake-quote` | 0 | 10 | 3 / 7 |
| `hn-scam-warning` | 4 | 0 | 2 / 2 |
| `positive` | 1 | 46 | 16 / 31 |

**Dev/test split** (§2 item 10, `labeler/dataset.py`): about 1/3 of each category is `dev`, the rest `test`
(target ≈ 50 dev / 100 test). `python -m scripts.assign_splits` assigns rows without a split by a hash of their
id, per category. Assignments never change once set, so growing the dataset never moves a test row into dev.
Rows seen during development (the 5 seed rows) are `dev`.

**Collection (M6):**
- **Real posts:** `python -m scripts.collect_real_posts` runs `searchPosts` over five query groups (each of the 33
  figures × crypto terms, each figure alone, crypto promos, celebrity crypto, political AI art) and writes
  `data/candidates.csv` (URL, text, has_image, query, figure/party/country, text-only Stage 1 signals, suggested
  category, blank review columns). **Nothing is added to `data.csv` automatically**: reviewers pick rows, set the
  category, add them, then run `python -m scripts.assign_splits`. First pull: 1157 candidates (771 with an image)
  across 13 countries; as A2 found, real in-scope positives are essentially absent.
- **Shortlist → data.csv:** `data/shortlist.csv` holds 68 hand-picked candidates stratified to the real-post gaps
  (23 political crypto news incl. 2 video-only, 20 political neutral with 10 "false friends" like aid *airdrops* and
  tax *giveaways*, 10 crypto promos, 5 celebrity, 7 parody, 3 text-only), with a one-line reason each; 30 are flagged
  by text-only Stage 1, 10 cover AR/SV/BR. Screened for harmful content, private individuals' personal info (one
  dropped: image of a hospitalized minor) and near-duplicates (incl. a handle-vs-DID duplicate of `real-003`); images
  checked on contact sheets. One candidate was already deleted before review. Reviewers mark `review_decision`
  (accept/reject, may edit `category`), then `python -m scripts.add_reviewed_candidates` adds accepted rows as
  `real-NNN`, snapshots each post immediately, assigns splits and re-exports the harness URL list.
- **Synthetic posts:** `scripts/synthetic_specs.py` (deterministic) → `python -m scripts.make_sample_images` (renders
  with `scripts/image_templates.py` around public-domain portraits from `scripts/portraits.py`; sources in
  `data/images/SOURCES.md`) → `python -m scripts.add_synthetic_rows` (idempotent; keeps split and labels). 45 positives
  vary figure (19 politicians, 7 countries, both US parties), format (broadcast, tweet screenshot, official
  announcement, meme-coin promo), offer, wallet type and location, CTA, and whether the figure is named in text
  (7 image-only, 4 obfuscated). Synthetic hard negatives where real ones are scarce: plain quote cards / unedited
  photos with the lure in text, simulated genuine endorsements of real programs, celebrity (non-political) scams,
  parody with no ask. Placeholder wallets, `.invalid` domains (in both classes, so the TLD isn't a label shortcut),
  no watermark. Each row's `notes` records its design for error analysis.
- **Labeling:** see `docs/LABELING_PROCESS.md`. Synthetic labels by construction; real labels by Guillermo during
  shortlist review against the rubric. The blind two-annotator + kappa tools exist but are optional and weren't run.

**Labeling (§2 item 11):** rubric in `docs/ANNOTATION_RUBRIC.md` = the three A2 criteria as yes/no questions, with
borderline rules (scam warnings, fundraising, composites, genuine endorsements). The planned two-annotator
round with Cohen's κ was dropped for time (not required by the spec); see `docs/LABELING_PROCESS.md`.

---

## 6. Evaluation (`evaluate.py`)

- **Tune on dev, score test once.** `python evaluate.py` runs the `dev` split by default. `--split test`
  (or `all`) requires `--final-test` and is refused if a saved run already scored test rows (unless
  `--rescore-test`, which must be explained in the iteration log). The manifest records `split` and
  per-category `split_counts`.
- **Classification:** confusion matrix, accuracy, precision, recall, F1; per-category breakdown
  (which hard-negative types cause false positives).
- **Ablation:** stage 1 only (`--no-llm`) vs full pipeline. This shows what the LLM adds.
- **With-image subset.** Posts with no image (text-only, video-only) are always unlabeled by the scope rule
  (§2 items 7–8), so they are trivially correct hard negatives that inflate overall accuracy and specificity.
  `metrics.json` therefore also reports `with_image_subset` (overall, per category, Stage-1-only ablation,
  and the count/outcomes of posts *without* an image), and the per-category figure has a second panel for it.
  The report should quote precision/recall/FP rates **on the with-image subset** as the headline for "where
  Stage 2 actually runs", alongside the overall numbers.
- **Efficiency:** per-post latency (stage 1 vs stage 2), share of posts reaching stage 2, peak memory
  (`tracemalloc`), API calls + tokens per post, estimated $ per 1M posts at paid-tier rates (for the scale discussion).
- **Error report:** `results/errors.csv` with signals fired + LLM rationale for every FP/FN.
- **Targets (from A2 §3.3):** precision ≈ 90%, recall ≈ 75%.
- Course harness check: `python test_labeler.py labeler-inputs <url-csv>` must also run.

### 6.1 Evidence & reproducibility

**Goal:** the team writes the report (and `docs/TEAM_HANDOFF.md` at M8) from saved artifacts, without ever
rerunning anything. Nothing in the report may come from a run that wasn't saved.

**Every eval run** (`python evaluate.py --label <label>`) writes a committed folder
`results/runs/<YYYYMMDD-HHMM>_<label>/`:

| file | contents |
|---|---|
| `manifest.json` | run ID, mode (`full` / `stage1_only`), git SHA + dirty flag, command, provider, model, fallback model + whether it was used, prompt version, flag-rule version, SHA-256 of `data.csv` and of `labeler-inputs/`, row count, start/end timestamps, wall time, Python version |
| `decisions.jsonl` | one line per post: id, category, source, expected, predicted, Stage 1 signals + flag reasons + skip reason, whether it reached Stage 2, the full Stage 2 JSON (incl. rationale), model used, cache hit, attempts, latency per stage, tokens, errors |
| `metrics.json` | confusion matrix; accuracy / precision / recall / F1 overall and per category; % reaching Stage 2 and skip-rule counts; latency p50/p95 per stage; peak memory (`tracemalloc`); API calls + tokens; est. $ per 1M posts at paid rates (rates and their source copied in) |
| `errors.csv` | every FP and FN (plus load errors) with signals, Stage 2 verdicts and rationale |

**Rules**
- `cache/` and `results/runs/` are committed. The LLM cache (`cache/llm/`) is keyed by the model that
  answered + prompt version + a fingerprint of the post content (so editing a synthetic row invalidates its
  entry). It stores the raw response, parsed verdict, tokens and the original call timing, so a cached run
  reports the same numbers without an API key. Errors are never cached.
- **Post snapshots** (`cache/posts/<id>/`): a real post's first successful live load saves its text, facets,
  links, alt texts, link-card / quoted text and images. If the live post is gone (or there's no Bluesky
  login), the loader uses the snapshot; each run records `post_origin` per post (`live` / `snapshot` /
  `local`) in `decisions.jsonl` and `manifest.json` (`post_origins`). Snapshots keep the content fingerprint,
  so cached verdicts still apply.
- **Free-tier usage**: `cache/usage.json` counts API attempts per model per quota day; the manifest copies
  today's counts (`llm_usage_today`) and the configured `max_rpm`. A quota stop writes no run folder.
- **Provenance**: the manifest's `model` is the *configured* model; `models_answered` / `providers_used`
  count what actually answered each Stage 2 post, and `mixed_providers` flags any provider switch.
- Posts that fail to load (e.g. deleted) are recorded in `decisions.jsonl` and `errors.csv` with the error
  and left out of the metrics, never silently dropped. `metrics.json` reports how many there were.
- Every policy / prompt / flag-rule / term-list change bumps `PROMPT_VERSION` or `FLAG_RULE_VERSION`, gets a
  run before and after, and an entry in `results/ITERATION_LOG.md`: what changed, why (link the error row
  that prompted it), run IDs before and after, metric deltas (`python -m scripts.compare_runs A B`).
  Plan §2 stays in sync.
- `scripts/make_figures.py` reads **only** saved runs (it never calls the labeler) and writes PNGs to
  `results/figures/`: confusion matrix, per-category FP/FN, Stage-1-only vs full ablation, latency by
  stage, precision/recall across iteration runs.
- `scripts/explain.py <id>` pretty-prints one post's decision trail from the latest run (video demo).
- Paid-rate assumptions live in `results/paid_rates.json` (source URL + retrieval date).
- Course harness: `python run_course_harness.py labeler-inputs data/real_post_urls.csv` runs the starter's
  `test_labeler.py` loop with our labeler (no `--emit_labels`). Its output is a check, not a saved run.

---

## 7. Ethics notes (for report + video)

- **Uneven enforcement:** scammers impersonate figures popular with their targets, so labels may fall
  more on content featuring certain figures and read as viewpoint bias. Mitigation: balanced politician
  list across parties/countries; per-figure FP rates in eval.
- **Satire/AI art false positives:** the three-criteria AND keeps parody without a financial ask unlabeled.
- **Hedged label** avoids accusing posters; labels only posts, never accounts.
- **Synthetic data is never published**: it lives only in the private repo; no fake scams posted.
- **Adversarial adaptation:** scammers can evade term lists (leetspeak, text-in-image). Discuss as a limitation.

---

## 8. Build order

- [x] **M0 setup:** `.env` (Bluesky + Gemini key), venv, `python get_post_test.py` works
- [x] **M1 loader:** `Post` model, URL + row loaders, image fetch; 3 sample rows load
- [x] **M2 stage 1:** signal functions + flag rule + pytest tests
- [x] **M3 stage 2:** LLM judge, JSON parsing, cache, logging
- [x] **M4 wiring:** `policy_proposal_labeler.py`, end-to-end runs, course harness
- [x] **M5 eval:** `evaluate.py` with metrics, ablation, efficiency, error report
- [x] **M6 dataset:** 172 rows (dev 56 / test 116); labels per `docs/LABELING_PROCESS.md` (kappa round dropped)
- [x] **M7 iterate:** one dev iteration (flag rule v2, ITERATION_LOG 7); final test run `20261119-0101_final-test` (entry 8)
- [ ] **M8 deliverables:** README (team, files, run steps), 2-page report, video + slides; `docs/TEAM_HANDOFF.md` generated from §6.1 artifacts

## 9. Deliverables checklist (Gradescope)
- [ ] `policy_proposal_labeler.py`, `data.csv`, all supporting files
- [ ] README: group number, names, every file described, exact run/test commands
- [ ] 2-page PDF: motivation, approach, test design, results (FP/FN), analysis + next steps
- [ ] ~10 min video, every member speaks, live demo of tests running
- [ ] Slides
