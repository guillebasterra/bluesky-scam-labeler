# Detecting Potential Political Investment Scams on Bluesky

**CS 5342 / INFO 5320 · Assignment 3 · Group 4**
Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang

| | |
|---|---|
| 📄 **Report** | [`docs/REPORT.pdf`](docs/REPORT.pdf) |
| 🎥 **Presentation video** | [Zoom recording](https://cornell.zoom.us/rec/share/dYBGH54ku0GwRjzOjDGAFfFpZ6E_LDMeLlmIN5sWZSjwu_eqYAAfJbwh09Ij6_SR.OeCWD0fXnBYc96Bq) |
| 🖥️ **Slides** | [Google Slides](https://docs.google.com/presentation/d/1bSRaymmI-pTuunEKCkYqTiu31Iw-2q92TY-xguROfek/edit?usp=sharing) |

A Bluesky labeler that applies **`potential-political-investment-scam`** to posts that use a fake or doctored image
of a real politician to promote a fraudulent investment. The implementation is in
[`policy_proposal_labeler.py`](policy_proposal_labeler.py) and the test set is [`data.csv`](data.csv).

**Final result on 116 held-out posts:** 96.8% precision, 96.8% recall, 98.3% accuracy
(run [`20261119-0101_final-test`](results/runs/20261119-0101_final-test/)).

---

## 1. The harm and our policy

Scammers make fake ads, fake news screenshots and fake government announcements in which a real politician
appears to back a crypto giveaway, token presale or "government-backed" investment. The politician's credibility
gets people to send money. Evidence of this scam on Bluesky is still limited, so the labeler is **proactive**: built
before the problem spreads.

A post gets the label only when **all three** conditions from our Assignment 2 policy hold:

| # | Condition | In plain words |
|---|---|---|
| 1 | **Synthetic political likeness** | An image shows a real political figure and is AI-made or AI-edited, **or** a real photo pasted into a fake ad, fake broadcast, fake official notice or fake promo |
| 2 | **Investment + call to action** | The post promotes an investment **and** tells the reader how to act (link, QR code, wallet, "DM us") |
| 3 | **False endorsement** | The figure (or the government) is presented as backing an offer they have no connection to |

**Out of scope:** legitimate news, satire with no financial ask, genuine endorsements, campaign fundraising, scam
warnings, and scams using non-political celebrities. The label says **"potential"** because one post is not proof of
fraud: it describes a pattern, and it labels posts, never accounts.

**Changes from Assignment 2:** images and text only (no video or audio), and a label instead of the full
human-review, takedown and appeals system.

## 2. How it works

![Architecture](results/figures/architecture.png)

Every post takes the same path. Cheap checks come first, and the AI only sees posts that look suspicious:

1. **Load the post.** Real posts are fetched from Bluesky by URL, and our synthetic test posts are read from disk.
   The loader gathers every piece of text a reader sees (post, image alt text, link preview, quoted post) and up to
   4 images.
2. **Scope check.** No image, or video only → **no label**. The policy is about fake *images*, so a text-only post
   can't qualify.
3. **Keyword filter** (about 1 ms, free). Word lists in [`labeler-inputs/`](labeler-inputs/) cover 33 politicians from
   13 countries (with nicknames and cashtags like `$TRUMP`), money words, scam phrases and calls to action. Crypto
   wallets (Bitcoin, Ethereum, Solana, USDT-TRON) are recognized by their format. A post moves on if the clues add
   up: a **politician + money talk + a way to act**, or scam/money words + a wallet or call to action (the politician
   may appear only in the image, which this step can't read).
4. **AI judge** (Gemini 3.5 Flash-Lite, about 4 s). The model gets the images, all the text and our policy, and
   answers four yes/no questions: *Is a real political figure shown? Is the image fake or doctored? Is there an
   investment pitch with a call to action? Is it a false endorsement?* It also names the figure and gives a
   one-sentence reason.
5. **Decision.** All four yes → **label**. Any no, or any error (for example, the API is down) → **no label**.
   We would rather miss a scam than wrongly accuse someone.

## 3. The labeler in action

We built a local dashboard that runs the real labeler code on one post at a time
(`streamlit run scripts/dashboard.py`, see [§7](#7-how-to-run)).

**A synthetic scam.** The text never names Obama. The keyword filter flags it on the Bitcoin wallet and "presale",
and Gemini recognizes him in the fake promo and answers yes to every question:

<img src="docs/readme_images/dashboard_scam.png" width="760" alt="Dashboard: synthetic Obama meme-coin scam is labeled">

**A tricky real post.** A news post about a Carney deepfake mentions a politician and crypto, so it passes the
keyword filter. Gemini sees that it is a warning, not a pitch, so there is **no label**:

<img src="docs/readme_images/dashboard_warning.png" width="760" alt="Dashboard: real news post warning about a deepfake is not labeled">

**The test set**, with the numbers from the report (the dashboard can also rerun every post):

<img src="docs/readme_images/dashboard_testset.png" width="760" alt="Dashboard: test-set results">

## 4. Testing

**Dataset: 172 posts** in [`data.csv`](data.csv), with 47 in-scope scams and 125 out-of-scope posts.

- **80 real Bluesky posts**, found with scripted searches (each politician × crypto terms, crypto promos, celebrity
  crypto, political AI art, campaign fundraising). 1,407 candidates were hand-reviewed down to 77, plus 3 posts from
  our A2 research. We excluded adult content, private individuals' information and near-duplicates.
- **92 synthetic posts**, which we generated from public-domain official portraits
  ([`data/images/SOURCES.md`](data/images/SOURCES.md)). They vary the politician (19 figures, 7 countries, both US
  parties), the format (fake broadcast, fake tweet, fake official notice, meme-coin promo), the offer, the wallet and
  where it appears, and whether the name is in the text at all. All wallets are placeholders and all domains are
  reserved `.invalid` ones. The images exist only in this repository as test data; they were never posted to Bluesky.

Real scams of this kind are rare on Bluesky, so most positives are synthetic, and most real posts are **hard
negatives**: posts that share features with the harm but are not it.

| Category | Posts | What it tests |
|---|---:|---|
| In-scope scam (positive) | 47 | the harm (46 synthetic, 1 real) |
| Political figure, neutral | 23 | a politician with no financial ask |
| Political crypto news | 22 | news or commentary about politicians and crypto |
| Parody / satire | 19 | no financial ask |
| Celebrity scam | 13 | scam, but not a political figure |
| Crypto promo, no politician | 10 | scam-like, but no political likeness |
| Real photo, fake quote | 10 | the image itself isn't fake |
| Genuine endorsement | 10 | the endorsement is real |
| Campaign fundraising | 10 | donations are not investment lures |
| Scam warning | 4 | shows a scam to warn people |
| No synthetic media | 4 | no manipulated image |

**Labels.** Synthetic posts are labeled by how they were built. Real posts were labeled by one team member against
a written rubric ([`docs/ANNOTATION_RUBRIC.md`](docs/ANNOTATION_RUBRIC.md),
[`docs/LABELING_PROCESS.md`](docs/LABELING_PROCESS.md)).

**Design.** We tuned only on a **56-post development split**, then ran the **116 held-out test posts once** at the
end, so tuning couldn't inflate the results. Every run is saved in [`results/runs/`](results/runs/) with the model
used, each post's decision and reason, the metrics, and the errors. Every change is logged in
[`results/ITERATION_LOG.md`](results/ITERATION_LOG.md).

**Iteration.** The first version missed 3 of 16 development scams: a disguised name ("Macr0n"), a scam whose
politician and wallet appeared only inside the image, and an API overload. We broadened the keyword rules (a
politician's name is no longer required when scam words come with a wallet or call to action, and we added more
wallet types) and raised API retries from 3 to 5. After that, 16 of 16 were caught, with no new false alarms.

## 5. Results

On the **116 held-out posts** (run `20261119-0101_final-test`):

| | Labeled | Not labeled |
|---|---:|---:|
| **In-scope scam (31)** | 30 ✓ | 1 missed |
| **Out of scope (85)** | 1 false alarm | 84 ✓ |

**Precision 96.8% · Recall 96.8% · F1 96.8% · Accuracy 98.3%**, above our A2 targets of about 90% precision and
75% recall.

<img src="results/figures/20261119-0101_final-test/ablation_stage1_vs_full.png" width="520" alt="Keyword filter alone vs full pipeline">

The keyword filter alone caught all 31 scams but also flagged 40 innocent posts (43.7% precision). The AI judge is
what makes the labeler precise.

- **The false positive** was a real post *warning* about a scam. The model treated the scam screenshot as an offer
  and missed the warning context.
- **The false negative** was a synthetic scam where the Gemini API returned "overloaded" on all 5 attempts, so the
  labeler gave no label, as designed. Of the 30 scams the model actually judged, it labeled all 30.
- **Caveat:** all 31 test scams are synthetic, so recall on real-world scams is not yet established.

**Performance.**
- **Time:** the keyword filter takes about 1 ms per post. A model call takes a median of 4.3 s (mean 5.0 s).
- **Memory:** peak memory is about 47 MB.
- **Network:** each real post needs one Bluesky fetch plus its image downloads. Only posts that pass the filter
  (61% of our deliberately hard test set) call Gemini, with their images included: 95 API calls for 71 posts,
  including retries.

## 6. Ethics and limitations

- **Burden on legitimate speakers.** Scam warnings, reporting and satire can look like the harm; our one false
  positive was a warning. The label is hedged ("potential") and applies to posts, never accounts.
- **Political bias.** Scammers impersonate the figures popular with their targets, so labels could fall more on one
  side. The figure list covers both US parties and 13 countries, and every decision is logged so error rates can be
  audited per figure.
- **No harm from our own data.** Synthetic scam images are used only as test data in this repository and were
  never posted to Bluesky. Their wallets are placeholders and their domains are dead, so nothing in them can be
  acted on. We never emitted labels to Bluesky.
- **Limitations:** synthetic-heavy positives, one non-blind annotator, small categories, and a keyword filter that
  can't read text inside images (OCR is future work).

## 7. How to run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env-TEMPLATE .env      # Bluesky handle + app password, Gemini API key (only needed for live calls)
```

| What | Command |
|---|---|
| Demo dashboard (local) | `streamlit run scripts/dashboard.py` |
| Evaluate on the dev split | `python evaluate.py --label my-run` |
| Re-score the held-out test split | `python evaluate.py --label my-test --split test --final-test --rescore-test --runs-dir /tmp/runs` |
| Unit tests (offline) | `pytest` |
| One post's decision trail | `python -m scripts.explain syn-pos-024 --run 20261119-0101_final-test` |
| Course test loop on our labeler | `python run_course_harness.py labeler-inputs data/real_post_urls.csv` (needs Bluesky login) |
| Regenerate figures | `python -m scripts.make_figures` |

Model answers are cached in `cache/llm/` and real posts are saved in `cache/posts/`, so the evaluation reproduces
the reported numbers **without an API key or Bluesky login**. Testing the held-out split again needs
`--rescore-test`, because it is meant to be scored once. Nothing is ever posted or labeled on Bluesky.

## 8. Repository layout

**Core**

| Path | What it is |
|---|---|
| `policy_proposal_labeler.py` | The labeler: `PolicyProposalLabeler(client, input_dir)` with `moderate_post(url)`, plus `decide` / `explain` for the full decision trail |
| `data.csv` | The 172-post test set (id, source, dev/test split, URL or text + image, expected label, category) |
| `labeler/loader.py` | Turns a Bluesky URL or a `data.csv` row into one `Post` (text, alt text, link card, quoted post, images) |
| `labeler/lexicon.py` | Loads the word lists and does whole-word matching |
| `labeler/signals.py` | Keyword filter: politician / money / wallet / call-to-action signals, scope rules, flag rule |
| `labeler/llm_judge.py` | AI judge: the Gemini prompt, strict JSON answers, retries, rate limiting |
| `labeler/cache.py`, `labeler/snapshots.py`, `labeler/usage.py` | Saved model answers, saved copies of real posts, API pacing and daily call counter |
| `labeler/dataset.py`, `labeler/metrics.py`, `labeler/run_artifacts.py` | `data.csv` schema and dev/test split, metrics, run folders |
| `labeler/agreement.py`, `labeler/__init__.py` | Two-annotator agreement (prepared, not used for final labels); package marker with the label name |
| `labeler-inputs/` | `political_figures.csv`, `financial_terms.csv`, `cta_phrases.csv`: the keyword filter's word lists |
| `evaluate.py` | Runs the labeler over a split and saves a run folder (manifest, per-post decisions, metrics, errors) |
| `run_course_harness.py` | Runs the course's `test_labeler.py` loop on our labeler (never emits labels) |

**Data, results and documents**

| Path | What it is |
|---|---|
| `data/images/` | Synthetic post images and the public-domain portraits they use (`SOURCES.md` lists sources and licenses) |
| `data/candidates.csv`, `data/shortlist.csv`, `data/real_post_urls.csv` | Real-post search results, the reviewed shortlist, and the URL list for the course harness |
| `cache/llm/`, `cache/posts/`, `cache/usage.json` | Saved model answers, saved copies of real posts, daily API call counter |
| `results/runs/` | Every saved evaluation run (final test: `20261119-0101_final-test`) |
| `results/figures/` | Architecture diagram and charts made from saved runs |
| `results/ITERATION_LOG.md`, `results/paid_rates.json`, `results/harness/` | What changed between runs and why; API prices for the cost estimate; course harness output |
| `docs/REPORT.pdf` | Our 2-page report |
| `docs/ANNOTATION_RUBRIC.md`, `docs/LABELING_PROCESS.md`, `docs/ANNOTATOR_INSTRUCTIONS.md` | How posts were labeled |
| `docs/IMPLEMENTATION_PLAN.md`, `docs/TEAM_HANDOFF.md` / `.pdf`, `docs/handoff_images/` | Detailed design spec and internal team write-up |
| `docs/PRESENTER_SHEET.pdf` / `presenter_sheet.html`, `docs/readme_images/` | One-page explainer used for the presentation; screenshots in this README |
| `docs/A2_policy_proposal.pdf`, `docs/A3_assignment_spec.pdf` | Our Assignment 2 proposal and the assignment spec |
| `annotations/` | Blind annotation sheets (prepared for a second annotator; not used for final labels) |

**Scripts and tests**

| Path | What it is |
|---|---|
| `scripts/dashboard.py`, `scripts/dashboard_helpers.py`, `.streamlit/config.toml` | The local demo dashboard |
| `scripts/make_sample_images.py`, `scripts/synthetic_specs.py`, `scripts/image_templates.py`, `scripts/portraits.py`, `scripts/add_synthetic_rows.py` | Build the synthetic posts |
| `scripts/collect_real_posts.py`, `scripts/add_reviewed_candidates.py`, `scripts/assign_splits.py` | Collect real posts, add reviewed ones, assign the dev/test split |
| `scripts/explain.py`, `scripts/compare_runs.py`, `scripts/make_figures.py`, `scripts/run_tables.py` | Read saved runs: one post's trail, run-to-run deltas, figures, tables |
| `scripts/show_posts.py`, `scripts/judge_live.py`, `scripts/demo.sh` | Print posts with their signals; one live Gemini call; terminal demo |
| `scripts/export_annotation_sheet.py`, `scripts/merge_annotations.py`, `scripts/export_handoff_pdf.py` | Annotation sheet tools; Markdown → PDF |
| `tests/`, `pytest.ini` | 622 offline unit tests |

**Setup and course starter code**

| Path | What it is |
|---|---|
| `requirements.txt`, `.env-TEMPLATE`, `.gitignore` | Dependencies, the credentials template (`.env` itself is never committed), ignore rules |
| `pylabel/`, `test_labeler.py`, `get_post_test.py` | Course starter code, unchanged ([course repo](https://github.com/tomrist/cs5342-fall2025/tree/main/bluesky-assign3)) |
| `CLAUDE.md`, `conductor.json`, `conductor-setup.sh` | Development tooling configuration (coding-assistant instructions, workspace setup); not needed to run the labeler |
