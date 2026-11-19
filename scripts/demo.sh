#!/usr/bin/env bash
# Video demo for CS 5342 A3 (Team 4), in the order of docs/TEAM_HANDOFF.md §10.
#
#   bash scripts/demo.sh                 # run all steps
#   DEMO_PAUSE=1 bash scripts/demo.sh    # wait for Enter between steps (for recording)
#
# Needs .env (Bluesky login + GEMINI_API_KEY) and the venv. Steps 1-3 use committed cached verdicts
# (no LLM cost); step 4 makes ONE live Gemini call; nothing is ever posted or labeled on Bluesky.
set -uo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-.venv/bin/python}"
FINAL_TEST_RUN="20261119-0101_final-test"
DEV_RUN="20261119-0049_dev-v2-flagrule"
SYNTHETIC_EXAMPLE="syn-pos-024"     # Obama composited into a fake meme-coin promo (test split, true positive)
WARNING_EXAMPLE="real-011"          # real post: news showing a Carney scam ad stamped FAKE (dev split, true negative)
LIVE_URL="${DEMO_URL:-https://bsky.app/profile/protos.com/post/3lbhgslkwzk2r}"  # not in data.csv, so never cached
FIGURES="results/figures/$FINAL_TEST_RUN"

step() {
  echo
  echo "════════════════════════════════════════════════════════════════════════════"
  echo "  $1"
  echo "════════════════════════════════════════════════════════════════════════════"
  if [ "${DEMO_PAUSE:-0}" = "1" ]; then read -r -p "  (press Enter to run) " _; fi
}

quiet() { grep -v -E "httpx|^INFO|^WARNING" || true; }

if [ ! -f .env ]; then echo "Missing .env (copy .env-TEMPLATE and fill it in)."; exit 1; fi
if [ ! -f "data/images/$SYNTHETIC_EXAMPLE.png" ]; then
  echo "Synthetic images missing (they're committed; was the checkout partial?); rebuilding them now..."
  "$PY" -m scripts.make_sample_images
fi

step "1/5  The course's test loop on our labeler: 80 real Bluesky posts (cached verdicts)"
"$PY" run_course_harness.py labeler-inputs data/real_post_urls.csv 2>&1 | quiet

step "2/5  Evaluate on the dev split: Stage 1 + Gemini judge, verdicts from the committed cache"
DEMO_RUNS="$(mktemp -d)"
"$PY" evaluate.py --split dev --label demo-dev --runs-dir "$DEMO_RUNS" 2>&1 | quiet | tail -6
echo "  (demo run written to $DEMO_RUNS, not to results/runs/)"

step "3/5  Why a post was labeled: a synthetic scam ($SYNTHETIC_EXAMPLE) and a real scam WARNING ($WARNING_EXAMPLE)"
"$PY" -m scripts.explain "$SYNTHETIC_EXAMPLE" --run "$FINAL_TEST_RUN"
echo
"$PY" -m scripts.explain "$WARNING_EXAMPLE" --run "$DEV_RUN"

step "4/5  One LIVE, uncached Gemini call on a post the labeler has never seen"
"$PY" -m scripts.judge_live "$LIVE_URL" 2>&1 | quiet

step "5/5  Figures from the final test run ($FIGURES)"
ls "$FIGURES"
if command -v open >/dev/null 2>&1; then open "$FIGURES"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$FIGURES"; fi
echo
echo "Done. Full write-up: docs/TEAM_HANDOFF.md (PDF: docs/TEAM_HANDOFF.pdf)"
