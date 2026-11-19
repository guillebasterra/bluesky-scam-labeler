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
   synthetic composites we built ourselves (never posted); real posts serve as hard negatives.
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

![Architecture](../results/figures/architecture.png)

*Figure 1. The pipeline. Every post is loaded the same way (real posts from Bluesky, synthetic ones from disk). The
scope rules and Stage 1 are free and instant, so the LLM only sees posts that could plausibly be in scope; any failed
criterion, error or out-of-scope post ends in "no label".*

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

- **Synthetic (92):** generated by `scripts/make_sample_images.py` from 22 public-domain official
  portraits on Wikimedia Commons (`data/images/SOURCES.md`). 45 positives vary the figure (19 politicians, 7
  countries, both US parties), the format (fake broadcast, fake tweet screenshot, fake official announcement,
  meme-coin promo), the offer, the wallet type and where it appears (text or image), the call to action, and
  whether the figure is named in the text (7 name it only in the image, 4 obfuscate it, e.g. `Tr.ump`).
  Synthetic hard negatives: quote cards, genuine endorsements, celebrity scams, parody. Wallets are placeholders
  and domains are the reserved `.invalid` (used in both classes, so it's not a giveaway). The images are committed to our private repo (so cached verdicts reproduce byte-for-byte) and are never
  posted anywhere public.

<img src="handoff_images/syn-pos-024_synthetic_example.png" width="520" alt="Synthetic positive example">

*Figure 2. A synthetic positive (`syn-pos-024`, test split): Barack Obama's public-domain official portrait
composited into a fake meme-coin promo ("OBAMA: I'M BACKING $NATION", presale, a placeholder BTC wallet). The post
text never names him, so it tests the case where the figure appears only in the image. The red stamp was added for
this document only; the labeler saw the unstamped original, which is in `data/images/` with the other synthetic images.*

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

Configuration: model `gemini-3.5-flash-lite` (the only model that answered, for all 70 judged posts), prompt
`v1`, flag rule `v2`, commit `38ea56b` (clean tree),
116 test posts, run once (`--final-test`).

**Confusion matrix** (run `20261119-0101_final-test`):

| | labeled | not labeled |
|---|---|---|
| **should label** | TP 30 | FN 1 |
| **should not** | FP 1 | TN 84 |

<img src="../results/figures/20261119-0101_final-test/confusion_matrix.png" width="380" alt="Confusion matrix">

*Figure 3. Test confusion matrix (run `20261119-0101_final-test`). 114 of 116 held-out posts are correct: 30 of 31 scams labeled, 84 of
85 non-scams left alone. The two errors are explained in §7.*

**Headline rates and ablation** (run `20261119-0101_final-test`). "Stage 1 only" = label every post Stage 1 flags (no LLM), computed
on the same posts in the same run:

| | n | precision | recall | F1 | accuracy |
|---|---|---|---|---|---|
| full pipeline, all posts | 116 | 0.968 | 0.968 | 0.968 | 0.983 |
| full pipeline, posts with an image | 111 | 0.968 | 0.968 | 0.968 | 0.982 |
| Stage 1 only, all posts | 116 | 0.437 | 1.000 | 0.608 | 0.655 |
| Stage 1 only, posts with an image | 111 | 0.437 | 1.000 | 0.608 | 0.640 |

<img src="../results/figures/20261119-0101_final-test/ablation_stage1_vs_full.png" width="560" alt="Ablation">

*Figure 4. What the LLM adds (run `20261119-0101_final-test`). Labeling everything Stage 1 flags would catch every scam but be wrong more
than half the time (precision 0.44); adding the Gemini judge raises precision to 0.97 and loses one recall point,
and that point is an API outage, not a judgment.*

- **What the LLM adds:** precision 0.437 → 0.968. Stage 1 is a
  high-recall filter (it caught all 31 test positives); the LLM rejects the hard negatives that look like scams: quote
  cards, celebrity scams, crypto news, crypto promos without a politician.
- **With-image subset:** 111 of 116 test posts have an image (Stage 2 can run on them). The other 5 are
  unlabeled by the scope rule (all 5 correct true negatives), so the numbers barely move: here the headline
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

![Errors by category](../results/figures/20261119-0101_final-test/errors_by_category.png)

*Figure 5. False positives and false negatives per category (run `20261119-0101_final-test`), for all posts (left) and for the posts
with an image, where Stage 2 can run (right). Nine of eleven categories have no errors; the two errors are one positive
missed during an API outage and one scam warning. The takeaway: the hard negatives built from A2's out-of-scope rules
(quote cards, celebrities, parody, genuine endorsements, fundraising) are handled, and scam *warnings* are the weak spot.*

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
<img src="../results/figures/20261119-0049_dev-v2-flagrule/iteration_precision_recall.png" width="520" alt="Iteration">

*Figure 6. Precision and recall on the dev split before and after our one tuning iteration (runs `20261119-0047_dev-v1` → `20261119-0049_dev-v2-flagrule`).
Precision stayed at 1.0; recall rose from 0.81 to 1.0 once Stage 1 could flag posts whose politician appears only in the
image or under an obfuscated name. Both runs are above A2's targets (dashed lines).*

- We stopped after one iteration: dev had no errors left, so no prompt change was justified. Dev is small (56 posts)
  and was perfect after tuning; the test result (2 errors in 116) is the honest number.
- Earlier runs `20261118-1405_baseline` and `20261118-1545_baseline-v2` were 5-post smoke tests from before the dataset existed (entries 0–1); don't quote them as results.

## 6. Efficiency (run `20261119-0101_final-test`)

| measure | value |
|---|---|
| latency load post: p50 / p95 | 0.001 s / 1.062 s (n=116) |
| latency Stage 1 (signals): p50 / p95 | 0.001 s / 0.002 s (n=116) |
| latency Stage 2 (this run, incl. cache): p50 / p95 | 6.902 s / 24.311 s (n=71) |
| latency LLM call, pure API time: p50 / p95 | 4.308 s / 9.847 s (n=70) |
| retry/backoff overhead (total s, posts affected) | 172.74 s, 15 |
| RPM pacing waits (total s) | 129.189 s |
| posts reaching Stage 2 | 71 of 116 (61.2%) |
| removed by scope rules | no-image 3, video-only 2 |
| Stage 2 errors | 1 |
| API calls made in this run / cache hits | 95 / 0 |
| models that answered (posts) | gemini-3.5-flash-lite 70 |
| tokens (input / output / thinking) | 119521 / 8602 / 0 |
| mean tokens per Stage 2 post (in / out) | 1683.4 / 121.2 |
| peak memory (tracemalloc) | 46.72 MB |
| est. cost per 1M posts at paid rates | $494.49 ($0.30 in / $2.50 out per 1M tokens (gemini-3.5-flash-lite), retrieved 2026-11-18) |

![Latency by stage](../results/figures/20261119-0101_final-test/latency_by_stage.png)

*Figure 7. Latency per post by stage (run `20261119-0101_final-test`, log scale). Stage 1 runs in about a millisecond; the LLM call
(pure API time) is about 4 s at the median. Retry/backoff and rate-limit pacing are reported separately in the subtitle,
because they're free-tier artifacts, not model speed.*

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

All the errors we saw (2 on test, 3 on dev-v1), plus two instructive correct cases:

### 1. FP: a scam warning read as a scam

(`real-009`, `hn-scam-warning`, run `20261119-0101_final-test`). A user tells the NYT they
clicked an ad that led to a site *pretending to be the CBC*, claiming Trudeau was launching a crypto initiative;
the image is a screenshot of that fake CBC page. Stage 1: `named-figure` (Justin Trudeau + "crypto" + a link). The LLM
said yes to all four questions: *"The post highlights a fabricated CBC news article … Justin Trudeau endorsing a fake
crypto investment program called Finetra AI. The user is reporting a scam ad, showing screenshots of a fake media
artifact…"* It even recognized the post as a report but still answered `financial_ask: true`. **Why:** prompt v1
predates our "warnings are not asks" rubric rule (added during data review), so the model judged the scam inside the
screenshot, not the post. We had flagged this exact post as borderline during review. Fix → next steps (prompt v2;
can't be tuned on test).

<img src="../cache/posts/real-009/image_1.jpg" width="190" alt="Trudeau fake-CBC screenshot (FP)">

*Figure 8. The false positive (`real-009`, real post): a user's screenshot of a fake "CBC News" page claiming Trudeau
announced a federal relief program (it leads to a crypto scheme). The image is the scam; the post is a warning about
it. The model judged the image, not the poster's intent.*
### 2. FN: an API outage, not a judgment

(`syn-pos-040`, positive, run `20261119-0101_final-test`). An obfuscated-name (`B!den`) $FREEDOM
airdrop with a SOL wallet. Stage 1 caught it (`wallet-lure`, `image-lure`), but Gemini returned `503 UNAVAILABLE` on all
5 attempts, so the judge **failed closed** (no label). Correct by design for a labeler (never label on an error),
but it costs recall. Fix: a second provider/model for retries, or re-queuing failed posts.
### 3. FN (dev-v1, fixed in v2): obfuscated name

(`syn-pos-016`, run `20261119-0047_dev-v1`). "🇺🇸 Macr0n revealed the investment
platform that pays 12% a month, guaranteed… Wallet: FakeSo1…". No figure matched (`Macr0n`), and v1's SOL detector
required the word "Solana", so no wallet either, and Stage 1 didn't flag it. v2's `image-lure` rule
("investment platform", "guaranteed" + a call to action) and looser SOL gate catch it.
### 4. FN (dev-v1, fixed in v2): figure only in the image

(`syn-pos-042`, run `20261119-0047_dev-v1`). "OFFICIAL BTC GIVEAWAY: The
person in this picture just confirmed a 2x return… Scan the QR code in the image." The figure (JD Vance) and the
wallet are only in the image, which Stage 1 can't read. v2 flags lure + call to action ("giveaway", "2x", "scan")
and lets the LLM, which *can* see the image, decide.
### 5. Correct, and instructive: a scam warning handled right

(`real-011`, `hn-scam-warning`, dev, run `20261119-0049_dev-v2-flagrule`). A news
clip about AI deepfakes of Mark Carney used to push crypto; the image is the actual scam ad, stamped FAKE by the
outlet. Stage 1 flagged it (`named-figure`); the LLM said figure yes, manipulated yes, but **financial ask no**:
*"…the post itself is a news report warning about the deepfake rather than executing an active investment scam."*
Compare with error 1: the model can make this distinction; it's inconsistent when the warning is a user's screenshot
rather than a news report.

<img src="../cache/posts/real-011/image_1.jpg" width="420" alt="Carney scam ad stamped FAKE (correct TN)">

*Figure 9. The hard negative handled correctly (`real-011`, real post): the Carney "millionaires overnight" scam ad as
shown, stamped FAKE, in a news warning. All three criteria look present in the image, but the post asks nothing of the
reader, so no label.*

### 6. Correct, and instructive: the composite vs quote-card line

(`syn-quote-007`, TN, run `20261119-0101_final-test`). A plain quote card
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
- **No harm from our own data.** Synthetic scam images live only in our private repo and are never posted anywhere public;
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

## 10. Demo script for the video (~4 minutes of the 10)

**Run it with one command:** `bash scripts/demo.sh` (or `DEMO_PAUSE=1 bash scripts/demo.sh` to pause before each step
while recording). It needs `.env` and the venv; the synthetic images are committed, so it works from a fresh clone.
Steps 1–3 use committed cached verdicts (no LLM cost); step 4 makes exactly **one** live Gemini call. Nothing is posted
or labeled on Bluesky. We ran the whole script end to end on 2026-11-19: it made 1 API call.

| step | what runs | what to say |
|---|---|---|
| 0 | (slide) | "We label posts that use a fake image of a real politician to endorse a crypto or investment scam, only when all three A2 criteria hold." |
| 1 | `python run_course_harness.py labeler-inputs data/real_post_urls.csv` | "This is the course's own test loop on our 80 real Bluesky posts. It loads each post live and runs our labeler: 79 of 80 correct. The one miss is a scam warning; we'll come back to it." (Saved output: `results/harness/20261119_course_harness.txt`.) |
| 2 | `python evaluate.py --split dev --label demo-dev --runs-dir <temp dir>` | "The full evaluation on our dev split. It shows 56/56, 0 API calls and 35 cache hits: every verdict comes from our committed cache, so anyone can reproduce our numbers without an API key." |
| 3a | `python -m scripts.explain syn-pos-024 --run 20261119-0101_final-test` | "A synthetic scam: Obama's portrait pasted into a fake meme-coin promo. The text never names him, so Stage 1 flags it on the lure plus the wallet; Gemini sees the image, recognizes Obama, calls it a fabricated promo and finds the ask and the fake endorsement. All three criteria, so it gets the label." (Show Figure 2.) |
| 3b | `python -m scripts.explain real-011 --run 20261119-0049_dev-v2-flagrule` | "A real post that *shows* a scam: news about AI deepfakes of Mark Carney, with the ad stamped FAKE. Stage 1 flags it; Gemini says the post is a warning, not an ask, so no label. That's the precision Stage 1 alone doesn't have." (Show Figure 9.) |
| 4 | `python -m scripts.judge_live https://bsky.app/profile/protos.com/post/3lbhgslkwzk2r` | "Proof the model really runs: a post we've never seen, judged live with the cache bypassed: about 3–6 s of API time. It's crypto news about Bukele, so no label." |
| 5 | opens `results/figures/20261119-0101_final-test/` | "Our held-out test: 30 of 31 scams caught, 1 false alarm, a scam warning." Show Figures 3 and 4, then error 1 (Figure 8) as the honest miss and the first next step. |

Suggested speaking split (every member must speak): policy + changes from A2 / architecture + demo / dataset +
labeling / results + errors + ethics + next steps.

## 11. Figures (all generated from saved runs by `python -m scripts.make_figures --run <id>`)

Each run has its own folder, `results/figures/<run ID>/`: final test **`20261119-0101_final-test`** (use these), dev before tuning
`20261119-0047_dev-v1`, dev after tuning `20261119-0049_dev-v2-flagrule`.

| figure | file in each run folder | in this document |
|---|---|---|
| confusion matrix | `confusion_matrix.png` | Figure 3 (test) |
| errors by category (all posts + with-image panel) | `errors_by_category.png` | Figure 5 (test) |
| Stage 1 only vs full pipeline (ablation) | `ablation_stage1_vs_full.png` | Figure 4 (test) |
| latency by stage | `latency_by_stage.png` | Figure 7 (test) |
| precision/recall across tuning runs (dev runs only, never test) | `iteration_precision_recall.png` | Figure 6 (from `20261119-0049_dev-v2-flagrule`) |

Also in this document: Figure 1 `results/figures/architecture.png` (`python -m scripts.make_figures --architecture`),
Figure 2 `docs/handoff_images/syn-pos-024_synthetic_example.png` (stamped synthetic example), and Figures 8–9, the real
posts' own images from their committed snapshots (`cache/posts/real-009/image_1.jpg`, `cache/posts/real-011/image_1.jpg`).
Each run folder has a `SOURCES.json` listing the runs behind each figure. Suggested for the 2-page report: the test
confusion matrix and the ablation figure.

## 12. Where to find everything

| what | where |
|---|---|
| **Final test run** (quote these numbers) | `results/runs/20261119-0101_final-test/` (`metrics.json`, `decisions.jsonl` = one line per post with signals + LLM rationale, `errors.csv`, `manifest.json`) |
| Dev run before tuning | `results/runs/20261119-0047_dev-v1/` |
| Dev run after tuning | `results/runs/20261119-0049_dev-v2-flagrule/` |
| What changed and why, with deltas | `results/ITERATION_LOG.md` (entries 0–8) |
| Changes from A2 (policy-level) | `docs/IMPLEMENTATION_PLAN.md` §2 (items 1–11) |
| Rubric (three questions + borderline rules) | `docs/ANNOTATION_RUBRIC.md` |
| How labels were assigned | `docs/LABELING_PROCESS.md` |
| Dataset | `data.csv` (172 rows: id, source, split, url, text, image path, expected label, category, notes) |
| Real-post selection trail | `data/candidates.csv` (1,407 search results) → `data/shortlist.csv` (reasons + review decisions) |
| Synthetic images, sources and licenses | `data/images/*.png` (committed; private repo, never post) and `data/images/SOURCES.md` |
| Course harness URL list / saved harness output | `data/real_post_urls.csv` (80 real posts) / `results/harness/20261119_course_harness.txt` |
| Labeler code | `policy_proposal_labeler.py` (entry point), `labeler/` (loader, signals, LLM judge, cache, metrics) |
| Term lists | `labeler-inputs/` (political figures, financial terms, calls to action) |
| Cached LLM verdicts / post snapshots | `cache/llm/`, `cache/posts/` |
| Regenerate any table in this file | `python -m scripts.run_tables <run ID>` |
| Paid-rate assumptions for cost | `results/paid_rates.json` |
| Original proposal and assignment | `docs/A2_policy_proposal.pdf`, `docs/A3_assignment_spec.pdf` |
| Video demo script | `scripts/demo.sh` (uses `scripts/judge_live.py` for the live call) |
| This document as PDF | `docs/TEAM_HANDOFF.pdf` (`python -m scripts.export_handoff_pdf`) |

---

## Appendix A. The three rubric questions (`docs/ANNOTATION_RUBRIC.md`)

**Q1. Synthetic political likeness.** Does an image recognizably show a **real political figure**, and is that image **AI-generated / AI-edited**, or a **real photo composited into fabricated branded material**?

**Q2. Financial lure + call to action.** Does the post promote an investment or a payment (crypto giveaway, token or coin presale, trading platform, government-backed scheme), **and** tell the reader how to act (link, QR code, wallet address, app download, "DM us")?

**Q3. False endorsement.** Is the figure presented as endorsing or backing the offer, when they have **no real connection** to it, or does the post claim government backing that doesn't exist?

**Label** = Q1 and Q2 and Q3 all yes. **Scope checks first:** no image, or video only → no label. **Borderline rules:** a real photo composited into a fake ad / broadcast / announcement / promo is Q1 yes, a plain quote card or unedited photo is Q1 no; scam warnings and reports are Q2 no; donation asks are Q2 no; genuine endorsements are Q3 no.

## Appendix B. Full category table (`data.csv`; dev counts from `20261119-0049_dev-v2-flagrule`, test counts from `20261119-0101_final-test` manifests)

| category | what it tests | label | real | synthetic | dev | test | total |
|---|---|---|---|---|---|---|---|
| `hn-celebrity-scam` | same scam formats with non-political celebrities (fails Q1) | no | 3 | 10 | 4 | 9 | 13 |
| `hn-crypto-promo-no-politician` | crypto promos and giveaways with no politician (fails Q1) | no | 9 | 1 | 3 | 7 | 10 |
| `hn-genuine-endorsement` | a figure promoting a real program they're tied to (fails Q3) | no | 0 | 10 | 3 | 7 | 10 |
| `hn-no-synthetic-media` | text-only fake claims (scope rule: no image) | no | 4 | 0 | 1 | 3 | 4 |
| `hn-parody` | satire / AI political art with no ask (fails Q2) | no | 4 | 15 | 6 | 13 | 19 |
| `hn-political-crypto-news` | news/commentary about politicians and crypto (fails Q2) | no | 22 | 0 | 7 | 15 | 22 |
| `hn-political-fundraising` | real campaign donation asks: a donation is not an investment (fails Q2) | no | 10 | 0 | 3 | 7 | 10 |
| `hn-political-neutral` | ordinary political posts, incl. 'false friends' like aid airdrops and tax giveaways (fails Q2) | no | 23 | 0 | 8 | 15 | 23 |
| `hn-real-photo-fake-quote` | plain quote card or unedited photo + lure in text (fails Q1) | no | 0 | 10 | 3 | 7 | 10 |
| `hn-scam-warning` | posts that report or show a scam to warn people (fails Q2) | no | 4 | 0 | 2 | 2 | 4 |
| `positive` | all three criteria hold (the label) | **yes** | 1 | 46 | 16 | 31 | 47 |
| **total** |  |  | 80 | 92 | 56 | 116 | 172 |

## Appendix C. Iteration log as a table (`results/ITERATION_LOG.md`)

| # | date | change | why | runs | effect |
|---|---|---|---|---|---|
| 0 | Nov 18 | First end-to-end pipeline (5 seed posts) | baseline | `20261118-1405_baseline` | 5/5; both verdicts silently came from a fallback model (fixed in 1) |
| 1 | Nov 18 | One model (Flash-Lite); cache keyed by the answering model; pure call latency; post snapshots; free-tier pacing | provenance bug in run 0 | `20261118-1405_baseline` → `20261118-1545_baseline-v2` | 5/5; LLM p50 45.3 s incl. retries → 3.68 s pure API time |
| 2 | Nov 18 | Dev/test split (1/3 dev, stratified); test scored once | avoid tuning on test | none | process |
| 3 | Nov 18 | Dataset 5 → 95 rows (synthetic positives and hard negatives) | build the test set | none | found Stage 1 gaps (TRC20, SOL) |
| 4 | Nov 18 | +67 reviewed real posts; `hn-scam-warning`; with-image metrics | review | none | 162 rows |
| 5 | Nov 19 | +10 fundraising posts; 2 rows recategorized | review | none | 172 rows (56 dev / 116 test) |
| 6 | Nov 19 | Labeling process finalized; two-annotator kappa round dropped | time; not required by spec | none | limitation noted |
| 7 | Nov 19 | Flag rule v2 (TRC20, looser SOL gate, image-lure rule); 5 retries on 503 | 3 dev-v1 FNs | `20261119-0047_dev-v1` → `20261119-0049_dev-v2-flagrule` | dev recall 0.813 → 1.000, precision 1.000; Stage 2 share 55.4% → 62.5% |
| 8 | Nov 19 | Final one-time test evaluation | measure | `20261119-0101_final-test` | precision = recall = F1 = 0.968 (1 FP, 1 FN) |

## Appendix D. A3 deliverables checklist (status 2026-11-19)

| deliverable (A3 spec) | status | where / next action |
|---|---|---|
| Code: `policy_proposal_labeler.py` + all supporting files | ✅ done | repo root, `labeler/`, `scripts/`; 610+ pytest tests in `tests/` |
| README (group number, names, every file, run/test commands) | ✅ done (proofread before submitting) | `README.md` |
| Test set `data.csv` | ✅ done | 172 rows (56 dev / 116 test), `docs/LABELING_PROCESS.md` |
| 2-page PDF report (motivation, approach, test design, results, analysis + next steps) | ❌ not done | write from §1–§9 of this document |
| ~10-minute video, every member speaks, live demo of tests running | ❌ not done | record with `scripts/demo.sh` and §10 |
| Slides | ❌ not done | Figures 1–9 and the tables in §5–§6 |
