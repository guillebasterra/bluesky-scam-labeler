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
Because the GitHub repo is public, the generated images are **gitignored** and rebuilt locally with
`python -m scripts.make_sample_images` (for Gradescope, run it and include `data/images/` in the upload).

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

**Flag rule (v1, tune later):** `political_figure AND (financial_term OR wallet) AND (cta OR link OR wallet)`
(reason `named-figure`). Also flag `financial_term AND wallet` even without a named figure (reason
`wallet-lure`; the post has an image by the scope rule, and the figure may only appear in it). Goal:
stage-1 recall ≈ 95%+ on positives. Known gap: an image-only figure with a link but no wallet isn't
flagged; revisit in M7 with eval data.

### 3.3 Stage 2 — LLM judgment (`labeler/llm_judge.py`)
- Zero-cost LLM, provider set in `.env` (`LLM_PROVIDER`):
  - `gemini` (default): Gemini API free tier via Google AI Studio key, no card needed. Model `gemini-3.8-flash` (free tier, image input); fall back to `gemini-3.5-flash-lite` on daily-limit 429s. 3.8 Flash thinks by default, so set a low thinking level to keep latency down. Vision included. Rate-limited per day, so the disk cache matters: every post is judged at most once.
  - `ollama`: local open-weights vision model (e.g. `qwen2.5vl:7b` or `gemma3`). Free and unlimited, slower; also gives the report an on-device efficiency comparison.
  - One `judge(post) -> dict` interface with a backend per provider, so swapping costs nothing.
- Handle 429 (rate limit) and 503 (model overloaded, seen in setup) with retry + backoff, then switch to `LLM_FALLBACK_MODEL`; never silently drop a post.
- Input: post text, alt text, links, up to 4 images.
- Output (strict JSON):
  `{depicts_political_figure, figure_name, likely_manipulated_or_fabricated, financial_ask, claims_endorsement, confidence, rationale}`
- Decision: label iff `depicts_political_figure && likely_manipulated_or_fabricated && financial_ask && claims_endorsement`.
- Disk cache keyed by `source_id` + model + prompt version + post-content fingerprint → reruns cost nothing and
  are reproducible (§6.1). The key uses the *configured* model; if the fallback answered, the entry says so
  (`model_used`, `fallback_used`) and the run manifest reports `fallback_used`.
- Requests time out after 60s; a timeout counts as a retryable 504. Retries: 3 per model with 2s/4s backoff,
  except a daily-quota 429, which goes straight to the fallback. Unparseable output is an error, never a verdict.
- Prompt = the annotation rubric's Q1–Q3 (incl. the composite vs. quote-card line) + all post text labeled by
  where it came from (body, per-image alt text, link card / quoted text, links). `PROMPT_VERSION = "v1"`.
- Log latency, input/output tokens per call. Timeouts and API errors fall back to **no label** and are logged.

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
labeler/                     # loader.py, lexicon.py, signals.py, llm_judge.py, cache.py, metrics.py, run_artifacts.py
labeler-inputs/              # political_figures.csv, financial_terms.csv, cta_phrases.csv
data/images/                 # synthetic post images
scripts/                     # show_posts, make_sample_images, explain, compare_runs, make_figures
results/                     # runs/<id>/ (committed), figures/, ITERATION_LOG.md, paid_rates.json
cache/                       # LLM response cache (committed, see §6.1)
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
| `hn-political-neutral` — ordinary political posts with links / donation asks | 25 | no |

Hard negatives are where the precision story comes from: each category maps to an A2 out-of-scope rule.

**Collection:** real posts via `app.bsky.feed.searchPosts` (queries like politician names × "airdrop",
"presale", "giveaway", "memecoin"). Synthetic positives written by hand from A2's examples; images made
by compositing (fake broadcast lower-thirds, fake tweet screenshots). No real scam wallets or links: use
placeholder addresses and dead domains.

**Annotation:** rubric in `docs/ANNOTATION_RUBRIC.md` = the three A2 criteria as yes/no questions.
Two annotators per post; disagreements resolved by discussion and recorded in `notes`; report
pre-adjudication agreement (Cohen's κ).

---

## 6. Evaluation (`evaluate.py`)

- **Classification:** confusion matrix, accuracy, precision, recall, F1; per-category breakdown
  (which hard-negative types cause false positives).
- **Ablation:** stage 1 only (`--no-llm`) vs full pipeline. This shows what the LLM adds.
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
- `cache/` and `results/runs/` are committed. The LLM cache is keyed by source id + model + prompt version
  + a fingerprint of the post content (so editing a synthetic row invalidates its entry). It stores the
  raw response, parsed verdict, tokens and the original call latency, so a cached run reports the same
  numbers without an API key. Errors are never cached.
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

---

## 7. Ethics notes (for report + video)

- **Uneven enforcement:** scammers impersonate figures popular with their targets, so labels may fall
  more on content featuring certain figures and read as viewpoint bias. Mitigation: balanced politician
  list across parties/countries; per-figure FP rates in eval.
- **Satire/AI art false positives:** the three-criteria AND keeps parody without a financial ask unlabeled.
- **Hedged label** avoids accusing posters; labels only posts, never accounts.
- **Synthetic data stays local**; no fake scams published.
- **Adversarial adaptation:** scammers can evade term lists (leetspeak, text-in-image). Discuss as a limitation.

---

## 8. Build order

- [x] **M0 setup:** `.env` (Bluesky + Gemini key), venv, `python get_post_test.py` works
- [x] **M1 loader:** `Post` model, URL + row loaders, image fetch; 3 sample rows load
- [x] **M2 stage 1:** signal functions + flag rule + pytest tests
- [x] **M3 stage 2:** LLM judge, JSON parsing, cache, logging
- [ ] **M4 wiring:** `policy_proposal_labeler.py` ✓; end-to-end run ✓; seed `data.csv` with ~10 rows (5 so far) ← **Wednesday version**
- [x] **M5 eval:** `evaluate.py` with metrics, ablation, efficiency, error report
- [ ] **M6 dataset:** scale `data.csv` to ~150; annotation + agreement
- [ ] **M7 iterate:** tune flag rule + prompt from error analysis; log each change in §2
- [ ] **M8 deliverables:** README (team, files, run steps), 2-page report, video + slides; `docs/TEAM_HANDOFF.md` generated from §6.1 artifacts

## 9. Deliverables checklist (Gradescope)
- [ ] `policy_proposal_labeler.py`, `data.csv`, all supporting files
- [ ] README: group number, names, every file described, exact run/test commands
- [ ] 2-page PDF: motivation, approach, test design, results (FP/FN), analysis + next steps
- [ ] ~10 min video, every member speaks, live demo of tests running
- [ ] Slides
