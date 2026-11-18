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
- **Before → after:** (none) → see the runs listed below
- **Deltas:** n/a
- **Plan §2:** items 1–8 as of this commit
