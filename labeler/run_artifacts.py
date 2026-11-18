"""Write and read eval run folders: results/runs/<YYYYMMDD-HHMM>_<label>/ (plan §6.1).

Each folder holds manifest.json, decisions.jsonl, metrics.json and errors.csv.
Folders are committed and never edited, so the report and figures can be
built from them without rerunning anything.
"""

import csv
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import List, Optional

RUNS_DIR = Path("results/runs")
MANIFEST_FILE = "manifest.json"
DECISIONS_FILE = "decisions.jsonl"
METRICS_FILE = "metrics.json"
ERRORS_FILE = "errors.csv"

MODE_FULL = "full"
MODE_STAGE1_ONLY = "stage1_only"

# Paths whose changes don't affect what code ran (run outputs), ignored by the dirty check.
OUTPUT_PATHS = ("cache", "results")

ERROR_COLUMNS = [
    "id", "outcome", "category", "source", "expected", "predicted", "skip_reason", "flag_reasons",
    "political_figures", "financial_terms", "wallets", "calls_to_action", "n_links", "n_images",
    "reached_stage2", "model_used", "cache_hit", "depicts_political_figure", "figure_name",
    "likely_manipulated_or_fabricated", "financial_ask", "claims_endorsement", "confidence",
    "rationale", "error", "url",
]


# ---------------------------------------------------------------------------
# Identity and provenance
# ---------------------------------------------------------------------------


def slugify(label: str) -> str:
    """Make a run label safe for a folder name."""
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "run"


def new_run_dir(label: str, now: datetime, runs_dir: Path = RUNS_DIR) -> Path:
    """Create results/runs/<YYYYMMDD-HHMM>_<label>/, adding -2, -3... if that minute is taken."""
    base = f"{now:%Y%m%d-%H%M}_{slugify(label)}"
    candidate, suffix = runs_dir / base, 2
    while candidate.exists():
        candidate, suffix = runs_dir / f"{base}-{suffix}", suffix + 1
    candidate.mkdir(parents=True)
    return candidate


def file_sha256(path: Path) -> str:
    """SHA-256 of one file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def directory_sha256(directory: Path) -> str:
    """SHA-256 over every file's relative path and contents (sorted), e.g. labeler-inputs/."""
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(directory).rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(directory)).encode("utf-8") + b"\x00")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def git_output(*args: str) -> Optional[str]:
    """Run a git command and return stdout, or None outside a repo."""
    try:
        result = subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def git_state() -> dict:
    """Current commit and whether code (not run outputs) has uncommitted changes."""
    excludes = [f":(exclude){path}" for path in OUTPUT_PATHS]
    status = git_output("status", "--porcelain", "--", ".", *excludes)
    return {
        "git_sha": git_output("rev-parse", "HEAD"),
        "git_branch": git_output("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(status) if status is not None else None,
        "git_dirty_files": status.splitlines() if status else [],
    }


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def write_json(path: Path, data: dict) -> None:
    """Pretty JSON with a trailing newline."""
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_decisions(path: Path, records: List[dict]) -> None:
    """One JSON object per line, in data.csv order."""
    with open(path, "w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def error_row(record: dict) -> dict:
    """Flatten one FP / FN / load-error record for errors.csv."""
    stage1, stage2 = record["stage1"] or {}, record["stage2"] or {}
    judgment = stage2.get("judgment") or {}
    return {
        "id": record["id"],
        "outcome": record["outcome"],
        "category": record["category"],
        "source": record["source"],
        "expected": json.dumps(record["expected"]),
        "predicted": json.dumps(record["predicted"]),
        "skip_reason": stage1.get("skip_reason") or "",
        "flag_reasons": ";".join(stage1.get("flag_reasons", [])),
        "political_figures": ";".join(stage1.get("political_figures", [])),
        "financial_terms": ";".join(stage1.get("financial_terms", [])),
        "wallets": ";".join(f"{w['chain']}:{w['address']}" for w in stage1.get("wallets", [])),
        "calls_to_action": ";".join(stage1.get("calls_to_action", [])),
        "n_links": len(stage1.get("links", [])),
        "n_images": record.get("n_images", ""),
        "reached_stage2": record["reached_stage2"],
        "model_used": stage2.get("model_used") or "",
        "cache_hit": stage2.get("cache_hit", ""),
        **{key: judgment.get(key, "") for key in (
            "depicts_political_figure", "figure_name", "likely_manipulated_or_fabricated",
            "financial_ask", "claims_endorsement", "confidence", "rationale",
        )},
        "error": record.get("load_error") or stage2.get("error") or "",
        "url": record.get("url") or "",
    }


def write_errors(path: Path, records: List[dict]) -> None:
    """Every FP, FN and load error, with signals and Stage 2 reasoning."""
    rows = [error_row(r) for r in records if r["outcome"] in ("FP", "FN", "ERROR")]
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=ERROR_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def write_run(run_dir: Path, manifest: dict, records: List[dict], metrics: dict) -> None:
    """Write all four artifacts into an (already created) run folder."""
    write_json(run_dir / MANIFEST_FILE, manifest)
    write_decisions(run_dir / DECISIONS_FILE, records)
    write_json(run_dir / METRICS_FILE, metrics)
    write_errors(run_dir / ERRORS_FILE, records)


# ---------------------------------------------------------------------------
# Reading (for figures, explain, compare)
# ---------------------------------------------------------------------------


def list_runs(runs_dir: Path = RUNS_DIR, mode: Optional[str] = None) -> List[Path]:
    """Run folders with a manifest, oldest first (names start with a timestamp)."""
    runs = sorted(path for path in Path(runs_dir).glob("*") if (path / MANIFEST_FILE).is_file())
    if mode:
        runs = [run for run in runs if read_json(run / MANIFEST_FILE).get("mode") == mode]
    return runs


def latest_run(runs_dir: Path = RUNS_DIR, mode: Optional[str] = MODE_FULL) -> Optional[Path]:
    """Most recent run folder (of `mode`, if given)."""
    runs = list_runs(runs_dir, mode)
    return runs[-1] if runs else None


def read_json(path: Path) -> dict:
    """Load a JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_decisions(run_dir: Path) -> List[dict]:
    """Load decisions.jsonl."""
    with open(Path(run_dir) / DECISIONS_FILE, encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]
