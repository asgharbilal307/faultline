"""Request and response schema for the model server.

Ranges follow the UCI Bike Sharing documentation: weather values are normalised to [0, 1].
Strict ranges matter for FaultLine: schema violations are one of the ML health signals.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class BikeFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    season: int = Field(ge=1, le=4)
    yr: int = Field(ge=0, le=1)
    mnth: int = Field(ge=1, le=12)
    hr: int = Field(ge=0, le=23)
    holiday: int = Field(ge=0, le=1)
    weekday: int = Field(ge=0, le=6)
    workingday: int = Field(ge=0, le=1)
    weathersit: int = Field(ge=1, le=4)
    temp: float = Field(ge=0.0, le=1.0)
    atemp: float = Field(ge=0.0, le=1.0)
    hum: float = Field(ge=0.0, le=1.0)
    windspeed: float = Field(ge=0.0, le=1.0)


class PredictRequest(BaseModel):
    instances: list[BikeFeatures] = Field(min_length=1, max_length=1000)


class PredictResponse(BaseModel):
    predictions: list[float]
    model_version: str


class LabelFeedback(BaseModel):
    """The true value for an earlier prediction, sent once it is known.

    The client reports which model version answered. Simplification for the lab: in
    production you would join a prediction log with a label store instead of trusting it.
    """

    model_config = ConfigDict(extra="forbid")

    model_version: str = Field(min_length=1, max_length=64)
    prediction: float = Field(ge=0)
    label: float = Field(ge=0)


class FeedbackRequest(BaseModel):
    items: list[LabelFeedback] = Field(min_length=1, max_length=1000)
