# How `expected_labels` in `data.csv` were assigned

The A3 spec asks for a labeled test set. It does not require inter-annotator agreement, so we dropped the
planned two-annotator / Cohen's kappa round for time. Labels come from two sources:

## 1. Synthetic posts (92 rows): labeled by construction
Every synthetic post was **designed** to sit on one side of the policy line (`scripts/synthetic_specs.py`):
- **Positives (45 + `syn-001`):** a real political figure's public-domain portrait composited into fabricated
  branded material (fake broadcast, fake tweet screenshot, fake official announcement, meme-coin promo), plus a
  financial lure with a call to action, plus a false endorsement. All three A2 criteria hold by design, so the
  label is `potential-political-investment-scam`.
- **Hard negatives:** each is built to fail exactly one criterion. Real photo with a fake quote fails Q1 (no
  fabricated framing). Celebrity scam fails Q1 (not a political figure). Parody fails Q2 (no ask). Genuine
  endorsement of a real program fails Q3. `syn-002` (crypto promo with no politician) fails Q1. Label `[]`.
- Each row's `notes` records its design (template, figure, offer, wallet type and location, CTA, and why it's
  negative), so every label can be traced back to the spec that produced it.

## 2. Real posts (80 rows): labeled by Guillermo
The 3 seed posts (`real-001`–`003`) come from the A2 proposal and its enforcement examples: `real-002` (the
`$TRUMP` airdrop with a manipulated Trump ad) is the **only real positive**, labeled in A2. The other 77 came
from `scripts/collect_real_posts.py` → `data/candidates.csv` → hand-picked `data/shortlist.csv`
(one-line reason each). Guillermo reviewed every shortlisted post against `docs/ANNOTATION_RUBRIC.md`,
accepting or rejecting it and setting its category. The category determines the label: only `positive` gets the
label, and none of the 77 reviewed posts was judged positive (A2 also found in-scope real posts to be very rare). The review decision and any
recategorization are recorded in `data/shortlist.csv` (`review_decision`, `review_notes`) and in each row's notes.

## Borderline rules (written into the rubric so they're applied consistently)
| case | rule | rubric |
|---|---|---|
| **Scam warnings / reports** (screenshot of a fake ad, news about deepfake crypto scams) | Q2 = no: the post isn't asking the reader to act, even when the image *is* the scam | Q2 "Warnings and reports are not asks"; `hn-scam-warning` |
| **Campaign fundraising** (ActBlue / WinRed / "chip in") | Q2 = no: a donation is not an investment lure | Q2 "Donations are not investments"; `hn-political-fundraising` |
| **Composites vs quote cards** | Real photo composited into a fake ad / broadcast / announcement / promo = Q1 yes; a plain quote card or unedited photo with the claim only in the text = Q1 no | Q1 + plan §2 item 5 |
| **Genuine endorsements** | A figure promoting something they're actually tied to = Q3 no | Q3; `hn-genuine-endorsement` |
| **No image / video only** | Out of scope before the questions (we handle images + text only) | Scope checks; plan §2 items 7–8 |

## Limitations (also in the report)
- **Not blind and not independent:** one person labeled the real posts, knowing the categories the shortlist
  proposed. Synthetic labels follow the designer's intent. There is no agreement statistic.
- Borderline cases (e.g. a scam warning whose image is the scam ad) could reasonably be labeled differently. The
  rubric rules above make our choice explicit and consistent, but not uncontroversial.

## Optional: two-annotator check (tools kept, not used)
`scripts/export_annotation_sheet.py` (blind sheets + packets), `scripts/merge_annotations.py` and
`labeler/agreement.py` (Cohen's kappa, adjudication) still work, and `annotations/A.csv` / `B.csv` were exported.
If time allows, a future round could measure agreement. The current labels don't depend on them.
