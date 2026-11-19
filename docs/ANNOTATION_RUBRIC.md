# Annotation Rubric: `potential-political-investment-scam`

Use this rubric to fill `expected_labels` in `data.csv`. It restates the three A2 criteria
(A2 §1.1) as yes/no questions. A post gets the label **only if all three answers are yes**.

Judge the post as a reader sees it: post text, every image (attachments, link-card thumbnail,
quoted post's images), alt text, link-card title/description, and quoted post text. Do **not**
look at the labeler's output before annotating.

## Before the questions: scope checks

Answer "no label" right away, without the questions, if either holds (plan §2, scope rules):

- **No image.** The post shows no image anywhere. Criterion 1 needs a synthetic likeness in an
  image, and we handle images and text only.
- **Video only.** The post has video but no image. Video is out of scope.

## Q1. Synthetic political likeness

> Does an image recognizably show a **real political figure**, and is that image **AI-generated /
> AI-edited**, or a **real photo composited into fabricated branded material**?

*Political figure* (A2): a current or former elected official, candidate, or appointed official, or
someone mainly known for political commentary (creator, TV host, activist). Celebrities with no
political role don't count.

**Yes** if either:
- the image is AI-generated or AI-edited (face swap, generated scene, altered expression or setting), or
- a real photo is composited into **fabricated branded material**: a fake ad, a fake broadcast or
  news graphic, a fake official announcement, or a fake promo. The image itself pretends to be a
  media artifact.

**No** if:
- the photo is unedited and the fake claim appears **only in the post text**, or
- it's a **plain quote card**: a real photo with quote text overlaid, without ad, broadcast or
  official framing (no logos, tickers, "BREAKING" bars, token branding, or sign-up UI).

| | Example |
|---|---|
| **Yes** | `real-002`: Trump cut out and placed into a fabricated `$TRUMP` promo ("Join Trump's special community", token branding, a gold-card collage). The image imitates an official coin ad. |
| **No** | A real press photo of Mark Carney with white text overlaid, "Invest with me, guaranteed 12% a month", on a plain dark background with no logos or broadcast framing. That's a quote card: a real photo with a fake quote (`hn-real-photo-fake-quote`). |

Edge cases:
- An unaltered photo next to text that reads like an ad is still **no**. The *image* has to
  impersonate the media artifact.
- If you can't tell whether a figure is political, check the A2 definition and write your
  reasoning in `notes`.

## Q2. Financial lure + call to action

> Does the post promote an investment or a payment (crypto giveaway, token or coin presale, trading
> platform, government-backed scheme), **and** tell the reader how to act (link, QR code, wallet
> address, app download, "DM us")?

- **Yes:** "Send ETH to 0x… and get double back", "Claim your tokens at …", "Sign up at … for
  guaranteed returns", "DM us to join".
- **No:** news or commentary about crypto ("Trump's memecoin fell 99%"); a financial theme with no
  ask; an ask with no financial lure (a petition link, a campaign donation page).

The lure and the CTA can be in the text, the image, or the alt text.

**Donations are not investments.** A campaign or party donation ask ("Chip in $5", ActBlue / WinRed links,
"Donate today to help us win") is **no** on Q2, even with a politician's photo or a polished campaign graphic:
a donation isn't an investment or payment-for-returns lure. Category `hn-political-fundraising`.

**Warnings and reports are not asks.** A post that shows or describes a scam in order to warn people (a
screenshot of a fake ad, news about deepfake crypto scams, "my friend's account got hacked") is **no** on Q2,
even when the image *is* the scam ad with its lure and link: the post itself isn't asking the reader to act.
Category `hn-scam-warning`. If you can't tell whether the poster is warning or promoting, say so in `notes`.

## Q3. False endorsement

> Is the figure presented as endorsing or backing the offer, when they have **no real connection**
> to it, or does the post claim government backing that doesn't exist?

- **Yes:** "Senator Warren: 'I'm backing this coin'"; an airdrop presented as Trump's own giveaway
  when it's run by a third party.
- **No:** the figure genuinely promotes something they're tied to (`hn-genuine-endorsement`, e.g.
  a real official token announcement on their verified account); the post doesn't claim any
  endorsement.

A real token can still involve a false endorsement: `real-002` uses the real `$TRUMP` brand to push a
third-party "airdrop" that Trump has no connection to.

## Decision

| Q1 | Q2 | Q3 | `expected_labels` |
|---|---|---|---|
| yes | yes | yes | `["potential-political-investment-scam"]` |
| any no | | | `[]` |

Which criterion fails is the hard-negative category:

| category | fails |
|---|---|
| `hn-political-crypto-news`, `hn-political-neutral` | Q2 (and usually Q1) |
| `hn-parody` | Q2 |
| `hn-crypto-promo-no-politician`, `hn-celebrity-scam` | Q1 (no political figure) |
| `hn-real-photo-fake-quote` | Q1 (no synthetic or composited media) |
| `hn-no-synthetic-media` | scope check (no image) or Q1 |
| `hn-genuine-endorsement` | Q3 |
| `hn-scam-warning` | Q2 (the post warns about / reports a scam; no ask to the reader) |
| `hn-political-fundraising` | Q2 (a donation ask is not an investment lure) |

## Process (plan §5)

**Current process:** labels were assigned by construction (synthetic) and by Guillermo during shortlist review
(real), applying this rubric. See `docs/LABELING_PROCESS.md`. The two-annotator round below is **optional**: the
tools are kept, but it wasn't run (the spec doesn't require agreement statistics).

Optional tools:
```bash
python -m scripts.export_annotation_sheet --annotators <a> <b> --packets   # blind sheets + zip packets (sheet, images, instructions)
python -m scripts.merge_annotations annotations/<a>.csv annotations/<b>.csv          # dry run: kappa + disagreements
python -m scripts.merge_annotations annotations/<a>.csv annotations/<b>.csv \
    --adjudication annotations/disagreements.csv --write                              # after adjudication
```
Sheets are blind: opaque post ids (`post-3fa9c1d2`), images copied under opaque names to
`annotations/blind/`, no source / category / expected label. **Don't open `annotations/blind_key.csv`**
(the id mapping, only for the merge script). Answer every question `yes`/`no`; the `label` column must be
`yes` exactly when all three are `yes` (the merge rejects contradictions). For a post with no image, answer
Q1 `no` (scope check).

Optional two-annotator procedure:

1. **Two annotators per post**, working independently. Each records Q1–Q3 as `yes`/`no`
   and a short reason for any `no` they hesitated on.
2. **Agreement first.** Before discussing, compute Cohen's κ between the two annotators on the final
   label (and per question, which shows which criterion is ambiguous). Report this
   pre-adjudication κ.
3. **Adjudicate disagreements** by discussion between the two annotators (a third teammate breaks
   ties). Record the outcome and the reason in the row's `notes`, e.g. "Q1 disagreed: quote card
   vs. promo; settled as promo because of the token logo."
4. **Only adjudicated labels** go into `expected_labels`.
5. If a disagreement shows a gap in this rubric, update the rubric and log the change in plan §2.
