"""FireBiLSTM — bidirectional LSTM for future forest-fire risk (Phase 2).

Predicts next-day fire risk from a sliding window of prior daily
environmental observations. Two output classes (fire / not fire); the sigmoid
head produces a fire probability for risk-band mapping outside this module.

This network is intentionally small (a hackathon-demonstration artifact) and is
trained from scratch on the Algerian daily series. It is NOT a production
forecast engine; see the training report for limitations.
"""
from __future__ import annotations

import torch
import torch.nn as nn


class FireBiLSTM(nn.Module):
    """BiLSTM over [seq_len, n_features] windows -> fire / not-fire logits.

    Args:
        input_size:   features per timestep (continuous env + static region).
        hidden_size:  LSTM hidden units (both directions).
        num_layers:   stacked recurrent layers.
        num_classes:  output classes (fire / not fire).
        dropout:      dropout applied between recurrent layers (0 when
                      num_layers == 1) and before the classifier head.
    """

    def __init__(
        self,
        input_size: int,
        hidden_size: int = 64,
        num_layers: int = 1,
        num_classes: int = 2,
        dropout: float = 0.0,
    ):
        super().__init__()
        self.input_size = input_size
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.num_classes = num_classes
        self.dropout_p = dropout

        self.lstm = nn.LSTM(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            bidirectional=True,
            dropout=(dropout if num_layers > 1 else 0.0),
        )
        # Concatenated forward+backward final hidden -> classes.
        self.head = nn.Sequential(
            nn.Linear(hidden_size * 2, hidden_size),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """x: (batch, seq_len, input_size) -> logits: (batch, num_classes)."""
        if x.dtype != torch.float32:
            x = x.to(torch.float32)
        if x.device != next(self.parameters()).device:
            x = x.to(next(self.parameters()).device)
        out, _ = self.lstm(x)
        last = out[:, -1, :]  # final timestep, both directions concatenated
        return self.head(last)


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)