# CS 5342 A3 — Political Deepfake Investment Scam Labeler (Team 4)

Robbie Dornbush, Yilin Wu, Guillermo Basterra, Mingyuan Pang

Work in progress. See [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) for the spec.

## Setup
```bash
cp .env-TEMPLATE .env   # fill in Bluesky handle, app password, Anthropic key
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python get_post_test.py  # should print "Successfully loaded post"
```

## Run
```bash
python -m scripts.make_sample_images   # build synthetic images (gitignored; downloads PD portraits)
python -m scripts.show_posts          # load and print every data.csv row (real rows need .env)
pytest                                # offline unit tests
```

## Files
- `data.csv` — test set (schema in plan §5)
- `data/images/` — synthetic post images, built locally and gitignored; `SOURCES.md` lists portrait sources + licenses
- `scripts/make_sample_images.py` — builds the synthetic images
- `labeler/loader.py` — `Post` dataclass; loaders for Bluesky URLs (images via CDN) and local `data.csv` rows
- `scripts/show_posts.py` — loader smoke test
- `tests/` — pytest unit tests

Starter code (`pylabel/`, `test_labeler.py`, `get_post_test.py`) is from the [course repo](https://github.com/tomrist/cs5342-fall2025/tree/main/bluesky-assign3).
