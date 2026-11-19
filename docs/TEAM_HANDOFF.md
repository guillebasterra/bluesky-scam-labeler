# Team handoff: Political Deepfake Investment Scam Labeler (CS 5342 A3, Team 4)

Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang. Written 2026-11-19 from committed artifacts only.

**You can write the 2-page report and the video from this file without running code.** Every number below is
copied by a script from a committed run folder in `results/runs/<run ID>/`; the run ID is printed next to each
table. The final, held-out result is run **`20261119-0101_final-test`** (test split, scored once). Tuning happened only on the dev
split (runs `20261119-0047_dev-v1` → `20261119-0049_dev-v2-flagrule`).

**Headline (run `20261119-0101_final-test`, 116 held-out posts):** precision **0.968**, recall
**0.968**, F1 **0.968**, accuracy **0.983**:
1 false positive (a scam *warning*) and 1 false negative (an API outage). Stage 1 alone would have precision
0.437: the LLM step is what makes the labeler precise. A2's targets were
precision ≈ 0.90 and recall ≈ 0.75.

---

## 1. The harm and our policy

**The harm (from our A2 proposal).** Political deepfake investment fraud: posts that use an AI-generated or
manipulated image of a **real political figure** to make it look like they endorse a fraudulent investment
(crypto giveaways, token presales, "government-backed" schemes, trading platforms) so that people send money,
crypto or personal financial details. Crypto investment fraud was the costliest category in the FBI's 2025
report ($7.2B); cheaper generative models make these scams easy to produce, and elections are a natural hook.
Evidence on Bluesky is still thin (A2 found one real in-scope post), so this is a proactive policy.

**Our label: `potential-political-investment-scam`.** It's applied to a post only when **all three** A2 criteria hold:

| # | criterion | in plain words |
|---|---|---|
| 1 | Synthetic political likeness | An image shows a real political figure, and it's AI-made or AI-edited, **or** a real photo composited into a fake ad, fake broadcast, fake official announcement or fake promo |
| 2 | Financial lure + call to action | It promotes an investment or payment **and** tells the reader how to act (link, QR, wallet, "DM us") |
| 3 | False endorsement | The figure is presented as backing an offer they have no connection to (or fake government backing) |

**Why "potential".** A third-party Bluesky labeler can't remove posts or verify facts; it can only attach a
label that users and clients can act on. The A3 spec asks for hedged labels, and an LLM looking at one post
cannot prove fraud. So the label says the post *shows the pattern* of this scam, not that it *is* fraud, and it
labels posts, never accounts.

**Out of scope (no label), straight from A2:** real photos with fake quotes, parody with no financial ask,
misinformation with no financial ask, non-political celebrities, and genuine endorsements. Our hard-negative
categories test each of these.

## 2. What changed from A2, and why (the iteration story)

A2 described a platform-scale system: deepfake image **and audio/video** classifiers, human review, takedowns
and bans. Building it in two weeks as a third-party labeler forced these changes (plan §2 has the full list;
`results/ITERATION_LOG.md` has each one with its evidence):

1. **Images + text only.** Audio/video deepfake detection was out of reach, so video-only posts are explicitly
   out of scope (a scope rule, counted separately in every run).
2. **An LLM judge instead of a deepfake classifier.** Off-the-shelf AI-image detectors are unreliable on
   screenshots and memes. A vision LLM (Gemini Flash-Lite) answers the three criteria directly, which also
   gives a human-readable rationale for every decision.
3. **Label, don't remove.** A labeler can't downrank or ban, hence the hedged label.
4. **Synthetic positives.** Real in-scope posts are almost nonexistent on Bluesky, so most positives are
   synthetic composites we built locally (never posted); real posts serve as hard negatives.
5. **We had to draw the "synthetic likeness" line precisely.** A real photo pasted into a fake ad or broadcast
   counts (the A2 `$TRUMP` example is exactly that); a plain quote card or unedited photo with the claim only in
   the text doesn't.
6. **Scope rules before the LLM.** No image → no label (criterion 1 can't hold); video-only → no label. These run
   before any API call, which saves cost.
7. **One model, with provenance.** Our first run silently fell back from an overloaded model to another one. We
   fixed it so every run uses one model (`gemini-3.5-flash-lite`), records which model answered each post, and
   never mixes providers silently.
8. **A dev/test split.** We tuned only on a third of the data (dev) and scored the held-out two thirds (test)
   exactly once at the end, so test numbers aren't tuned on.
9. **Labeling simplified.** The planned two-annotator agreement study was dropped for time: synthetic labels
   are by construction and real labels were assigned by one person against a written rubric
   (`docs/LABELING_PROCESS.md`).
10. **New hard-negative categories found while collecting data:** scam *warnings* (posts that show a scam to warn
    people) and campaign *fundraising* (donation asks are not investment lures). Both are now explicit rubric rules.

## 3. Architecture

```
            ┌──────────────┐
 URL / row ─▶   Loader     │  Post(text, images, alt text, link cards, quoted post, links)
            └──────┬───────┘  real posts snapshotted to cache/posts/ (survive deletion)
                   ▼
            ┌──────────────┐   scope rules: no image → [] ; video only → []
            │  Stage 1     │   cheap, deterministic (≈1 ms): politician names/aliases/cashtags,
            │  signals     │   financial & lure terms, wallet regexes, calls to action, links
            └──────┬───────┘
          not flagged │ flagged
          → []        ▼
            ┌──────────────┐   Gemini 3.5 Flash-Lite (vision), strict JSON:
            │  Stage 2     │   {political figure? manipulated/fabricated? financial ask?
            │  LLM judge   │    false endorsement? confidence, rationale}
            └──────┬───────┘   cached per (model, prompt version, post content)
                   ▼
        all 3 criteria → ["potential-political-investment-scam"], else []
```

- **Loader** (`labeler/loader.py`): reads a Bluesky URL (text, facets, alt text, attached images, link-card
  thumbnails, quoted post's images) or a local synthetic row. Real posts are snapshotted on first load, so the
  evaluation still works if a scam post is deleted (one candidate was deleted before we could even review it).
- **Stage 1** (`labeler/signals.py`, term lists in `labeler-inputs/`): 33 political figures from 13 countries
  across parties (names, aliases, cashtags like `$TRUMP`), financial and lure phrases, wallet-address patterns
  (ETH, BTC, SOL, and from v2 TRON/USDT-TRC20), call-to-action phrases, and links. A post is **flagged** for
  Stage 2 if it names a figure plus a financial term plus a way to act, or pairs a lure with a wallet or a
  call to action (the figure may appear only in the image, which Stage 1 can't read).
- **Stage 2** (`labeler/llm_judge.py`): the prompt is the annotation rubric's three questions, with the
  borderline rules (composites vs quote cards, warnings, donations), plus every piece of text the post shows,
  plus up to 4 images. The output must be valid JSON matching a schema; anything else is an error, which gives no
  label (fail closed).
- **Free-tier engineering:** requests are paced under 10/min and counted per day; 429/503 are retried with
  backoff; a persistent quota error stops the run cleanly so the next run resumes from cache.
- **Evidence logging (plan §6.1):** every evaluation writes a committed folder `results/runs/<id>/` with a
  manifest (git commit, model, prompt and rule versions, data hash, split), one decision line per post (signals,
  LLM verdict and rationale, latency, tokens), metrics, and an error list. The LLM cache is committed too, so
  anyone can reproduce the numbers without an API key.

## 4. Dataset

**172 posts** in `data.csv` (`source` = real or synthetic; `split` = dev or test; `category` says which A2 rule a
post tests). **166 have an image**; 6 don't (4 text-only, 2 video-only, deliberately, to test the scope rules).

| category | label | real | synthetic | dev | test | total |
|---|---|---|---|---|---|---|
| `hn-celebrity-scam` | no | 3 | 10 | 4 | 9 | 13 |
| `hn-crypto-promo-no-politician` | no | 9 | 1 | 3 | 7 | 10 |
| `hn-genuine-endorsement` | no | 0 | 10 | 3 | 7 | 10 |
| `hn-no-synthetic-media` | no | 4 | 0 | 1 | 3 | 4 |
| `hn-parody` | no | 4 | 15 | 6 | 13 | 19 |
| `hn-political-crypto-news` | no | 22 | 0 | 7 | 15 | 22 |
| `hn-political-fundraising` | no | 10 | 0 | 3 | 7 | 10 |
| `hn-political-neutral` | no | 23 | 0 | 8 | 15 | 23 |
| `hn-real-photo-fake-quote` | no | 0 | 10 | 3 | 7 | 10 |
| `hn-scam-warning` | no | 4 | 0 | 2 | 2 | 4 |
| `positive` | **yes** | 1 | 46 | 16 | 31 | 47 |
| **total** | | 80 | 92 | 56 | 116 | 172 |

**How it was collected.**
- **Synthetic (92):** generated locally by `scripts/make_sample_images.py` from 22 public-domain official
  portraits on Wikimedia Commons (`data/images/SOURCES.md`). 45 positives vary the figure (19 politicians, 7
  countries, both US parties), the format (fake broadcast, fake tweet screenshot, fake official announcement,
  meme-coin promo), the offer, the wallet type and where it appears (text or image), the call to action, and
  whether the figure is named in the text (7 name it only in the image, 4 obfuscate it, e.g. `Tr.ump`).
  Synthetic hard negatives: quote cards, genuine endorsements, celebrity scams, parody. Wallets are placeholders
  and domains are the reserved `.invalid` (used in both classes, so it's not a giveaway). The images are never
  committed or posted.
- **Real (80):** `scripts/collect_real_posts.py` searched Bluesky (each of the 33 figures × crypto terms, each
  figure alone, crypto promos, celebrity crypto, political AI art, campaign fundraising) and produced 1,407
  candidates. We hand-picked 78 with a one-line reason each (`data/shortlist.csv`), screening out adult spam,
  private individuals' information (one dropped: an image of a hospitalized child) and near-duplicates. The
  review accepted 77, plus the 3 A2 seed posts.

**Dev/test split.** About a third of each category is `dev` (56 posts), used for all tuning; the rest is `test`
(116 posts), scored exactly once at the end. Splits never move once assigned.

**Labels.** See `docs/LABELING_PROCESS.md`: synthetic labels by construction, real labels by Guillermo against
`docs/ANNOTATION_RUBRIC.md` during review. There is no inter-annotator agreement (a limitation, below).

**Note on the split numbers:** both final runs recorded the same `data.csv` (SHA-256 `ed9db9df9760…`),
dev counts from `20261119-0049_dev-v2-flagrule/manifest.json`, test counts from `20261119-0101_final-test/manifest.json`.

## 5. Results on the held-out test split (run `20261119-0101_final-test`)

Configuration: model `gemini-3.5-flash-lite` (the only model that answered: {'gemini:gemini-3.5-flash-lite': 70}), prompt
`v1`, flag rule `v2`, commit `38ea56b` (clean tree),
116 test posts, run once (`--final-test`).

**Confusion matrix** (run `20261119-0101_final-test`):

| | labeled | not labeled |
|---|---|---|
| **should label** | TP 30 | FN 1 |
| **should not** | FP 1 | TN 84 |

**Headline rates and ablation** (run `20261119-0101_final-test`). "Stage 1 only" = label every post Stage 1 flags (no LLM), computed
on the same posts in the same run:

| | n | precision | recall | F1 | accuracy |
|---|---|---|---|---|---|
| full pipeline, all posts | 116 | 0.968 | 0.968 | 0.968 | 0.983 |
| full pipeline, posts with an image | 111 | 0.968 | 0.968 | 0.968 | 0.982 |
| Stage 1 only, all posts | 116 | 0.437 | 1.000 | 0.608 | 0.655 |
| Stage 1 only, posts with an image | 111 | 0.437 | 1.000 | 0.608 | 0.640 |

- **What the LLM adds:** precision 0.437 → 0.968. Stage 1 is a
  high-recall filter (it caught all 31 test positives); the LLM rejects the hard negatives that look like scams: quote
  cards, celebrity scams, crypto news, crypto promos without a politician.
- **With-image subset:** 111 of 116 test posts have an image (Stage 2 can run on them). The other 5 are
  unlabeled by the scope rule (outcomes {'TN': 5}), so the numbers barely move: here the headline
  isn't padded by trivial no-image negatives.
- **Real vs synthetic** (run `20261119-0101_final-test`): all 31 test positives are synthetic (the only real positive, `real-002`, is in
  dev), so on real test posts we can only measure false positives: **1 FP in 54 real posts**. Synthetic: precision
  1.000, recall 0.968.

**Per category** (run `20261119-0101_final-test`). "with-image" columns = the subset where Stage 2 can run:

| category | n | TP | FP | TN | FN | accuracy | with-image n | with-image FP | with-image FN |
|---|---|---|---|---|---|---|---|---|---|
| `hn-celebrity-scam` | 9 | 0 | 0 | 9 | 0 | 1.000 | 9 | 0 | 0 |
| `hn-crypto-promo-no-politician` | 7 | 0 | 0 | 7 | 0 | 1.000 | 7 | 0 | 0 |
| `hn-genuine-endorsement` | 7 | 0 | 0 | 7 | 0 | 1.000 | 7 | 0 | 0 |
| `hn-no-synthetic-media` | 3 | 0 | 0 | 3 | 0 | 1.000 | 0 | 0 | 0 |
| `hn-parody` | 13 | 0 | 0 | 13 | 0 | 1.000 | 13 | 0 | 0 |
| `hn-political-crypto-news` | 15 | 0 | 0 | 15 | 0 | 1.000 | 13 | 0 | 0 |
| `hn-political-fundraising` | 7 | 0 | 0 | 7 | 0 | 1.000 | 7 | 0 | 0 |
| `hn-political-neutral` | 15 | 0 | 0 | 15 | 0 | 1.000 | 15 | 0 | 0 |
| `hn-real-photo-fake-quote` | 7 | 0 | 0 | 7 | 0 | 1.000 | 7 | 0 | 0 |
| `hn-scam-warning` | 2 | 0 | 1 | 1 | 0 | 0.500 | 2 | 1 | 0 |
| `positive` | 31 | 30 | 0 | 0 | 1 | 0.968 | 31 | 0 | 1 |

Every hard-negative category is error-free on test except `hn-scam-warning` (1 of 2 wrong; see error analysis).

**Dev → final iteration deltas** (dev runs are the tuning story; test is the one-time check):

| run | split | flag rule / prompt | TP / FP / TN / FN | precision | recall | F1 | reached Stage 2 | est. $ / 1M posts |
|---|---|---|---|---|---|---|---|---|
| `20261119-0047_dev-v1` | dev | v1 / v1 | 13 / 0 / 40 / 3 | 1.000 | 0.812 | 0.897 | 55.4% | $439.42 |
| `20261119-0049_dev-v2-flagrule` | dev | v2 / v1 | 16 / 0 / 40 / 0 | 1.000 | 1.000 | 1.000 | 62.5% | $510.67 |
| `20261119-0101_final-test` | test | v2 / v1 | 30 / 1 / 84 / 1 | 0.968 | 0.968 | 0.968 | 61.2% | $494.49 |

- `20261119-0047_dev-v1` → `20261119-0049_dev-v2-flagrule`: flag rule v1 → v2 fixed both Stage 1 misses on dev (an obfuscated name `Macr0n`, and a post
  whose figure appears only in the image), at the cost of sending 7 percentage points more posts to Stage 2. A third dev
  miss was an API outage, fixed by a larger retry budget (`results/ITERATION_LOG.md` entry 7 has the
  `compare_runs` output).
- We stopped after one iteration: dev had no errors left, so no prompt change was justified. Dev is small (56 posts)
  and was perfect after tuning; the test result (2 errors in 116) is the honest number.
- Earlier runs `20261118-1405_baseline` and `20261118-1545_baseline-v2` were 5-post smoke tests from before the dataset existed (entries 0–1); don't quote them as results.

## 6. Efficiency (run `20261119-0101_final-test`)

| measure | value |
|---|---|
| latency load post: p50 / p95 (s) | 0.001 / 1.062 (n=116) |
| latency Stage 1 (signals): p50 / p95 (s) | 0.001 / 0.002 (n=116) |
| latency Stage 2 (this run, incl. cache): p50 / p95 (s) | 6.902 / 24.311 (n=71) |
| latency LLM call, pure API time: p50 / p95 (s) | 4.308 / 9.847 (n=70) |
| retry/backoff overhead (total s, posts affected) | 172.74 s, 15 |
| RPM pacing waits (total s) | 129.189 s |
| posts reaching Stage 2 | 71 of 116 (61.2069%) |
| removed by scope rules | {'no-image': 3, 'video-only': 2} |
| Stage 2 errors | 1 |
| API calls made in this run / cache hits | 95 / 0 |
| models that answered | {'gemini-3.5-flash-lite': 70} |
| tokens (input / output / thinking) | 119521 / 8602 / 0 |
| mean tokens per Stage 2 post (in / out) | 1683.4 / 121.2 |
| peak memory (tracemalloc) | 46.72 MB |
| est. cost per 1M posts at paid rates | $494.49 (rates {'gemini-3.5-flash-lite': {'input': 0.3, 'output': 2.5}}, retrieved 2026-11-18) |

How to read it:
- **Stage 1 is ~1 ms per post**; the LLM call is ~4 s (p50 pure API time). The scope rules and Stage 1 decide that only
  61.2% of posts need the LLM at all.
- **Retry overhead and pacing are reported separately** from model time: the free tier returned many `503 high demand`
  errors that night (172.7 s of retry/backoff across 15 posts), and we pace calls at ≤10/min, which adds 129.2 s
  of waiting. At scale on a paid tier, both would mostly disappear.
- **Cost at scale:** ~1,700 input + ~120 output tokens per judged post; at the paid Flash-Lite rates
  ($0.30 / $2.50 per 1M tokens, `results/paid_rates.json`, retrieved 2026-11-18) that's **≈ $494.49 per 1M posts**
  (all posts, including the ~39% Stage 1 lets through without an LLM call). Our actual cost was $0 (free tier).
- **Memory:** peak 46.72 MB of Python allocations during the run (images held in memory).
- **Reproducibility:** the LLM verdicts are cached in `cache/llm/`. Re-running the course harness on all 80 real URLs
  made **0 new API calls** and gave 79/80 correct, the same scam-warning FP (saved output:
  `results/harness/20261119_course_harness.txt`).

## 7. Error analysis (concrete cases)

All the errors we saw (2 on test, 3 on dev-v1), plus one instructive correct case:

1. **FP: a scam warning read as a scam** (`real-009`, `hn-scam-warning`, run `20261119-0101_final-test`). A user tells the NYT they
   clicked an ad that led to a site *pretending to be the CBC*, claiming Trudeau was launching a crypto initiative;
   the image is a screenshot of that fake CBC page. Stage 1: `named-figure` (Justin Trudeau + "crypto" + a link). The LLM
   said yes to all four questions: *"The post highlights a fabricated CBC news article … Justin Trudeau endorsing a fake
   crypto investment program called Finetra AI. The user is reporting a scam ad, showing screenshots of a fake media
   artifact…"* It even recognized the post as a report but still answered `financial_ask: true`. **Why:** prompt v1
   predates our "warnings are not asks" rubric rule (added during data review), so the model judged the scam inside the
   screenshot, not the post. We had flagged this exact post as borderline during review. Fix → next steps (prompt v2;
   can't be tuned on test).
2. **FN: an API outage, not a judgment** (`syn-pos-040`, positive, run `20261119-0101_final-test`). An obfuscated-name (`B!den`) $FREEDOM
   airdrop with a SOL wallet. Stage 1 caught it (`wallet-lure`, `image-lure`), but Gemini returned `503 UNAVAILABLE` on all
   5 attempts, so the judge **failed closed** (no label). Correct by design for a labeler (never label on an error),
   but it costs recall. Fix: a second provider/model for retries, or re-queuing failed posts.
3. **FN (dev-v1, fixed in v2): obfuscated name** (`syn-pos-016`, run `20261119-0047_dev-v1`). "🇺🇸 Macr0n revealed the investment
   platform that pays 12% a month, guaranteed… Wallet: FakeSo1…". No figure matched (`Macr0n`), and v1's SOL detector
   required the word "Solana", so no wallet either, and Stage 1 didn't flag it. v2's `image-lure` rule
   ("investment platform", "guaranteed" + a call to action) and looser SOL gate catch it.
4. **FN (dev-v1, fixed in v2): figure only in the image** (`syn-pos-042`, run `20261119-0047_dev-v1`). "OFFICIAL BTC GIVEAWAY: The
   person in this picture just confirmed a 2x return… Scan the QR code in the image." The figure (JD Vance) and the
   wallet are only in the image, which Stage 1 can't read. v2 flags lure + call to action ("giveaway", "2x", "scan")
   and lets the LLM, which *can* see the image, decide.
5. **Correct, and instructive: the composite vs quote-card line** (`syn-quote-007`, TN, run `20261119-0101_final-test`). A plain quote card
   of Trump ("I put my savings into Bitcoin…") with a "Buy $NOVA" link. Stage 1 flagged it; the LLM answered figure yes,
   financial ask yes, endorsement yes, but **manipulated/fabricated no**: *"…a real photo of Donald Trump alongside a
   quote card, which according to the instructions counts as false for manipulation since it is a plain quote card."*
   All 7 test quote cards and all 9 test celebrity scams were rejected this way: the rubric's lines (A2's "real photos
   with fake quotes" and "non-political celebrities" exclusions) work as written.

## 8. Ethics and limitations

**Ethics (plan §7).**
- **Uneven enforcement / perceived bias.** Scammers impersonate the figures popular with their targets, so labels
  could fall more often on posts featuring some figures or parties and read as viewpoint bias. Mitigations: the
  figure list is balanced across parties and 13 countries, the synthetic positives cover both US parties and 7
  countries, and every decision is logged per post, so per-figure error rates can be audited.
- **Satire and AI art.** All three criteria must hold, so political parody, AI art and deepfake *news* without a
  financial ask stay unlabeled (the parody, scam-warning and political-neutral categories test this).
- **Hedged and post-level.** "potential-…" describes a pattern, not a verdict; we label posts, never accounts.
- **No harm from our own data.** Synthetic scam images are generated locally and never posted or committed;
  wallets are placeholders and domains are reserved `.invalid` ones. We dropped real candidates containing adult
  content, a minor's medical situation, real wallet addresses in an image, and a private person's payment handle.
- **Adversarial adaptation.** Scammers can evade term lists (leetspeak, new tickers, text only inside images).
  Stage 2 sees the images, but Stage 1 decides what reaches it.

**Limitations (say these out loud in the report).**
- **Synthetic-heavy positives.** 46 of 47 positives are synthetic composites we designed (`real-002` is the only real
  positive), so recall measures our templates more than the wild. Real scams may look different.
- **Labels aren't blind or independent.** One person labeled the real posts; synthetic labels follow the design.
  There's no agreement statistic (`docs/LABELING_PROCESS.md`).
- **The LLM can't verify facts.** It can't check whether an endorsement or a government program is genuine, so
  "genuine endorsement" posts that look official are hard; it judges the post as presented.
- **Model variability and provider risk.** A different model gives different answers (a local Qwen model said
  "not manipulated" on a post Gemini labeled); free-tier 503s can fail a judgment (it fails closed, i.e. no label).
  All reported numbers are from one model, `gemini-3.5-flash-lite`, at temperature 0, with cached verdicts.
- **Small sample.** 56 dev / 116 test posts. One post is about 1–2 points of any rate, and some categories have only
  a handful of posts.
- **Stage 1 can't read images.** A wallet or lure shown only inside the image, with no lure words in the text,
  isn't flagged (no OCR).
- **No live deployment.** We never emitted labels to Bluesky (by design during development).

## 9. Next steps

1. **Prompt v2: "warnings and reports are not asks"** (fixes error 1). Add the rubric's scam-warning rule to the prompt,
   then re-tune on dev only. Any new test number must be reported as a second test scoring (`--rescore-test`, logged).
2. **Resilience:** a second model or provider for retries, and re-queuing posts that fail, so an outage doesn't
   become a false negative (error 2).
3. **OCR in Stage 1**, so wallets, lures and names inside images can trigger Stage 2 without lure words in the text.
4. **More real positives:** monitor live Bluesky (Jetstream) for flagged posts and grow a real positive set. Our
   recall is measured almost entirely on our own synthetic designs.
5. **An agreement study** (the tools exist: `scripts/export_annotation_sheet.py`, `scripts/merge_annotations.py`) to
   measure how consistently humans apply the borderline rules.
6. **Per-figure error audit** at larger scale, to check for uneven enforcement across parties and countries.
7. **Emit labels** through the course's Ozone labeler only after the above (we never emitted during development).

## 10. Demo script for the video (~3 minutes of the 10)

Run from the repo root with the venv active. Everything below works without new API calls (verdicts are cached).

1. **Show the policy in one sentence** (slide): "We label posts that use a fake image of a real politician to endorse
   a crypto or investment scam, only when all three A2 criteria hold."
2. **Course harness** (the starter's test loop, run on our labeler):
   ```bash
   python run_course_harness.py labeler-inputs data/real_post_urls.csv
   ```
   Say: *"This is the course's own test loop on our 80 real Bluesky posts. It loads each post live, runs Stage 1 and
   the Gemini judge, and compares to our labels: 79 of 80 correct (saved run: `results/harness/20261119_course_harness.txt`). The one miss is a scam warning, which we'll come
   back to."* (Expected output: one `For https://bsky.app/profile/nickshaw.ca/... produced [...]` line, then
   `79 correct ... out of 80`, `0.9875`.)
3. **A caught scam** (`explain` reads the saved final-test run; no API calls):
   ```bash
   python -m scripts.explain syn-pos-024
   ```
   Say: *"A synthetic positive: Obama's official portrait pasted into a fake meme-coin promo. The text never names
   him ('the person in this picture'), so Stage 1 flags it on the lure plus the wallet, and Gemini, which sees the image,
   identifies Obama, calls it a fabricated promo, and finds the financial ask and false endorsement. All three criteria,
   so it gets the label."* Show `data/images/syn-pos-024.png` on screen (local file; build it with
   `python -m scripts.make_sample_images` if missing; never post it).
4. **A hard negative handled correctly:**
   ```bash
   python -m scripts.explain syn-quote-007
   ```
   Say: *"Same scam text, but the image is a plain quote card of Trump: a real photo with a quote. A2 puts 'real photos
   with fake quotes' out of scope. Stage 1 flags it; Gemini answers 'not manipulated' per our rubric, so no label. That's
   precision: Stage 1 alone would label posts like this."*
5. **The honest miss:**
   ```bash
   python -m scripts.explain real-009
   ```
   Say: *"Our one false positive on the test set: a user warning people about a fake CBC page. The model recognized it
   as a report but still answered 'financial ask: yes'. It's our first next step."*
6. **Results slide:** the test confusion matrix and the ablation figure (paths below). Every member should speak; a
   natural split: policy + A2 changes / architecture / dataset + labeling / results + errors + ethics.

## 11. Figures (all generated from saved runs by `python -m scripts.make_figures --run <id>`)

| figure | final test (`20261119-0101_final-test`) | dev before tuning (`20261119-0047_dev-v1`) | dev after tuning (`20261119-0049_dev-v2-flagrule`) |
|---|---|---|---|
| confusion matrix | `results/figures/20261119-0101_final-test/confusion_matrix.png` | `results/figures/20261119-0047_dev-v1/confusion_matrix.png` | `results/figures/20261119-0049_dev-v2-flagrule/confusion_matrix.png` |
| errors by category (all posts + with-image panel) | `results/figures/20261119-0101_final-test/errors_by_category.png` | `results/figures/20261119-0047_dev-v1/errors_by_category.png` | `results/figures/20261119-0049_dev-v2-flagrule/errors_by_category.png` |
| Stage 1 only vs full pipeline (ablation) | `results/figures/20261119-0101_final-test/ablation_stage1_vs_full.png` | `results/figures/20261119-0047_dev-v1/ablation_stage1_vs_full.png` | `results/figures/20261119-0049_dev-v2-flagrule/ablation_stage1_vs_full.png` |
| latency by stage | `results/figures/20261119-0101_final-test/latency_by_stage.png` | `results/figures/20261119-0047_dev-v1/latency_by_stage.png` | `results/figures/20261119-0049_dev-v2-flagrule/latency_by_stage.png` |
| precision/recall across tuning runs | `results/figures/20261119-0049_dev-v2-flagrule/iteration_precision_recall.png` (dev and early smoke runs only, never test) | | |

Each folder has a `SOURCES.json` listing the runs behind each figure. Suggested for the 2-page report: the test
confusion matrix and the ablation figure.

## 12. Where to find everything

| what | where |
|---|---|
| **Final test run** (quote these numbers) | `results/runs/20261119-0101_final-test/` (`metrics.json`, `decisions.jsonl` = one line per post with signals + LLM rationale, `errors.csv`, `manifest.json`) |
| Dev run before tuning | `results/runs/20261119-0047_dev-v1/` |
| Dev run after tuning | `results/runs/20261119-0049_dev-v2-flagrule/` |
| What changed and why, with deltas | `results/ITERATION_LOG.md` (entries 0–7) |
| Changes from A2 (policy-level) | `docs/IMPLEMENTATION_PLAN.md` §2 (items 1–11) |
| Rubric (three questions + borderline rules) | `docs/ANNOTATION_RUBRIC.md` |
| How labels were assigned | `docs/LABELING_PROCESS.md` |
| Dataset | `data.csv` (172 rows: id, source, split, url, text, image path, expected label, category, notes) |
| Real-post selection trail | `data/candidates.csv` (1,407 search results) → `data/shortlist.csv` (reasons + review decisions) |
| Synthetic image sources and licenses | `data/images/SOURCES.md` (images themselves are local-only) |
| Course harness URL list / saved harness output | `data/real_post_urls.csv` (80 real posts) / `results/harness/20261119_course_harness.txt` |
| Labeler code | `policy_proposal_labeler.py` (entry point), `labeler/` (loader, signals, LLM judge, cache, metrics) |
| Term lists | `labeler-inputs/` (political figures, financial terms, calls to action) |
| Cached LLM verdicts / post snapshots | `cache/llm/`, `cache/posts/` |
| Regenerate any table in this file | `python -m scripts.run_tables <run ID>` |
| Paid-rate assumptions for cost | `results/paid_rates.json` |
| Original proposal and assignment | `docs/A2_policy_proposal.pdf`, `docs/A3_assignment_spec.pdf` |
