"""Local demo dashboard for the video: one post through the pipeline, an upload, and a live test run.

    streamlit run scripts/dashboard.py

Runs only on your machine (synthetic scam images must never be published, so don't
host it). It calls the real labeler code: PolicyProposalLabeler.decide for single posts
and evaluate.evaluate_row for the test run. Nothing is posted or labeled on Bluesky,
the LLM cache is only read (never written), and no run folder is saved.
"""

import html
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # data.csv, cache/ and labeler-inputs/ are relative to the repo root

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

import evaluate  # noqa: E402
from labeler import LABEL  # noqa: E402
from labeler.dataset import SPLIT_DEV, SPLIT_TEST, read_rows, select_split  # noqa: E402
from labeler.llm_judge import Judge, QuotaExhausted  # noqa: E402
from labeler.metrics import compute_metrics  # noqa: E402
from labeler.run_artifacts import RUNS_DIR, read_json  # noqa: E402
from labeler.snapshots import PostSnapshots  # noqa: E402
from policy_proposal_labeler import Decision, PolicyProposalLabeler  # noqa: E402
from scripts.dashboard_helpers import (  # noqa: E402
    ReadOnlyCache,
    criteria_rows,
    demo_pick_note,
    label_sentence,
    load_row_offline,
    matches_expected,
    ordered_rows,
    percent,
    post_from_upload,
    row_menu_label,
    stage1_signal_rows,
    stage1_verdict,
    tally_outcomes,
    upload_key,
)

INPUTS_DIR = Path("labeler-inputs")
DATA_FILE = Path("data.csv")
SAVED_FINAL_RUN = "20261119-0101_final-test"
LABEL_COLOR = "#B5362B"  # the one accent: a label was applied
STATUS_MARK = {"pass": "→", "stop": "■", "skip": "■"}

CSS = """
<style>
  .block-container {max-width: 1250px; padding-top: 3.5rem;}
  .kicker {font-family: ui-monospace, Menlo, monospace; font-size: 0.8rem; letter-spacing: .02em;
           color: #6f6a62;}
  .step {border-top: 1px solid #312F28; padding-top: .55rem; margin-top: 1.1rem;}
  .step h4 {margin: 0 0 .35rem 0; font-weight: 600;}
  table.rows {border-collapse: collapse; width: 100%; font-size: .95rem; border: none;}
  table.rows tr, table.rows td {border: none; background: transparent;}
  table.rows td {border-bottom: 1px solid #D0CCC3 !important; padding: .32rem .4rem .32rem 0; vertical-align: top;}
  table.rows td.k {color: #6f6a62; width: 48%;}
  .yes {font-weight: 600;}
  .no {color: #6f6a62;}
  .verdict {font-family: ui-monospace, Menlo, monospace; font-size: 1.15rem; padding: .9rem 1rem;
            border: 1px solid #312F28; margin-top: .4rem;}
  .verdict.labeled {background: ACCENT; color: #F5F5EF; border-color: ACCENT;}
  .rationale {border-left: 2px solid #312F28; padding-left: .8rem; margin: .5rem 0; font-style: italic;}
  .small {font-size: .85rem; color: #6f6a62;}
</style>
""".replace("ACCENT", LABEL_COLOR)


# ---------------------------------------------------------------------------
# Cached resources (built once per Streamlit session)
# ---------------------------------------------------------------------------


@st.cache_resource
def cached_labeler() -> PolicyProposalLabeler:
    """Labeler whose judge reads the committed cache (instant, identical answers) but never writes it."""
    load_dotenv(Path(".env"), override=True)
    return PolicyProposalLabeler(None, INPUTS_DIR, judge=Judge.from_env(cache=ReadOnlyCache()))


@st.cache_resource
def live_labeler() -> PolicyProposalLabeler:
    """Labeler whose judge skips the cache entirely, so every Stage 2 call really goes to Gemini."""
    load_dotenv(Path(".env"), override=True)
    judge = Judge.from_env()
    judge.cache = None
    return PolicyProposalLabeler(None, INPUTS_DIR, judge=judge)


@st.cache_data
def dataset_rows() -> list:
    return read_rows(DATA_FILE)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def rows_table(rows) -> str:
    """Two-column HTML table with hairline rules."""
    cells = "".join(f"<tr><td class='k'>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in rows)
    return f"<table class='rows'>{cells}</table>"


def show_post(post) -> None:
    """The post as a reader sees it: images, text, and any alt / link-card text."""
    st.markdown("<div class='kicker'>The post</div>", unsafe_allow_html=True)
    for image in post.images:
        st.image(image, width="stretch")
    if post.has_video and not post.images:
        st.markdown("<div class='small'>(video only)</div>", unsafe_allow_html=True)
    st.markdown(post.text or "_(no text)_")
    extras = [alt for alt in post.alt_texts if alt] + post.embedded_texts
    if extras:
        st.markdown("<div class='small'>Alt text / link card / quoted post: "
                    + html.escape(" · ".join(extras)[:600]) + "</div>", unsafe_allow_html=True)


def show_stage1(decision: Decision) -> None:
    status, sentence = stage1_verdict(decision.stage1)
    milliseconds = decision.latency_s.get("stage1", 0) * 1000
    st.markdown("<div class='step'><h4>Step 1 · Keyword filter</h4></div>", unsafe_allow_html=True)
    signals = [(name, html.escape(value)) for name, value in stage1_signal_rows(decision.stage1)]
    st.markdown(rows_table(signals), unsafe_allow_html=True)
    st.markdown(f"**{STATUS_MARK[status]} {sentence}** <span class='small'>({milliseconds:.1f} ms)</span>",
                unsafe_allow_html=True)


def judge_source(stage2) -> str:
    """Where the verdict came from, with the time the model call took."""
    seconds = stage2.call_latency_s
    timing = f"model call {seconds:.1f} s" if seconds is not None else ""
    if stage2.cache_hit:
        return f"{stage2.model_used} · saved answer from our test runs ({timing} originally)"
    return f"{stage2.model_used} · live call just now, {stage2.attempts} attempt(s), {timing}"


def show_stage2(decision: Decision) -> None:
    st.markdown("<div class='step'><h4>Step 2 · AI judge (Gemini)</h4></div>", unsafe_allow_html=True)
    stage2 = decision.stage2
    if stage2 is None:
        st.markdown("<span class='no'>Not called: the keyword filter stopped this post.</span>",
                    unsafe_allow_html=True)
        return
    if stage2.error:
        st.markdown(f"**Model error, so no label (fail closed).** <span class='small'>"
                    f"{html.escape(stage2.error[:160])}</span>", unsafe_allow_html=True)
        return
    answers = [(question, "<span class='yes'>✓ yes</span>" if answer else "<span class='no'>✗ no</span>")
               for question, answer in criteria_rows(stage2.judgment)]
    st.markdown(rows_table(answers), unsafe_allow_html=True)
    st.markdown(f"<div class='rationale'>{html.escape(stage2.judgment['rationale'])}</div>",
                unsafe_allow_html=True)
    figure = stage2.judgment.get("figure_name") or "-"
    st.markdown(f"<div class='small'>Figure: {html.escape(figure)} · confidence {stage2.judgment['confidence']}"
                f" · {html.escape(judge_source(stage2))}</div>", unsafe_allow_html=True)


def show_output(decision: Decision, row: dict = None) -> None:
    labeled = bool(decision.labels)
    st.markdown("<div class='step'><h4>Step 3 · Output</h4></div>", unsafe_allow_html=True)
    st.markdown(f"<div class='verdict{' labeled' if labeled else ''}'>{label_sentence(decision.labels)}</div>",
                unsafe_allow_html=True)
    if row is not None:
        agrees = matches_expected(decision.labels, row)
        truth = "a scam" if LABEL in row["expected_labels"] else "not a scam"
        st.markdown(f"<div class='small'>Our ground truth: {truth} → "
                    f"{'✓ correct' if agrees else '✗ the labeler got this one wrong'}</div>",
                    unsafe_allow_html=True)


def show_decision(post, decision: Decision, row: dict = None) -> None:
    left, right = st.columns([5, 6], gap="large")
    with left:
        show_post(post)
    with right:
        show_stage1(decision)
        show_stage2(decision)
        show_output(decision, row)


# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------


def tab_check_post() -> None:
    rows = ordered_rows(dataset_rows())
    ids = [row["id"] for row in rows]
    linked = st.query_params.get("post")  # ?post=<id> opens that post already run (handy for recording)
    choice = st.selectbox("Pick a post from data.csv", rows, format_func=row_menu_label, key="pick",
                          index=ids.index(linked) if linked in ids else 0)
    row = choice
    note = demo_pick_note(row["id"])
    if note:
        st.caption(note)
    result_key = f"pick:{row['id']}"
    clicked = st.button("Run the labeler on this post", type="primary", key="run_pick")
    if clicked or (row["id"] == linked and result_key not in st.session_state):
        post = load_row_offline(row, PostSnapshots())
        st.session_state[result_key] = (post, cached_labeler().decide(post))
    result = st.session_state.get(result_key)
    if result:
        show_decision(*result, row=row)


def tab_try_your_own() -> None:
    st.markdown("Upload an image and type the post text. This makes **one live Gemini call** "
                "(usually 5–25 s) if the keyword filter flags the post.")
    upload = st.file_uploader("Image", type=["png", "jpg", "jpeg", "webp"], key="upload")
    text = st.text_area("Post text", height=110, key="upload_text",
                        placeholder="e.g. The President just backed this coin. Presale is live, claim at …")
    image = upload.getvalue() if upload else None
    key = f"upload:{upload_key(image, text)}"
    if st.button("Run the labeler", type="primary", disabled=image is None, key="run_upload"):
        post = post_from_upload(image, text)
        with st.spinner("Running… (Step 2 calls Gemini live)"):
            try:
                st.session_state[key] = (post, live_labeler().decide(post))
            except QuotaExhausted as quota:
                st.error(f"Gemini quota is used up for today: {quota}")
    if key in st.session_state:
        show_decision(*st.session_state[key])


def metric_row(overall: dict, keyword_only: dict) -> None:
    columns = st.columns(4)
    columns[0].metric("Precision", percent(overall["precision"]))
    columns[1].metric("Recall", percent(overall["recall"]))
    columns[2].metric("F1", percent(overall["f1"]))
    columns[3].metric("Accuracy", percent(overall["accuracy"]))
    st.caption(f"Keyword filter alone: {percent(keyword_only['precision'])} precision "
               f"({keyword_only['tp']} scams caught, {keyword_only['fp']} false alarms). "
               "The AI judge is what removes the false alarms.")


def confusion_table(overall: dict) -> None:
    rows = [("", "<b>Labeled</b>", "<b>Not labeled</b>"),
            ("<b>Scam</b>", f"{overall['tp']} correct", f"{overall['fn']} missed"),
            ("<b>Not a scam</b>", f"{overall['fp']} false alarm", f"{overall['tn']} correct")]
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    st.markdown(f"<table class='rows'>{body}</table>", unsafe_allow_html=True)


def show_metrics(metrics: dict) -> None:
    left, right = st.columns([2, 3], gap="large")
    with left:
        confusion_table(metrics["overall"])
    with right:
        metric_row(metrics["overall"], metrics["ablation_stage1_only"]["overall"])
    funnel, api = metrics["funnel"], metrics["api"]
    st.caption(f"{funnel['reached_stage2']} of {metrics['n_scored']} posts reached the AI judge "
               f"({funnel['pct_reaching_stage2']:.0f}%) · API calls: {api['api_calls_this_run']} · "
               f"saved answers reused: {api['cache_hits']}")


def run_split_live(split: str, live_bluesky: bool) -> list:
    """Evaluate one split with the real evaluate.py row function, updating a progress bar as it goes."""
    load_dotenv(Path(".env"), override=True)
    rows = select_split(dataset_rows(), split)
    client = evaluate.login_if_needed(rows) if live_bluesky else None
    labeler = cached_labeler()
    snapshots = PostSnapshots()
    progress, status = st.progress(0.0), st.empty()
    records, start = [], time.perf_counter()
    for index, row in enumerate(rows, start=1):
        records.append(evaluate.evaluate_row(labeler, client, row, Path("."), snapshots))
        counts = tally_outcomes(records)
        progress.progress(index / len(rows))
        status.markdown(f"<span class='small'>{index}/{len(rows)} · {row['id']} → {records[-1]['outcome']} · "
                        f"TP {counts['TP']} · FP {counts['FP']} · TN {counts['TN']} · FN {counts['FN']} · "
                        f"{time.perf_counter() - start:.0f} s</span>", unsafe_allow_html=True)
    return records


def tab_run_tests() -> None:
    saved = read_json(RUNS_DIR / SAVED_FINAL_RUN / "metrics.json")
    st.markdown(f"<div class='kicker'>The report's numbers · saved run {SAVED_FINAL_RUN} · 116 held-out posts"
                "</div>", unsafe_allow_html=True)
    show_metrics(saved)

    st.markdown("<div class='step'><h4>Run it now</h4></div>", unsafe_allow_html=True)
    split = st.radio("Posts", [SPLIT_TEST, SPLIT_DEV], horizontal=True, key="split",
                     format_func=lambda s: {"test": "Held-out test set (116)", "dev": "Dev set (56)"}[s])
    live_bluesky = st.toggle("Fetch the real posts live from Bluesky (slower; off = saved copies)", key="live_bsky")
    st.caption("Model answers come from our saved test runs, so this is fast and free. One test post "
               "(syn-pos-040) never got an answer (Gemini was overloaded), so it makes one live call; "
               "if Gemini answers this time, you'll see 31 of 31 scams caught instead of 30. "
               "Nothing is saved and nothing is posted.")
    if st.button("Run the labeler on every post", type="primary", key="run_split"):
        try:
            records = run_split_live(split, live_bluesky)
        except QuotaExhausted as quota:
            st.error(f"Gemini quota is used up for today: {quota}")
            return
        st.session_state["live_metrics"] = compute_metrics(records, read_json(evaluate.PAID_RATES_FILE), 0)
        st.session_state["live_errors"] = [(r["id"], r["outcome"]) for r in records if r["outcome"] in ("FP", "FN")]
    if "live_metrics" in st.session_state:
        show_metrics(st.session_state["live_metrics"])
        errors = st.session_state["live_errors"]
        st.caption("Mistakes: " + (", ".join(f"{row_id} ({kind})" for row_id, kind in errors) or "none"))


def main() -> None:
    st.set_page_config(page_title="Political investment scam labeler", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown("<div class='kicker'>CS 5342 · Team 4 · local demo · nothing is posted to Bluesky</div>",
                unsafe_allow_html=True)
    st.title("potential-political-investment-scam")
    check, upload, tests = st.tabs(["1 · Check a post", "2 · Try your own", "3 · Run the test set"])
    with check:
        tab_check_post()
    with upload:
        tab_try_your_own()
    with tests:
        tab_run_tests()


main()
