"""Build the report figures from saved runs only (plan §6.1). Never calls the labeler.

    python -m scripts.make_figures                 # latest full run
    python -m scripts.make_figures --run <run_id>  # a specific full run

Writes PNGs to results/figures/<run_id>/ plus SOURCES.json, which records the run IDs
behind each figure so the report can cite them. The iteration trend uses only tuning
runs (dev split only: no test runs, and not the 5-post smoke runs from before the split).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  (backend must be set first)

from labeler.run_artifacts import (  # noqa: E402
    MANIFEST_FILE,
    METRICS_FILE,
    MODE_FULL,
    RUNS_DIR,
    latest_run,
    list_runs,
    read_json,
)

FIGURES_ROOT = Path("results/figures")
FIGURES_DIR = FIGURES_ROOT  # set per run in main()

# Reference palette (dataviz skill), light mode. Categorical slots in fixed order.
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]  # blue, orange, aqua (validated; aqua needs direct labels)
BLUE_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#104281"]
BAR_GAP = 2  # px of surface between adjacent fills
DPI = 200


def apply_style() -> None:
    """Recessive axes and grid, ink-colored text, a light surface."""
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID, "axes.labelcolor": INK_SECONDARY, "axes.titlecolor": INK,
        "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.color": INK_SECONDARY, "ytick.color": INK_SECONDARY, "text.color": INK,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "font.size": 10, "legend.frameon": False,
    })


def subtitle(axis, text: str) -> None:
    """Small secondary-ink line under the title naming the source run."""
    axis.text(0, 1.02, text, transform=axis.transAxes, fontsize=8, color=INK_SECONDARY, va="bottom")


def save(figure, name: str, tight: bool = True) -> Path:
    """Write a PNG; `tight=False` keeps margins the caller set explicitly."""
    path = FIGURES_DIR / name
    if tight:
        figure.tight_layout()
    figure.savefig(path, dpi=DPI)
    plt.close(figure)
    return path


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def confusion_matrix(metrics: dict, run_id: str) -> Path:
    """2x2 counts, single-hue sequential shading, every cell labeled."""
    overall = metrics["overall"]
    cells = [[overall["tp"], overall["fn"]], [overall["fp"], overall["tn"]]]
    peak = max(max(row) for row in cells) or 1
    figure, axis = plt.subplots(figsize=(4.6, 4.0))
    axis.grid(False)
    for row, values in enumerate(cells):
        for column, value in enumerate(values):
            step = round(value / peak * (len(BLUE_RAMP) - 1))
            axis.add_patch(plt.Rectangle((column, 1 - row), 1, 1, facecolor=BLUE_RAMP[step],
                                         edgecolor=SURFACE, linewidth=BAR_GAP))
            label_color = "white" if step >= 4 else INK
            name = [["TP", "FN"], ["FP", "TN"]][row][column]
            axis.text(column + 0.5, 1.5 - row, f"{value}\n{name}", ha="center", va="center",
                      fontsize=13, color=label_color, fontweight="bold")
    axis.set_xlim(0, 2), axis.set_ylim(0, 2)
    axis.set_xticks([0.5, 1.5], ["labeled", "not labeled"])
    axis.set_yticks([1.5, 0.5], ["should label", "should not"])
    axis.set_xlabel("predicted"), axis.set_ylabel("expected")
    axis.spines[:].set_visible(False)
    axis.set_title("Confusion matrix (full pipeline)", pad=18)
    subtitle(axis, f"run {run_id} · n={overall['n']}")
    return save(figure, "confusion_matrix.png")


def draw_error_panel(axis, per_category: dict, categories: List[str], title: str, name_rows: bool) -> None:
    """Horizontal FP / FN bars per category; tick labels give the category (if name_rows) and its n."""
    fps = [per_category.get(c, {}).get("fp", 0) for c in categories]
    fns = [per_category.get(c, {}).get("fn", 0) for c in categories]
    counts = [per_category.get(c, {}).get("n", 0) for c in categories]
    positions = range(len(categories))
    height = 0.38
    axis.grid(axis="y", visible=False)
    fp_bars = axis.barh([p - height / 2 for p in positions], fps, height, color=SERIES[1],
                        edgecolor=SURFACE, linewidth=BAR_GAP, label="false positives")
    fn_bars = axis.barh([p + height / 2 for p in positions], fns, height, color=SERIES[0],
                        edgecolor=SURFACE, linewidth=BAR_GAP, label="false negatives")
    for bars, values in ((fp_bars, fps), (fn_bars, fns)):
        for bar, value in zip(bars, values):
            axis.text(bar.get_width() + 0.05, bar.get_y() + bar.get_height() / 2, str(value),
                      va="center", fontsize=8, color=INK_SECONDARY)
    labels = [f"{c}  (n={n})" if name_rows else f"n={n}" for c, n in zip(categories, counts)]
    axis.set_yticks(list(positions), labels)
    axis.invert_yaxis()
    axis.set_xlim(0, max(fps + fns + [1]) * 1.15 + 0.5)
    axis.xaxis.get_major_locator().set_params(integer=True)
    axis.set_xlabel("posts")
    axis.set_title(title, fontsize=10, loc="left")


def errors_by_category(metrics: dict, run_id: str) -> Path:
    """FP and FN counts per category: all posts, and the with-image subset where Stage 2 runs.

    Posts without an image are always unlabeled by the scope rule, so the second panel shows
    the categories where the decision is non-trivial. Older runs (no subset) get one panel.
    """
    categories = list(metrics["per_category"])
    subset = metrics.get("with_image_subset")
    panels = [(metrics["per_category"], "all posts")]
    if subset:
        panels.append((subset["per_category"], f"posts with an image\n(Stage 2 can run), n={subset['n']}"))
    widths = [7, 4.5][: len(panels)]
    figure, axes = plt.subplots(1, len(panels), figsize=(sum(widths), 0.55 * len(categories) + 2.6),
                                squeeze=False, gridspec_kw={"width_ratios": widths})
    for index, (axis, (per_category, title)) in enumerate(zip(axes[0], panels)):
        draw_error_panel(axis, per_category, categories, title, name_rows=index == 0)
    handles, labels = axes[0][0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", ncol=2, bbox_to_anchor=(0.5, 0.0))
    figure.text(0.01, 0.975, "Errors by category", fontweight="bold", color=INK, fontsize=12, va="top")
    without = subset["without_image"]["n"] if subset else None
    note = f"run {run_id}" + (f" · {without} post(s) without an image are unlabeled by the scope rule" if subset else "")
    figure.text(0.01, 0.925, note, fontsize=8, color=INK_SECONDARY, va="top")
    left = 0.27 if subset else 0.36  # room for the category names
    figure.subplots_adjust(left=left, right=0.98, top=0.83, bottom=0.15, wspace=0.18)
    return save(figure, "errors_by_category.png", tight=False)


def ablation(metrics: dict, run_id: str) -> Path:
    """Stage 1 alone vs the full pipeline on precision, recall, F1 (same posts, same run)."""
    names = ["precision", "recall", "f1"]
    stage1 = [metrics["ablation_stage1_only"]["overall"][n] for n in names]
    full = [metrics["overall"][n] for n in names]
    width = 0.36
    figure, axis = plt.subplots(figsize=(6, 3.8))
    axis.grid(axis="x", visible=False)
    groups = [(stage1, "Stage 1 only", SERIES[1], -width / 2), (full, "full pipeline", SERIES[0], width / 2)]
    for values, label, color, offset in groups:
        bars = axis.bar([i + offset for i in range(len(names))], [v or 0 for v in values], width,
                        color=color, edgecolor=SURFACE, linewidth=BAR_GAP, label=label)
        for bar, value in zip(bars, values):
            text = "n/a" if value is None else f"{value:.2f}"
            axis.annotate(text, (bar.get_x() + bar.get_width() / 2, bar.get_height()), xytext=(0, 3),
                          textcoords="offset points", ha="center", fontsize=8, color=INK_SECONDARY)
    axis.set_xticks(range(len(names)), ["precision", "recall", "F1"])
    axis.set_ylim(0, 1.12)
    axis.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    axis.set_title("What the LLM adds (ablation)", pad=30)
    reached = metrics["funnel"]["pct_reaching_stage2"]
    subtitle(axis, f"run {run_id} · {reached:.1f}% of posts reached Stage 2\nStage 1 only = every Stage 1 flag labeled")
    return save(figure, "ablation_stage1_vs_full.png")


STAGE_NAMES = {"load": "load post", "stage1": "Stage 1", "stage2": "Stage 2 (this run)",
               "llm_call": "LLM call (API time)"}


def latency_by_stage(metrics: dict, run_id: str) -> Path:
    """p50 / p95 per stage on a log axis (Stage 1 is ~10^5x faster than the LLM)."""
    stages = [s for s in STAGE_NAMES if s in metrics["latency_s"]]
    p50 = [metrics["latency_s"][s]["p50"] for s in stages]
    p95 = [metrics["latency_s"][s]["p95"] for s in stages]
    height = 0.38
    figure, axis = plt.subplots(figsize=(7, 0.7 * len(stages) + 1.6))
    axis.grid(axis="y", visible=False)
    for values, label, color, offset in ((p50, "p50", SERIES[0], -height / 2), (p95, "p95", SERIES[1], height / 2)):
        bars = axis.barh([i + offset for i in range(len(stages))], values, height, color=color,
                         edgecolor=SURFACE, linewidth=BAR_GAP, label=label)
        for bar, value in zip(bars, values):
            axis.text(bar.get_width() * 1.15, bar.get_y() + bar.get_height() / 2, format_seconds(value),
                      va="center", fontsize=8, color=INK_SECONDARY)
    axis.set_xscale("log")
    axis.set_xlim(min(v for v in p50 + p95 if v) / 3, max(p95) * 20)
    axis.set_yticks(range(len(stages)), [STAGE_NAMES[s] for s in stages])
    axis.invert_yaxis()
    axis.set_xlabel("seconds per post (log scale)")
    axis.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=2)
    axis.set_title("Latency by stage", pad=42)
    subtitle(axis, f"run {run_id}\n{overhead_note(metrics)}")
    return save(figure, "latency_by_stage.png")


def overhead_note(metrics: dict) -> str:
    """Retry and pacing overhead, reported next to (not mixed into) pure call latency."""
    retry, pacing = metrics.get("llm_retry_overhead_s"), metrics.get("llm_pacing_wait_s")
    if retry is None:  # older run format: llm_call included retries
        return "LLM call = original latency incl. retries/backoff (older run format)"
    return (f"LLM call = pure API time of the original call\n"
            f"retry/backoff overhead {retry['total']} s over {retry['posts_affected']} post(s) · "
            f"RPM pacing {pacing['total']} s (reported separately)")


def format_seconds(value: float) -> str:
    """0.5 ms, 250 ms, 45.3 s."""
    if value < 0.01:
        return f"{value * 1000:.1f} ms"
    return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.1f} s"


def iteration_trend(runs: List[Path]) -> Path:
    """Precision and recall across full runs, oldest to newest (the iteration story)."""
    labels, precision, recall = [], [], []
    for run in runs:
        metrics = read_json(run / METRICS_FILE)
        labels.append(run.name.split("_", 1)[1] if "_" in run.name else run.name)
        precision.append(metrics["overall"]["precision"])
        recall.append(metrics["overall"]["recall"])
    figure, axis = plt.subplots(figsize=(max(5.5, 1.1 * len(runs) + 3), 3.8))
    axis.grid(axis="x", visible=False)
    positions = list(range(len(runs)))
    # Recall is dashed and drawn on top, so equal values still show both lines.
    series = ((precision, "precision", SERIES[0], 9, "-"), (recall, "recall", SERIES[1], -9, (0, (4, 3))))
    for values, label, color, label_offset, style in series:
        points = [(p, v) for p, v in zip(positions, values) if v is not None]
        if points:
            xs, ys = zip(*points)
            axis.plot(xs, ys, color=color, linewidth=2, linestyle=style, marker="o", markersize=8,
                      markeredgecolor=SURFACE, markeredgewidth=2, label=label)
            axis.annotate(f"{label} {ys[-1]:.2f}", (xs[-1], ys[-1]), xytext=(10, label_offset),
                          textcoords="offset points",
                          va="center", fontsize=8, color=INK_SECONDARY)
    axis.set_xticks(positions, labels, rotation=20 if len(runs) > 4 else 0, ha="right" if len(runs) > 4 else "center")
    axis.set_xlim(-0.5, len(runs) - 0.5 + 0.8)
    axis.set_ylim(0, 1.08)
    axis.axhline(0.9, color=GRID, linewidth=1, linestyle="--")
    axis.text(-0.45, 0.91, "A2 precision target 0.90", fontsize=7, color=INK_SECONDARY)
    axis.axhline(0.75, color=GRID, linewidth=1, linestyle=":")
    axis.text(-0.45, 0.76, "A2 recall target 0.75", fontsize=7, color=INK_SECONDARY)
    axis.legend(loc="lower left")
    axis.set_title("Precision and recall across iterations", pad=18)
    subtitle(axis, f"{len(runs)} full run(s), see results/ITERATION_LOG.md")
    return save(figure, "iteration_precision_recall.png")


# ---------------------------------------------------------------------------


ARCHITECTURE_FILE = FIGURES_ROOT / "architecture.png"


def draw_box(axis, xy, size, title, body, face, edge=SURFACE, title_color=INK):
    """A rounded box with a bold title and a smaller body."""
    from matplotlib.patches import FancyBboxPatch

    x, y = xy
    width, height = size
    axis.add_patch(FancyBboxPatch((x, y), width, height, boxstyle="round,pad=0.02,rounding_size=0.08",
                                  facecolor=face, edgecolor=edge, linewidth=1.5))
    axis.text(x + width / 2, y + height - 0.17, title, ha="center", va="top", fontsize=11, fontweight="bold",
              color=title_color)
    axis.text(x + width / 2, y + height - 0.5, body, ha="center", va="top", fontsize=8.2, color=INK_SECONDARY,
              linespacing=1.35)


def arrow(axis, start, end, label="", color=INK_SECONDARY, label_offset=(0, 0.12)):
    axis.annotate("", xy=end, xytext=start, arrowprops={"arrowstyle": "-|>", "color": color, "lw": 1.6})
    if label:
        axis.text((start[0] + end[0]) / 2 + label_offset[0], (start[1] + end[1]) / 2 + label_offset[1], label,
                  ha="center", fontsize=8, color=color)


def architecture_diagram() -> Path:
    """The pipeline (plan §3): loader, scope rules, Stage 1, Stage 2, decision, with exits and side stores."""
    pale_blue, pale_grey, pale_orange = "#e6f0fb", "#f1f0ec", "#fde8de"
    figure, axis = plt.subplots(figsize=(13, 5.0))
    axis.set_xlim(0, 13)
    axis.set_ylim(0, 5.0)
    axis.axis("off")
    row = 2.35
    draw_box(axis, (0.2, row), (2.2, 1.5), "Loader", "Bluesky URL or data.csv row\n→ text, images, alt text,\nlink cards, quoted post", pale_blue)
    draw_box(axis, (2.9, row), (2.2, 1.5), "Scope rules", "no image → out of scope\nvideo only → out of scope\n(A2: images + text only)", pale_blue)
    draw_box(axis, (5.6, row), (2.4, 1.5), "Stage 1 signals", "~1 ms, deterministic\npolitician names / cashtags\nlure terms, wallets (5 chains)\ncalls to action, links", pale_blue)
    draw_box(axis, (8.5, row), (2.4, 1.5), "Stage 2 LLM judge", "Gemini 3.5 Flash-Lite (vision)\n4 yes/no questions + rationale\nstrict JSON; error → no label\n~4 s per call", pale_blue)
    draw_box(axis, (11.35, row + 0.15), (1.5, 1.2), "Label", "potential-political-\ninvestment-scam", pale_orange,
             title_color=SERIES[1])
    mid = row + 0.75
    for start, end in (((2.4, mid), (2.9, mid)), ((5.1, mid), (5.6, mid)), ((8.0, mid), (8.5, mid))):
        arrow(axis, start, end)
    arrow(axis, (10.9, mid), (11.35, mid), color=SERIES[1])
    axis.text(12.1, row + 1.5, "all 3 criteria hold", ha="center", fontsize=8, color=SERIES[1])
    draw_box(axis, (2.9, 0.85), (8.0, 0.55), "No label  [ ]", "", pale_grey)
    arrow(axis, (4.0, row), (4.0, 1.4), "out of scope", label_offset=(0.62, 0))
    arrow(axis, (6.8, row), (6.8, 1.4), "not flagged", label_offset=(0.55, 0))
    arrow(axis, (9.7, row), (9.7, 1.4), "a criterion fails", label_offset=(0.75, 0))
    stores = ("cache/posts/  snapshots of real posts (survive deletion)     ·     "
              "cache/llm/  verdicts per (model, prompt, content)     ·     "
              "results/runs/<id>/  manifest, per-post decisions, metrics, errors")
    axis.text(6.5, 0.3, stores, ha="center", fontsize=8.2, color=INK_SECONDARY)
    axis.text(0.2, 4.7, "Architecture", fontsize=13, fontweight="bold", color=INK)
    axis.text(0.2, 4.38, "Only posts that pass the scope rules and Stage 1 reach the (paid at scale) LLM; "
              "61% did on the test split.", fontsize=9, color=INK_SECONDARY)
    ARCHITECTURE_FILE.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(ARCHITECTURE_FILE, dpi=DPI, bbox_inches="tight", pad_inches=0.15)
    plt.close(figure)
    return ARCHITECTURE_FILE


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build report figures from saved runs.")
    parser.add_argument("--run", help="full run to plot (default: latest full run)")
    parser.add_argument("--architecture", action="store_true", help="draw results/figures/architecture.png and exit")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.architecture:
        apply_style()
        print(architecture_diagram())
        return
    run_dir = RUNS_DIR / args.run if args.run else latest_run(mode=MODE_FULL)
    if run_dir is None or not (run_dir / MANIFEST_FILE).is_file():
        sys.exit("No full run found. Run `python evaluate.py --label <label>` first.")
    if read_json(run_dir / MANIFEST_FILE)["mode"] != MODE_FULL:
        sys.exit(f"{run_dir.name} is not a full-pipeline run.")
    global FIGURES_DIR
    FIGURES_DIR = FIGURES_ROOT / run_dir.name
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    apply_style()

    metrics, run_id = read_json(run_dir / METRICS_FILE), run_dir.name
    tuning_runs = [run for run in list_runs(mode=MODE_FULL)
                   if read_json(run / MANIFEST_FILE).get("split") == "dev" and run.name <= run_dir.name]
    outputs = {
        confusion_matrix(metrics, run_id).name: [run_id],
        errors_by_category(metrics, run_id).name: [run_id],
        ablation(metrics, run_id).name: [run_id],
        latency_by_stage(metrics, run_id).name: [run_id],
        iteration_trend(tuning_runs).name: [run.name for run in tuning_runs],
    }
    (FIGURES_DIR / "SOURCES.json").write_text(json.dumps(outputs, indent=2) + "\n")
    for name, runs in outputs.items():
        print(f"{FIGURES_DIR / name}  <- {', '.join(runs)}")


if __name__ == "__main__":
    main()
