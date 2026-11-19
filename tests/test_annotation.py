"""Tests for agreement statistics, the blind annotation export, and the merge."""

import csv
import json
from pathlib import Path

import pytest

from labeler import LABEL
from labeler.agreement import cohen_kappa, normalize_answer, percent_agreement
from scripts import merge_annotations as merge
from scripts.export_annotation_sheet import (
    KEY_FILE_NAME,
    build_packet,
    LABEL_COLUMN,
    export,
    opaque_id,
    read_key,
    rubric_questions,
    sheet_columns,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- agreement --------------------------------------------------------------


def test_kappa_known_value():
    # po = 0.75, pe = (2*1 + 2*3) / 16 = 0.5  ->  kappa = 0.5
    assert cohen_kappa(["yes", "yes", "no", "no"], ["yes", "no", "no", "no"]) == 0.5


def test_kappa_perfect_and_undefined():
    assert cohen_kappa(["yes", "no"], ["yes", "no"]) == 1.0
    assert cohen_kappa(["no", "no"], ["no", "no"]) is None  # chance agreement is 1
    assert cohen_kappa([], []) is None
    with pytest.raises(ValueError):
        cohen_kappa(["yes"], [])


def test_percent_agreement_and_normalize():
    assert percent_agreement(["yes", "no"], ["yes", "yes"]) == 0.5
    assert [normalize_answer(v) for v in ("Y", " yes ", "TRUE", "1", "n", "No", "maybe", "")] == \
        ["yes", "yes", "yes", "yes", "no", "no", None, None]


# --- export -----------------------------------------------------------------


def test_rubric_questions_come_from_the_rubric():
    questions = rubric_questions(REPO_ROOT / "docs" / "ANNOTATION_RUBRIC.md")
    assert list(questions) == ["q1", "q2", "q3"]
    assert questions["q1"].startswith("Q1 Synthetic political likeness: Does an image")
    assert "**" not in questions["q2"] and questions["q3"].endswith("(yes/no)")


def write_data(path: Path) -> Path:
    rows = [
        {"id": "p1", "source": "synthetic", "split": "dev", "url": "", "text": "post one", "image_path": "data/images/p1.png",
         "expected_labels": json.dumps([LABEL]), "category": "positive", "notes": "Synthetic (x). Designed label; pending two-annotator review."},
        {"id": "n1", "source": "synthetic", "split": "test", "url": "", "text": "post two", "image_path": "data/images/n1.png",
         "expected_labels": "[]", "category": "hn-parody", "notes": "Synthetic (y). Designed label; pending two-annotator review."},
        {"id": "n2", "source": "synthetic", "split": "test", "url": "", "text": "post three", "image_path": "data/images/n2.png",
         "expected_labels": "[]", "category": "hn-real-photo-fake-quote", "notes": "Synthetic (z)."},
    ]
    with open(path, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_export_is_blind_and_refuses_overwrite(tmp_path, monkeypatch):
    monkeypatch.chdir(REPO_ROOT)  # rubric path is relative
    data = write_data(tmp_path / "data.csv")
    for name in ("p1", "n1", "n2"):
        (tmp_path / f"{name}.png").write_bytes(b"\x89PNG fake")
    rows = list(csv.DictReader(open(data)))
    for row in rows:
        row["image_path"] = str(tmp_path / f"{row['id']}.png")
    with open(data, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    [sheet] = export(["alice"], None, "all", False, tmp_path / "ann", data)
    content = sheet.read_text()
    for leak in ("category", "expected", "positive", "parody", "synthetic", "p1", "n1"):
        assert leak not in content, leak  # no category, source, real ids or file names
    key = read_key(tmp_path / "ann" / KEY_FILE_NAME)
    assert sorted(key.values()) == ["n1", "n2", "p1"]
    copied = sorted(path.name for path in (tmp_path / "ann" / "blind").iterdir())
    assert copied == sorted(f"{opaque_id(i)}_1.png" for i in ("p1", "n1", "n2"))
    with pytest.raises(SystemExit):
        export(["alice"], None, "all", False, tmp_path / "ann", data)


def test_packet_has_sheet_images_and_instructions_but_not_the_key(tmp_path, monkeypatch):
    import zipfile

    monkeypatch.chdir(REPO_ROOT)  # rubric and instructions paths are relative
    data = write_data(tmp_path / "data.csv")
    rows = list(csv.DictReader(open(data)))
    for row in rows:
        (tmp_path / f"{row['id']}.png").write_bytes(b"\x89PNG fake")
        row["image_path"] = str(tmp_path / f"{row['id']}.png")
    with open(data, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    [sheet] = export(["alice"], None, "all", False, tmp_path / "ann", data)
    with open(sheet, newline="") as file:
        paths = [row["images"] for row in csv.DictReader(file)]
    assert all(path.startswith("blind/post-") for path in paths)  # relative to the sheet

    names = zipfile.ZipFile(build_packet(sheet, tmp_path / "ann")).namelist()
    assert "alice.csv" in names and "ANNOTATOR_INSTRUCTIONS.md" in names
    assert set(paths) <= set(names)  # every referenced image resolves inside the zip
    assert not any("key" in name for name in names)


def test_opaque_ids_are_stable_and_different_per_row():
    assert opaque_id("syn-pos-001") == opaque_id("syn-pos-001")
    assert opaque_id("syn-pos-001") != opaque_id("syn-pos-002")
    assert "pos" not in opaque_id("syn-pos-001").removeprefix("post-")


# --- merge ------------------------------------------------------------------


def write_sheet(path: Path, answers: dict) -> Path:
    """answers: {data.csv id: (q1, q2, q3, label)}; writes opaque ids plus the key file."""
    columns = sheet_columns(rubric_questions(REPO_ROOT / "docs" / "ANNOTATION_RUBRIC.md"))
    with open(path, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for row_id, (q1, q2, q3, label) in answers.items():
            writer.writerow({"post": opaque_id(row_id), columns[4]: q1, columns[5]: q2, columns[6]: q3,
                             LABEL_COLUMN: label})
    with open(path.parent / KEY_FILE_NAME, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["post", "id"])
        writer.writerows((opaque_id(row_id), row_id) for row_id in answers)
    return path


def test_read_sheet_flags_invalid_and_contradictory_rows(tmp_path):
    sheet = write_sheet(tmp_path / "a.csv", {"p1": ("yes", "yes", "yes", "yes"), "n1": ("yes", "maybe", "no", "no"),
                                             "n2": ("yes", "yes", "no", "yes")})
    answers, problems = merge.read_sheet(sheet)
    assert list(answers) == ["p1"]
    assert len(problems) == 2 and "contradicts" in problems[1]


def test_merge_flow_agree_disagree_adjudicate(tmp_path):
    a = merge.read_sheet(write_sheet(tmp_path / "alice.csv", {
        "p1": ("yes", "yes", "yes", "yes"), "n1": ("yes", "no", "no", "no"), "n2": ("yes", "yes", "yes", "yes")}))[0]
    b = merge.read_sheet(write_sheet(tmp_path / "bob.csv", {
        "p1": ("yes", "yes", "yes", "yes"), "n1": ("yes", "no", "yes", "no"), "n2": ("no", "yes", "yes", "no")}))[0]

    report = merge.agreement_report(a, b)
    assert report["n"] == 3 and report["criteria"]["q2"]["kappa"] == 1.0
    assert report["criteria"]["label"]["percent_agreement"] == pytest.approx(0.6667)

    disagreements = merge.disagreement_rows(a, b, {}, ("alice", "bob"))
    assert [(r["id"], r["needs_adjudication"]) for r in disagreements] == [("n1", "no"), ("n2", "yes")]

    decided, unresolved = merge.final_labels(a, b, {})
    assert decided["p1"] == ("yes", "agreed") and decided["n1"] == ("no", "agreed") and unresolved == ["n2"]

    adjudication = tmp_path / "adj.csv"
    merge.write_csv(adjudication, [{**disagreements[1], "adjudicated_q1": "no", "adjudicated_q2": "yes",
                                    "adjudicated_q3": "yes", "adjudication_notes": "plain quote card"}])
    decided, unresolved = merge.final_labels(a, b, merge.read_adjudication(adjudication))
    assert decided["n2"] == ("no", "adjudicated: plain quote card") and unresolved == []


def test_apply_labels_updates_labels_and_notes(tmp_path):
    rows = list(csv.DictReader(open(write_data(tmp_path / "data.csv"))))
    changed = merge.apply_labels(rows, {"p1": ("no", "agreed"), "n1": ("no", "agreed")}, ("alice", "bob"))
    assert changed == ["p1"]  # p1 was designed positive; annotators said no
    assert rows[0]["expected_labels"] == "[]"
    assert rows[1]["notes"] == "Synthetic (y). Annotation: agreed (alice, bob) |"
    merge.apply_labels(rows, {"n1": ("no", "adjudicated: x")}, ("alice", "bob"))
    assert rows[1]["notes"] == "Synthetic (y). Annotation: adjudicated: x (alice, bob) |"  # replaced, not appended
