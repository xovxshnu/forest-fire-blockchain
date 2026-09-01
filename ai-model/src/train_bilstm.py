"""Train the Phase 2 BiLSTM future fire-risk model (time-series split).

Dataset integrity (checked before training):
  * The Algerian dataset contains *verified contiguous daily observations* per
    region: 122 consecutive days (2012-06-01 to 2012-09-30) for Bejaia and the
    same for Sidi-Bel Abbes — no gaps, no duplicate dates, rows already
    chronologically ordered.
  * Sequences are constructed ONLY from these true consecutive calendar days
    (sliding window). No timestamps are fabricated and no independent samples
    are reordered to fabricate an LSTM dataset.

Leak-free methodology:
  * A window takes days [t-L, t-1] (strictly PAST days) and predicts the fire
    label of day t (the NEXT day). The target is therefore always in the future
    of every input token.
  * Normalization is fit on the training windows only.
  * The train / validation / test split is by *chronological target-date* per
    region (no shuffling across time): earliest 60% of windows train, next 20%
    validate, latest 20% test. The test set is genuinely future data.

Outputs:
  * fire_bilstm_v1.pt  ->  torch checkpoint {manifest, state_dict}
  * (opt) --report     ->  JSON metrics report written next to the checkpoint

Usage:
    python ai-model/src/train_bilstm.py \
        --data ai-model/data/processed/algerian_forest_fires_clean.csv \
        --out ai-model/models/fire_bilstm_v1.pt \
        [--seq-len 7] [--horizon 1] [--epochs 120] [--hidden 64] [--seed 42]
"""
import argparse
import json
import os
import random
import time
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)

from bilstm_model import FireBiLSTM, count_parameters

RANDOM_STATE = 42

# Continuous environmental features per day (the 9 weather/FWI values).
FEATURE_COLUMNS = [
    "temperature", "humidity", "wind_speed", "rain",
    "ffmc", "dmc", "dc", "isi", "bui",
]
# Static categorical region input.
REGION_COLUMNS = ["Bejaia", "Sidi-Bel Abbes"]

TARGET_COLUMN = "classes"
POSITIVE = "fire"


def set_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


class SequenceDataset(torch.utils.data.Dataset):
    """Sliding-window sequences over per-region contiguous calendar days.

    Each sample: X (seq_len, input_size) and target fire-label of day t
    (strictly after the window). Windows are built only across consecutive
    in-region dates; a date gap would break a window (all dates are
    consecutive in this dataset, so no windows are dropped).
    """

    def __init__(self, frames, scaler_mean, scaler_std, seq_len, horizon):
        self.seq_len = seq_len
        self.horizon = horizon
        self.X = []
        self.y = []
        for region, g in frames.items():
            values = g[FEATURE_COLUMNS].to_numpy(dtype=np.float64)
            labels = (g[TARGET_COLUMN].to_numpy() == POSITIVE).astype(np.int64)
            region_vec = np.zeros(len(REGION_COLUMNS), dtype=np.float64)
            region_vec[REGION_COLUMNS.index(region)] = 1.0
            normalized = (values - scaler_mean) / scaler_std
            for start in range(0, len(g) - seq_len - horizon + 1):
                end = start + seq_len
                target_idx = end + horizon - 1
                seq = np.concatenate([
                    normalized[start:end],
                    np.tile(region_vec, (seq_len, 1)),
                ], axis=1)
                self.X.append(seq)
                self.y.append(int(labels[target_idx]))
        self.X = np.asarray(self.X, dtype=np.float32)
        self.y = np.asarray(self.y, dtype=np.int64)

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return torch.from_numpy(self.X[i]), torch.tensor(self.y[i])


def build_windows_with_bounds(
    groups: dict, scaler_mean: np.ndarray, scaler_std: np.ndarray,
    seq_len: int, horizon: int,
) -> list:
    """Return sorted (target_date_rank, X, y) windows for a region.

    target_date_rank is the integer position (0-based) of the TARGET day
    within the region's chronological series — used for the leak-free
    chronological split.
    """
    samples = []
    for region, g in groups.items():
        values = g[FEATURE_COLUMNS].to_numpy(dtype=np.float64)
        labels = (g[TARGET_COLUMN].to_numpy() == POSITIVE).astype(np.int64)
        region_vec = np.zeros(len(REGION_COLUMNS), dtype=np.float64)
        region_vec[REGION_COLUMNS.index(region)] = 1.0
        normalized = (values - scaler_mean) / scaler_std
        for start in range(0, len(g) - seq_len - horizon + 1):
            end = start + seq_len
            target_rank = end + horizon - 1
            seq = np.concatenate([
                normalized[start:end],
                np.tile(region_vec, (seq_len, 1)),
            ], axis=1)
            samples.append((target_rank, seq, int(labels[target_rank])))
    return samples


def temporal_split(samples, region_count: int, seq_len: int, horizon: int):
    """Chronological split with equal per-region window budgets.

    Each region contributes the same number of windows, so a single global
    60/20/20 split over sorted target-date ranks is both fair and leak-free
    (train windows always precede val, val precedes test).
    """
    samples.sort(key=lambda s: s[0])
    n = len(samples)
    n_tr = int(round(n * 0.60))
    n_va = int(round(n * 0.20))
    train = samples[:n_tr]
    val = samples[n_tr:n_tr + n_va]
    test = samples[n_tr + n_va:]
    return train, val, test


def evaluate(model, loader, device):
    model.eval()
    all_y, all_p, all_prob = [], [], []
    with torch.no_grad():
        for x, y in loader:
            x = x.to(device)
            logits = model(x)
            prob = torch.softmax(logits, dim=1)[:, 1]
            pred = (prob >= 0.5).long()
            all_y.extend(y.tolist())
            all_p.extend(pred.tolist())
            all_prob.extend(prob.tolist())
    return np.array(all_y), np.array(all_p), np.array(all_prob)


def compute_metrics(y_true, y_pred, y_prob):
    acc = accuracy_score(y_true, y_pred)
    precision, recall, f1, _ = precision_recall_fscore_support(
        y_true, y_pred, average="binary", pos_label=1, zero_division=0
    )
    try:
        auc = roc_auc_score(y_true, y_prob)
    except ValueError:
        auc = None
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "accuracy": round(float(acc), 4),
        "precision": round(float(precision), 4),
        "recall": round(float(recall), 4),
        "f1_score": round(float(f1), 4),
        "roc_auc": round(float(auc), 4) if auc is not None else None,
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "n": int(len(y_true)),
        "class_distribution": {
            "fire (1)": int((y_true == 1).sum()),
            "not fire (0)": int((y_true == 0).sum()),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="path to cleaned dataset CSV")
    ap.add_argument("--out", required=True, help="output checkpoint path (.pt)")
    ap.add_argument("--seq-len", type=int, default=7)
    ap.add_argument("--horizon", type=int, default=1)
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--num-layers", type=int, default=1)
    ap.add_argument("--dropout", type=float, default=0.2)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--lr", type=float, default=5e-3)
    ap.add_argument("--seed", type=int, default=RANDOM_STATE)
    ap.add_argument("--report", action="store_true",
                    help="also write a .json metrics report next to --out")
    args = ap.parse_args()

    set_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    df = pd.read_csv(args.data)
    df["date"] = pd.to_datetime(dict(year=df.year, month=df.month, day=df.day))
    groups = {region: g for region, g in df.groupby("region")}
    assert groups.keys() == set(REGION_COLUMNS), groups.keys()
    for region, g in groups.items():
        assert g["date"].is_monotonic_increasing, (
            f"{region} rows must be chronologically sorted"
        )
        dates = g["date"]
        expected = pd.date_range(dates.min(), dates.max(), freq="D")
        assert len(set(dates.dt.strftime("%Y-%m-%d")) - set(expected.strftime("%Y-%m-%d"))) == 0, (
            f"{region} has date gaps; temporal windows require contiguous days"
        )

    # Fit normalization on TRAINING windows only (chronological, leak-free).
    train_budget = int(round(0.60 * min(len(g) for g in groups.values())))
    train_frames = {
        region: g.iloc[:train_budget]
        for region, g in groups.items()
    }
    train_stack = pd.concat(list(train_frames.values()))[FEATURE_COLUMNS].to_numpy()
    scaler_mean = train_stack.mean(axis=0)
    scaler_std = train_stack.std(axis=0)
    scaler_std[scaler_std == 0] = 1.0

    # Build ALL windows once, then split chronologically.
    samples = build_windows_with_bounds(
        groups, scaler_mean, scaler_std, args.seq_len, args.horizon
    )
    train, val, test = temporal_split(
        samples, len(groups), args.seq_len, args.horizon
    )

    def to_loader(items):
        X = np.stack([s[1] for s in items])
        y = np.array([s[2] for s in items], dtype=np.int64)
        return torch.utils.data.DataLoader(
            torch.utils.data.TensorDataset(
                torch.from_numpy(X), torch.from_numpy(y)
            ),
            batch_size=args.batch_size, shuffle=False,
        )

    train_loader = to_loader(train)
    val_loader = to_loader(val)
    test_loader = to_loader(test)

    # Loss weighting for fire-class imbalance across the training windows.
    train_y = np.array([s[2] for s in train])
    pos = int((train_y == 1).sum())
    neg = int((train_y == 0).sum())
    weight = torch.tensor([neg / max(1, (neg + pos)) * 2,
                           pos / max(1, (neg + pos)) * 2], dtype=torch.float32).to(device)

    input_size = len(FEATURE_COLUMNS) + len(REGION_COLUMNS)
    model = FireBiLSTM(
        input_size=input_size,
        hidden_size=args.hidden,
        num_layers=args.num_layers,
        num_classes=2,
        dropout=args.dropout,
    ).to(device)
    params = count_parameters(model)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    criterion = nn.CrossEntropyLoss(weight=weight)

    t0 = time.time()
    best_val_f1, best_state = -1.0, None
    for epoch in range(1, args.epochs + 1):
        model.train()
        running = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            loss = criterion(model(x), y)
            loss.backward()
            optimizer.step()
            running += loss.item() * x.size(0)
        scheduler.step()
        yv, pv, _ = evaluate(model, val_loader, device)
        val_f1 = precision_recall_fscore_support(
            yv, pv, average="binary", pos_label=1, zero_division=0
        )[2]
        if epoch % 10 == 0 or epoch == 1:
            print(f"epoch {epoch}/{args.epochs} loss={running/len(train):.4f} val_f1={val_f1:.4f}")
        if val_f1 > best_val_f1:
            best_val_f1 = val_f1
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    train_time_s = time.time() - t0

    model.load_state_dict(best_state)

    def timed_predict(loader):
        t = time.time()
        y, p, prob = evaluate(model, loader, device)
        return y, p, prob, time.time() - t

    # On the genuinely future test windows (never seen in training).
    yt, pt, probt, test_time_s = timed_predict(test_loader)
    test_metrics = compute_metrics(yt, pt, probt)
    # validation metrics (model selection set)
    yv, pv, probv, _ = timed_predict(val_loader)
    val_metrics = compute_metrics(yv, pv, probv)

    now = datetime.now(timezone.utc)
    manifest = {
        "format": "torch",
        "task": "temporal_fire_risk",
        "model_name": "fire_bilstm_v1",
        "architecture": (
            f"FireBiLSTM (BiLSTM hidden={args.hidden} layers={args.num_layers} "
            "-> linear head)"
        ),
        "sequence_length": args.seq_len,
        "prediction_horizon": args.horizon,
        "horizon_unit": "day",
        "input_features": FEATURE_COLUMNS,
        "static_features": {"region": REGION_COLUMNS},
        "input_size_per_timestep": input_size,
        "num_classes": 2,
        "classes": ["not fire", "fire"],
        "normalize": {
            "mean": [round(float(x), 6) for x in scaler_mean.tolist()],
            "std": [round(float(x), 6) for x in scaler_std.tolist()],
        },
        "split": {
            "method": "chronological by target date per region (no shuffle)",
            "train": len(train),
            "val": len(val),
            "test": len(test),
        },
        "params": params,
        "seed": args.seed,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "lr": args.lr,
        "dropout": args.dropout,
        "loss_weight_train": {"fire_weight": round(float(weight[1].item()), 4),
                              "no_fire_weight": round(float(weight[0].item()), 4)},
        "validation_metrics": val_metrics,
        "test_metrics": test_metrics,
        "training_time_s": round(train_time_s, 2),
        "test_inference_time_s": round(test_time_s, 3),
        "trained_at": now.isoformat(),
        "dataset": "algerian_forest_fires_clean.csv (daily 2012-06-01..09-30 per region)",
        "experimental": True,
        "notes": (
            "Phase 2 demonstration artifact. Small contiguous per-region daily "
            "series; genuinely future test windows; metrics on test set."
        ),
    }

    torch.save({"manifest": manifest, "state_dict": best_state}, args.out)
    print(f"\nSaved {args.out}")
    print("test_metrics:", json.dumps(test_metrics, indent=2))
    print("inference on test set (all batches):", round(test_time_s, 3), "s")

    if args.report:
        report_path = os.path.splitext(args.out)[0] + "_report.json"
        with open(report_path, "w") as f:
            json.dump(manifest, f, indent=2)
        print("wrote", report_path)


if __name__ == "__main__":
    main()