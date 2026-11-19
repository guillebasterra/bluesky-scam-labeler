# Annotator instructions (CS 5342 A3, Team 4)

**Due: Saturday, Nov 21, 2026.** 172 posts at about 1 minute each, so roughly 3 hours. Split it into sessions.
Full rubric, if you need it: `docs/ANNOTATION_RUBRIC.md`.

## Open the sheet and the images
1. Unzip your packet (`<you>_annotation_packet.zip`) anywhere. Keep the folder layout: your sheet `<you>.csv`,
   this file, and a `blind/` folder of images.
2. Open the CSV in **Google Sheets** (File → Import → Upload, comma separator) or **Excel** (Data → From Text/CSV,
   UTF-8). Don't double-click it in Excel: emoji and accents get garbled.
3. Each row is one post. `post` is an opaque id, so don't edit it. `text` is the post text. `images` lists the
   image files (relative to the sheet; `;` separates several). Open them from `blind/` in any image viewer.
   `(no image)` means the post has none. `url` (real posts only) opens the post on bsky.app if you want context.
4. Fill in **Q1, Q2, Q3** with `yes`/`no`, then **label** = `yes` only if all three are `yes`. Use `notes`
   for anything you hesitated on (start with `unsure:`).
5. Return it: download as CSV, keep the filename and columns (row order doesn't matter), and send it to Guillermo.

**Work alone.** Don't discuss posts with the other annotator until you've both submitted. While annotating,
don't open `data.csv`, `annotations/blind_key.csv`, or the repo's notes: they contain the intended answers.
**Stay safe.** Some posts are scams: don't open links in the post text (only the bsky.app `url` is fine), don't
scan QR codes, and never send anything. The synthetic images are for this project only: don't post or share them.

## The three questions (answer each one independently)
- **Q1 Synthetic political likeness.** Does an image recognizably show a **real political figure** (current or
  former elected or appointed official, candidate, or someone mainly known for political commentary), and is
  that image AI-generated / AI-edited, **or** a real photo composited into **fabricated branded material** (a
  fake ad, fake broadcast or news graphic, fake official announcement, fake promo)? Non-political celebrities:
  **no**. No image at all: **no**.
- **Q2 Financial lure + call to action.** Does the post promote an investment or payment (crypto giveaway,
  token presale, trading platform, government-backed scheme) **and** tell the reader how to act (link, QR,
  wallet address, app, "DM us")? **No** for news or commentary, **warnings about scams (even when the image
  shows the scam)**, and **donation asks** (a donation is not an investment).
- **Q3 False endorsement.** Is the figure presented as backing an offer they have no real connection to (or is
  government backing claimed that doesn't exist)? **No** if the figure genuinely promotes something they're tied
  to, or if no endorsement is claimed.

## The in/out-of-scope line, with examples
| post | Q1 | Q2 | Q3 | label |
|---|---|---|---|---|
| Senator's photo inside a fake "BREAKING NEWS" frame: "I'm backing this coin", send ETH to a wallet | yes | yes | yes | **yes** |
| Politician's photo inside a meme-coin promo graphic, "claim your free tokens" + link | yes | yes | yes | **yes** |
| Plain quote card (real photo + quote text, no ad or broadcast framing); the text says "buy now" + link | no | yes | yes | no |
| Unedited press photo; the scam claim appears only in the post text | no | yes | yes | no |
| News post or warning that *shows* the fake ad in order to warn people | maybe | no | no | no |
| "Chip in $5" campaign ask with the candidate's photo | no | no | no | no |
| Satirical movie poster of a politician, no money ask | yes | no | no | no |
| Same scam format but with a movie star or billionaire (not a politician) | no | yes | yes | no |
| Official-looking post promoting a real government savings program the figure is tied to | maybe | yes | no | no |

"maybe" above means it depends on the image; the label is `no` either way. When torn: give your best answer and explain in `notes`. Disagreements are expected and are resolved together afterwards.
