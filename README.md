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

Starter code (`pylabel/`, `test_labeler.py`, `get_post_test.py`) is from the [course repo](https://github.com/tomrist/cs5342-fall2025/tree/main/bluesky-assign3).
