"""Merge two annotators' sheets: agreement report, disagreements, and expected_labels (plan §5).

    python -m scripts.merge_annotations annotations/robbie.csv annotations/yilin.csv
    python -m scripts.merge_annotations A.csv B.csv --adjudication annotations/disagreements.csv --write

1. Validates both sheets (yes/no answers; label must equal "all three questions yes").
2. Reports Cohen's kappa and percent agreement per criterion (Q1-Q3) and for the label,
   computed BEFORE adjudication, and saves it to results/annotation_agreement.json.
3. Writes annotations/disagreements.csv: every post where any answer differs, with blank
   adjudicated_* columns. Fill those in after discussion and pass the file back via
   --adjudication.
4. With --write, sets expected_labels in data.csv for posts whose labels agree or were
   adjudicated, and records the outcome in notes. Unresolved posts are left as they are.
Without --write it's a dry run: report and disagreements file only.
"""

import argparse
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from labeler import LABEL
from labeler.agreement import NO, YES, cohen_kappa, normalize_answer, percent_agreement
from labeler.dataset import DATA_FILE, read_rows, write_rows
from labeler.run_artifacts import file_sha256
from scripts.export_annotation_sheet import KEY_FILE_NAME, LABEL_COLUMN, NOTES_COLUMN, QUESTION_KEYS, read_key

CRITERIA = (*QUESTION_KEYS, "label")
DISAGREEMENTS_FILE = Path("annotations/disagreements.csv")
REPORT_FILE = Path("results/annotation_agreement.json")
PENDING_NOTE = "Designed label; pending two-annotator review."
ANNOTATION_NOTE = re.compile(r"\s*Annotation: [^|]*\|")


def column_for(fieldnames: List[str], key: str) -> str:
    """The sheet column for q1/q2/q3/label (headers carry the full question text)."""
    if key == "label":
        return LABEL_COLUMN
    prefix = f"Q{key[1]} "
    match = [name for name in fieldnames if name.startswith(prefix)]
    if len(match) != 1:
        raise ValueError(f"Expected one column starting with {prefix!r}, found {match}")
    return match[0]


def read_sheet(path: Path, key: Optional[Dict[str, str]] = None) -> Tuple[Dict[str, dict], List[str]]:
    """{data.csv id: {"q1": "yes", ..., "label": "yes", "notes": ...}} plus a list of problems.

    Sheets use opaque post ids; `key` (annotations/blind_key.csv next to the sheet by
    default) maps them back to data.csv ids.
    """
    key = key if key is not None else read_key(path.parent / KEY_FILE_NAME)
    with open(path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        columns = {key: column_for(reader.fieldnames, key) for key in CRITERIA}
        rows = list(reader)
    answers, problems = {}, []
    for row in rows:
        post = row["post"]
        if post not in key:
            problems.append(f"{path.name} {post}: not in {KEY_FILE_NAME}")
            continue
        parsed = {name: normalize_answer(row.get(columns[name], "")) for name in CRITERIA}
        missing = [name for name, value in parsed.items() if value is None]
        if missing:
            problems.append(f"{path.name} {post}: missing/invalid {missing}")
            continue
        all_yes = all(parsed[name] == YES for name in QUESTION_KEYS)
        if (parsed["label"] == YES) != all_yes:
            problems.append(f"{path.name} {post}: label {parsed['label']} contradicts Q1-Q3")
            continue
        answers[key[post]] = {**parsed, "notes": row.get(NOTES_COLUMN, "")}
    return answers, problems


def agreement_report(first: Dict[str, dict], second: Dict[str, dict]) -> dict:
    """Kappa and percent agreement per criterion over posts both annotators answered."""
    shared = sorted(set(first) & set(second))
    report = {"n": len(shared), "criteria": {}}
    for key in CRITERIA:
        a, b = [first[i][key] for i in shared], [second[i][key] for i in shared]
        report["criteria"][key] = {
            "kappa": cohen_kappa(a, b),
            "percent_agreement": percent_agreement(a, b),
            "yes_rate": [round(a.count(YES) / len(a), 4) if a else None, round(b.count(YES) / len(b), 4) if b else None],
        }
    return report


def disagreement_rows(first: Dict[str, dict], second: Dict[str, dict], data: Dict[str, dict],
                      names: Tuple[str, str]) -> List[dict]:
    """One row per post where any answer differs; blank adjudicated_* columns to fill in."""
    rows = []
    for row_id in sorted(set(first) & set(second)):
        a, b = first[row_id], second[row_id]
        differing = [key for key in CRITERIA if a[key] != b[key]]
        if not differing:
            continue
        row = {"id": row_id, "text": data.get(row_id, {}).get("text", ""), "differs_on": ";".join(differing),
               "needs_adjudication": YES if a["label"] != b["label"] else NO}
        for key in CRITERIA:
            row[f"{key}_{names[0]}"], row[f"{key}_{names[1]}"] = a[key], b[key]
        row[f"notes_{names[0]}"], row[f"notes_{names[1]}"] = a["notes"], b["notes"]
        row.update({f"adjudicated_{key}": "" for key in CRITERIA})
        row["adjudication_notes"] = ""
        rows.append(row)
    return rows


def read_adjudication(path: Optional[Path]) -> Dict[str, dict]:
    """{id: {"label": "yes"/"no", "notes": ...}} for rows whose adjudicated label is filled in."""
    if not path:
        return {}
    with open(path, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    decided = {}
    for row in rows:
        questions = [normalize_answer(row.get(f"adjudicated_{key}", "")) for key in QUESTION_KEYS]
        label = normalize_answer(row.get("adjudicated_label", ""))
        if label is None and None not in questions:
            label = YES if all(answer == YES for answer in questions) else NO
        if label is not None:
            decided[row["id"]] = {"label": label, "notes": row.get("adjudication_notes", "").strip()}
    return decided


def final_labels(first, second, adjudicated) -> Tuple[Dict[str, Tuple[str, str]], List[str]]:
    """{id: (label, how)} for agreed or adjudicated posts, plus ids still unresolved."""
    decided, unresolved = {}, []
    for row_id in sorted(set(first) & set(second)):
        if first[row_id]["label"] == second[row_id]["label"]:
            decided[row_id] = (first[row_id]["label"], "agreed")
        elif row_id in adjudicated:
            decided[row_id] = (adjudicated[row_id]["label"], f"adjudicated: {adjudicated[row_id]['notes'] or 'no notes'}")
        else:
            unresolved.append(row_id)
    return decided, unresolved


def apply_labels(rows: List[dict], decided: Dict[str, Tuple[str, str]], names: Tuple[str, str]) -> List[str]:
    """Write expected_labels + an annotation note; returns ids whose label differs from the designed one."""
    changed = []
    for row in rows:
        if row["id"] not in decided:
            continue
        label, how = decided[row["id"]]
        new_labels = json.dumps([LABEL] if label == YES else [])
        if new_labels != row["expected_labels"]:
            changed.append(row["id"])
        row["expected_labels"] = new_labels
        notes = ANNOTATION_NOTE.sub("", row["notes"].replace(PENDING_NOTE, "")).strip()
        row["notes"] = f"{notes} Annotation: {how} ({names[0]}, {names[1]}) |".strip()
    return changed


def write_csv(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as file:
        if rows:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Merge two annotation sheets.")
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--adjudication", type=Path, help="filled-in disagreements file")
    parser.add_argument("--write", action="store_true", help="update data.csv (default: dry run)")
    return parser.parse_args()


def print_report(report: dict, problems: List[str]) -> None:
    print(f"Posts answered by both annotators: {report['n']}")
    print(f"{'criterion':<8}{'kappa':>8}{'agree':>8}")
    for key, values in report["criteria"].items():
        print(f"{key:<8}{str(values['kappa']):>8}{str(values['percent_agreement']):>8}")
    for problem in problems:
        print(f"  ! {problem}")


def main() -> None:
    args = parse_args()
    names = (args.first.stem, args.second.stem)
    (first, problems_a), (second, problems_b) = read_sheet(args.first), read_sheet(args.second)
    report = agreement_report(first, second)
    print_report(report, problems_a + problems_b)

    rows = read_rows(DATA_FILE)
    disagreements = disagreement_rows(first, second, {row["id"]: row for row in rows}, names)
    if not args.adjudication:
        write_csv(DISAGREEMENTS_FILE, disagreements)
        print(f"{len(disagreements)} disagreement(s) -> {DISAGREEMENTS_FILE} "
              f"({sum(r['needs_adjudication'] == YES for r in disagreements)} need adjudication)")

    decided, unresolved = final_labels(first, second, read_adjudication(args.adjudication))
    report.update({"annotators": list(names), "pre_adjudication": True, "decided": len(decided),
                   "unresolved": unresolved, "problems": problems_a + problems_b,
                   "data_sha256_before": file_sha256(DATA_FILE),
                   "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    if not args.write:
        print(f"Dry run: {len(decided)} label(s) ready, {len(unresolved)} unresolved. Pass --write to update data.csv.")
        return
    changed = apply_labels(rows, decided, names)
    write_rows(rows, DATA_FILE)
    report["labels_differing_from_design"] = changed
    REPORT_FILE.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Wrote {len(decided)} expected_labels to {DATA_FILE} ({len(changed)} differ from the designed label); "
          f"{len(unresolved)} unresolved. Report: {REPORT_FILE}")


if __name__ == "__main__":
    main()
