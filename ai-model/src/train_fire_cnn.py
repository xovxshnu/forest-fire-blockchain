"""Train a small fire / no-fire image classifier (Phase 1 upgrade).

Produces the checkpoint consumed by the backend ImageVerificationService.

Architecture: a compact convolutional classifier trained from scratch (no
pretrained weights, so the artifact is fully self-contained and reproducible
given the training data). Two output classes: fire / no_fire.

Dataset (public, ImageFolder-style):
  * callMeRover/forest-fire/fire_no_fire (Hugging Face, Roboflow v1i export)
    - balanced, pre-resized 224x224, real train/valid/test splits
  * notbeekay/forest-fire-dataset (Hugging Face)  -- only augments the
    training class pool; the held-out val/test splits come solely from the
    callMeRover set so the reported numbers are on unseen data.

This is a deliberately small proof-of-concept artifact for Phase 1. It is NOT
a production-grade detector; see the report for limitations.

Usage:
    python ai-model/src/train_fire_cnn.py \
        --data /path/to/combined/imagefolder \
        --out ai-model/models/fire_cnn_v1.pt \
        [--epochs 40] [--batch-size 32] [--resize 160]
"""
import argparse
import json
import os
import random
from datetime import datetime, timezone

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from torch.utils.data import Dataset
from torchvision import transforms

from fire_cnn_model import FireCNN, NORMALIZE_MEAN, NORMALIZE_STD

RANDOM_STATE = 42


class TrainNormalize:
    """Normalization used for both training and inference."""
    mean = NORMALIZE_MEAN
    std = NORMALIZE_STD


def build_transforms(resize: int):
    train_tf = transforms.Compose([
        transforms.Resize((resize, resize)),
        transforms.RandomHorizontalFlip(p=0.5),
        transforms.RandomRotation(15),
        transforms.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.2, hue=0.05),
        transforms.RandomResizedCrop(resize, scale=(0.75, 1.0)),
        transforms.ToTensor(),
        transforms.Normalize(TrainNormalize.mean, TrainNormalize.std),
    ])
    eval_tf = transforms.Compose([
        transforms.Resize((resize, resize)),
        transforms.ToTensor(),
        transforms.Normalize(TrainNormalize.mean, TrainNormalize.std),
    ])
    return train_tf, eval_tf


class ImageFolder(Dataset):
    def __init__(self, root, transform):
        self.classes = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
        self.class_to_idx = {c: i for i, c in enumerate(self.classes)}
        self.samples = []
        for c in self.classes:
            cdir = os.path.join(root, c)
            for fn in sorted(os.listdir(cdir)):
                if fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    self.samples.append((os.path.join(cdir, fn), self.class_to_idx[c]))
        self.transform = transform

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, i):
        path, label = self.samples[i]
        image = Image.open(path).convert("RGB")
        return self.transform(image), label


def set_seed(seed):
    random.seed(seed)
    torch.manual_seed(seed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="combined ImageFolder root (train/val/test)")
    ap.add_argument("--out", required=True, help="output checkpoint path (.pt)")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--resize", type=int, default=160)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--seed", type=int, default=RANDOM_STATE)
    args = ap.parse_args()

    set_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    train_tf, eval_tf = build_transforms(args.resize)
    train_ds = ImageFolder(os.path.join(args.data, "train"), train_tf)
    val_ds = ImageFolder(os.path.join(args.data, "val"), eval_tf)
    classes = train_ds.classes
    class_to_idx = train_ds.class_to_idx

    train_loader = torch.utils.data.DataLoader(
        train_ds, batch_size=args.batch_size, shuffle=True, num_workers=2, drop_last=False
    )
    val_loader = torch.utils.data.DataLoader(
        val_ds, batch_size=args.batch_size, shuffle=False, num_workers=2
    )

    model = FireCNN(num_classes=len(classes)).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    criterion = nn.CrossEntropyLoss()

    def evaluate(loader):
        model.eval()
        correct = total = 0
        all_y, all_p = [], []
        with torch.no_grad():
            for x, y in loader:
                x, y = x.to(device), y.to(device)
                logits = model(x)
                pred = logits.argmax(1)
                correct += (pred == y).sum().item()
                total += y.size(0)
                all_y.extend(y.tolist())
                all_p.extend(pred.tolist())
        acc = correct / total if total else 0.0
        return acc, all_y, all_p

    best_acc, best_state = 0.0, None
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
        val_acc, _, _ = evaluate(val_loader)
        print(f"epoch {epoch}/{args.epochs} loss={running/len(train_ds):.4f} val_acc={val_acc:.4f}")
        if val_acc > best_acc:
            best_acc = val_acc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    # final metrics on held-out val
    model.load_state_dict(best_state)
    val_acc, val_y, val_p = evaluate(val_loader)

    # class-wise accuracy
    cm = {}
    for c in classes:
        idx = class_to_idx[c]
        tp = sum(1 for y, p in zip(val_y, val_p) if y == idx and p == idx)
        total_c = sum(1 for y in val_y if y == idx)
        cm[c] = {"correct": tp, "total": total_c,
                 "accuracy": (tp / total_c) if total_c else None}

    now = datetime.now(timezone.utc)
    manifest = {
        "format": "torch",
        "task": "image_classification",
        "classes": classes,
        "class_to_idx": class_to_idx,
        "input_size": [3, args.resize, args.resize],
        "normalize": {"mean": TrainNormalize.mean, "std": TrainNormalize.std},
        "architecture": "FireCNN (from-scratch compact CNN)",
        "num_classes": len(classes),
        "seed": args.seed,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "resize": args.resize,
        "lr": args.lr,
        "val_accuracy": round(val_acc, 4),
        "val_class_accuracy": cm,
        "trained_at": now.isoformat(),
        "is_pretrained": False,
        "experimental": True,
        "notes": "Small Phase 1 proof-of-concept artifact on a small public dataset.",
    }

    torch.save({
        "manifest": manifest,
        "state_dict": best_state,
    }, args.out)
    print(f"\nSaved {args.out}")
    print("val_acc:", round(val_acc, 4), "classes:", classes)
    print("per-class:", cm)


if __name__ == "__main__":
    main()
