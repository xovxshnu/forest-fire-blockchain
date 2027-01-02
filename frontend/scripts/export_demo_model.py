"""Export the trained random forest to compact JSON for the static demo.

Also writes a parity fixture: random in-range inputs with the answers the
backend's own predict_fire() gives, so `npm test` can check the JavaScript
port against scikit-learn.

Run from the repository root with the backend's Python environment:
    python frontend/scripts/export_demo_model.py
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend" / "src" / "demo" / "data"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "backend"))

import pandas as pd  # noqa: E402

from app.ml.model_loader import get_contract, get_model  # noqa: E402
from app.ml.predict import predict_fire  # noqa: E402

model = get_model()
contract = get_contract()
features = list(contract.keys())
fire = list(model.classes_).index(1)

trees = []
for estimator in model.estimators_:
    t = estimator.tree_
    counts = [t.value[i][0] for i in range(t.node_count)]
    trees.append({
        "f": [int(x) if x >= 0 else -1 for x in t.feature],
        "t": [float(t.threshold[i]) if t.feature[i] >= 0 else 0 for i in range(t.node_count)],
        "l": t.children_left.tolist(),
        "r": t.children_right.tolist(),
        # fire probability, only needed at leaves
        "p": [float(c[fire] / c.sum()) if t.feature[i] < 0 else 0 for i, c in enumerate(counts)],
    })

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "model.json").write_text(
    json.dumps({"features": features, "trees": trees}, separators=(",", ":")), encoding="utf-8")

rng = random.Random(42)
ranges = {k: tuple(map(float, v["range"].split("-"))) for k, v in contract.items()}


def sample():
    row = {}
    for name, (low, high) in ranges.items():
        if contract[name]["type"] == "int":
            row[name] = rng.randint(int(low), int(high))
        else:
            value = rng.uniform(low, high)
            row[name] = round(value, 1) if rng.random() < 0.7 else value
    return row


rows = [sample() for _ in range(500)]
# Edge cases: inputs sitting exactly on split thresholds (float32 rounding matters).
for tree in trees[:100]:
    row = sample()
    name = features[tree["f"][0]]
    if contract[name]["type"] != "int":
        row[name] = tree["t"][0]
        rows.append(row)

cases = []
for row in rows:
    proba = float(model.predict_proba(pd.DataFrame([row])[features])[0][fire])
    cases.append({"input": row, "proba": proba, "expected": predict_fire(row)})

(OUT / "parity.json").write_text(json.dumps(cases, separators=(",", ":")), encoding="utf-8")
print(f"{len(trees)} trees, {len(cases)} parity cases -> {OUT}")
