from app.models.base import CamelModel
from typing import Optional

class PredictInput(CamelModel):
    day: int
    month: int
    temperature: float
    humidity: float
    wind_speed: float
    rain: float
    ffmc: float
    dmc: float
    dc: float
    isi: float
    bui: float

class PredictResponse(CamelModel):
    fire_probability: float
    predicted_class: str
    risk_level: str
