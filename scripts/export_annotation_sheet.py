"""Write a blind annotation sheet per annotator (plan §5, docs/ANNOTATION_RUBRIC.md).

    python -m scripts.export_annotation_sheet --annotators robbie yilin
    python -m scripts.export_annotation_sheet --annotators mingyuan --ids syn-pos-001 real-002

Each sheet (annotations/<annotator>.csv) has one row per post: an opaque post id,
url (real posts), text, image path(s), the rubric's three questions as columns
(answer yes/no), the overall label (yes/no), and notes. The questions are read
from the rubric, so the sheet always matches it.

Sheets are blind: row ids like `syn-pos-024`, image file names, source, category,
expected label and design notes would all give the answer away, so posts get
opaque ids (`post-3fa9c1d2`) and their images are copied under opaque names to
annotations/blind/ (gitignored: regenerable copies). The id mapping is in
annotations/blind_key.csv: annotators must not open it; merge_annotations uses it.
Row order is shuffled per annotator (deterministically) to avoid order effects.
Existing sheets are never overwritten without --force.
"""

import argparse
import csv
import hashlib
import random
import re
import shutil
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from labeler.dataset import DATA_FILE, SPLIT_ALL, read_rows, select_split
from labeler.snapshots import POST_FILE, PostSnapshots

RUBRIC_FILE = Path("docs/ANNOTATION_RUBRIC.md")
OUTPUT_DIR = Path("annotations")
BLIND_DIR_NAME = "blind"
KEY_FILE_NAME = "blind_key.csv"
OPAQUE_SALT = "cs5342-a3-team4-annotation"
INSTRUCTIONS_FILE = Path("docs/ANNOTATOR_INSTRUCTIONS.md")
PACKET_DIR_NAME = "packets"
QUESTION_KEYS = ("q1", "q2", "q3")
LABEL_COLUMN = "label (yes = all three yes)"
NOTES_COLUMN = "notes"


def rubric_questions(rubric_path: Path = RUBRIC_FILE) -> Dict[str, str]:
    """{"q1": "Q1 Synthetic political likeness: Does an image ...?", ...} parsed from the rubric."""
    text = rubric_path.read_text(encoding="utf-8")
    questions = {}
    for number, title, body in re.findall(r"^## Q(\d)\. (.+?)\n\n((?:> .*\n?)+)", text, flags=re.M):
        question = " ".join(line[2:].strip() for line in body.strip().splitlines())
        questions[f"q{number}"] = f"Q{number} {title}: {question.replace('**', '')} (yes/no)"
    missing = [key for key in QUESTION_KEYS if key not in questions]
    if missing:
        raise ValueError(f"Could not find {missing} in {rubric_path}")
    return questions


def sheet_columns(questions: Dict[str, str]) -> List[str]:
    return ["post", "url", "text", "images", *[questions[key] for key in QUESTION_KEYS], LABEL_COLUMN, NOTES_COLUMN]


def opaque_id(row_id: str) -> str:
    """A stable id that reveals nothing about source or category."""
    return "post-" + hashlib.sha256(f"{OPAQUE_SALT}:{row_id}".encode()).hexdigest()[:8]


def source_images(row: dict, snapshots: PostSnapshots) -> List[Path]:
    """The post's image files: synthetic images, or a real post's snapshot images."""
    if row["source"] == "synthetic":
        return [Path(path) for path in row["image_path"].split(";") if path]
    folder = snapshots.folder(row["id"])
    return sorted(folder.glob("image_*")) if (folder / POST_FILE).is_file() else []


def blind_images(row: dict, snapshots: PostSnapshots, blind_dir: Path) -> str:
    """Copy the post's images under opaque names; returns the paths for the sheet."""
    sources = source_images(row, snapshots)
    if not sources:
        has_snapshot = row["source"] == "synthetic" or (snapshots.folder(row["id"]) / POST_FILE).is_file()
        return "(no image)" if has_snapshot else "(open the URL)"
    copies = []
    for index, source in enumerate(sources, start=1):
        target = blind_dir / f"{opaque_id(row['id'])}_{index}{source.suffix}"
        if source.is_file():
            shutil.copyfile(source, target)
        copies.append(target.relative_to(blind_dir.parent).as_posix())  # relative to the sheet: packets work anywhere
    return ";".join(copies)


def annotator_order(rows: List[dict], annotator: str) -> List[dict]:
    """Shuffle deterministically per annotator."""
    seed = int(hashlib.sha256(annotator.encode()).hexdigest(), 16) % 2**32
    shuffled = list(rows)
    random.Random(seed).shuffle(shuffled)
    return shuffled


def write_sheet(path: Path, rows: List[dict], questions: Dict[str, str], images: Dict[str, str]) -> None:
    columns = sheet_columns(questions)
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({"post": opaque_id(row["id"]), "url": row["url"], "text": row["text"],
                             "images": images[row["id"]]})


def write_key(path: Path, rows: List[dict]) -> None:
    """Opaque id -> data.csv id (for merge_annotations; annotators must not open it)."""
    existing = read_key(path)
    existing.update({opaque_id(row["id"]): row["id"] for row in rows})
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["post", "id"])
        writer.writerows(sorted(existing.items()))


def read_key(path: Path) -> Dict[str, str]:
    """{opaque post id: data.csv id}."""
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as file:
        return {row["post"]: row["id"] for row in csv.DictReader(file)}


def export(annotators: List[str], ids: Optional[List[str]], split: str, force: bool,
           output_dir: Path = OUTPUT_DIR, data_file: Path = DATA_FILE) -> List[Path]:
    """Write one sheet per annotator; returns the paths written."""
    rows = select_split(read_rows(data_file), split)
    if ids:
        rows = [row for row in rows if row["id"] in set(ids)]
    questions, snapshots = rubric_questions(), PostSnapshots()
    blind_dir = output_dir / BLIND_DIR_NAME
    blind_dir.mkdir(parents=True, exist_ok=True)
    targets = [output_dir / f"{annotator}.csv" for annotator in annotators]
    existing = [str(path) for path in targets if path.exists()]
    if existing and not force:
        raise SystemExit(f"{existing} exist (they may hold annotations). Use --force to overwrite.")
    images = {row["id"]: blind_images(row, snapshots, blind_dir) for row in rows}
    write_key(output_dir / KEY_FILE_NAME, rows)
    for annotator, path in zip(annotators, targets):
        write_sheet(path, annotator_order(rows, annotator), questions, images)
    return targets


def build_packet(sheet: Path, output_dir: Path = OUTPUT_DIR) -> Path:
    """Zip one annotator's sheet, the images it references, and the instructions (never the key).

    Packets go to annotations/packets/ (gitignored: regenerable; they contain synthetic images) and are sent
    to annotators privately. Image paths in the sheet are relative, so the zip works anywhere.
    """
    packet_dir = output_dir / PACKET_DIR_NAME
    packet_dir.mkdir(parents=True, exist_ok=True)
    packet = packet_dir / f"{sheet.stem}_annotation_packet.zip"
    with open(sheet, newline="", encoding="utf-8") as file:
        images = sorted({path for row in csv.DictReader(file) for path in row["images"].split(";") if path.startswith("blind/")})
    with zipfile.ZipFile(packet, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(sheet, sheet.name)
        archive.write(INSTRUCTIONS_FILE, INSTRUCTIONS_FILE.name)
        for image in images:
            archive.write(output_dir / image, image)
    return packet


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Write blind annotation sheets.")
    parser.add_argument("--annotators", nargs="+", required=True, help="one sheet per name")
    parser.add_argument("--ids", nargs="*", help="only these row ids")
    parser.add_argument("--split", default=SPLIT_ALL, choices=["dev", "test", SPLIT_ALL],
                        help="labels are needed for every split (default: all)")
    parser.add_argument("--force", action="store_true", help="overwrite existing sheets")
    parser.add_argument("--packets", action="store_true", help="also zip sheet + images + instructions per annotator")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    for path in export(args.annotators, args.ids, args.split, args.force):
        print(f"Wrote {path}")
        if args.packets:
            print(f"Wrote {build_packet(path)}")
    print(f"Answer yes/no per question and for the label; see {RUBRIC_FILE}. Then run "
          "`python -m scripts.merge_annotations annotations/<a>.csv annotations/<b>.csv`.")


if __name__ == "__main__":
    main()
