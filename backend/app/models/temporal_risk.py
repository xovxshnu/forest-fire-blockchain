"""Phase 2 — temporal fire-risk (BiLSTM) request/response models.

Separate add-on to the RandomForest /predict contract which stays unchanged.
The temporal input is a chronologically-ordered window of daily environmental
observations; the model predicts the NEXT-day fire risk.
"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.models.base import CamelModel


class TemporalDailyRecord(BaseModel):
    temperature: float
    humidity: float
    wind_speed: float
    rain: float = 0.0
    ffmc: float
    dmc: float
    dc: float
    isi: float
    bui: float


class TemporalRiskInput(CamelModel):
    """A sliding window of consecutive daily observations (oldest first)."""

    sequence: List[TemporalDailyRecord] = Field(
        ..., min_length=1, max_length=60,
        description="Chronologically ordered daily observations (oldest first).",
    )
    region: str = Field(
        ...,
        description="Region name the window belongs to, e.g. 'Bejaia' or 'Sidi-Bel Abbes'.",
    )

    @field_validator("sequence")
    @classmethod
    def sequence_must_be_chronological(cls, value):
        """Validation stub documenting the ordering contract.

        The dataset's true dates are not sent by the client, so chronological
        correctness is asserted in the service against the model's expected
        sequence length; here we only enforce a non-empty, bounded window.
        """
        return value


class TemporalRiskResponse(CamelModel):
    status: str
    probability: Optional[float] = None
    predicted_class: Optional[str] = None
    risk_level: Optional[str] = None
    model: Optional[str] = None
    prediction_horizon: Optional[int] = None
    explanation: str