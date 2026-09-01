"""Canonical fire / no-fire CNN architecture (Phase 1 upgrade).

Single source of truth for the model consuming/serving `fire_cnn_v1.pt`.
Shared by the training script (`ai-model/src/train_fire_cnn.py`) and the
backend inference service (`backend/app/services/image_verification_service.py`).
"""
import torch
import torch.nn as nn

# ImageNet-style normalization used for both training and inference. Kept in
# one place so the checkpoint manifest and the serving path can never drift.
NORMALIZE_MEAN = (0.485, 0.456, 0.406)
NORMALIZE_STD = (0.229, 0.224, 0.225)


class FireCNN(nn.Module):
    """Small from-scratch classifier: a minimal, fully reproducible artifact.

    The checkpoint bundles this architecture's state_dict together with a
    manifest (classes / class_to_idx / input_size / normalize). Inference must
    rebuild `FireCNN`, load the state_dict, and report results using the
    manifest's class ordering.
    """

    def __init__(self, num_classes: int = 2):
        super().__init__()
        self.features = nn.Sequential(
            self._block(3, 32),
            self._block(32, 64),
            self._block(64, 128),
            self._block(128, 256),
        )
        self.classifier = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Flatten(),
            nn.Dropout(0.4),
            nn.Linear(256, 128),
            nn.ReLU(inplace=True),
            nn.Dropout(0.2),
            nn.Linear(128, num_classes),
        )
        self._init_weights()

    @staticmethod
    def _block(in_ch, out_ch):
        return nn.Sequential(
            nn.Conv2d(in_ch, out_ch, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
        )

    def _init_weights(self):
        for m in self.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode="fan_out", nonlinearity="relu")
            elif isinstance(m, nn.BatchNorm2d):
                nn.init.constant_(m.weight, 1)
                nn.init.constant_(m.bias, 0)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.classifier(self.features(x))
