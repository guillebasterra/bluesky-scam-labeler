"""Tests for the handoff PDF exporter's HTML step and evaluate's --runs-dir option (no Chrome, no network)."""

import sys

import evaluate
from scripts.export_handoff_pdf import to_html


def test_to_html_renders_tables_images_and_base(tmp_path):
    source = tmp_path / "doc.md"
    source.write_text("# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n![fig](../results/x.png)\n", encoding="utf-8")
    html = to_html(source)
    assert "<table>" in html and "<td>1</td>" in html
    assert '<img alt="fig" src="../results/x.png"' in html
    assert f"<base href='{tmp_path.resolve().as_uri()}/'>" in html


def test_runs_dir_option(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--label", "x", "--runs-dir", str(tmp_path)])
    assert evaluate.parse_args().runs_dir == tmp_path
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--label", "x"])
    assert evaluate.parse_args().runs_dir == evaluate.RUNS_DIR
