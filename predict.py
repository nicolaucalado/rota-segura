"""Core FastAPI service for Rota Segura.

Run locally:
    uv run uvicorn predict:app --host 0.0.0.0 --port 9696

The JSON API exposes /health and /predict. The bilingual web page and the
explanation endpoints are added in app.py (use app:app for everything).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import pickle
from pathlib import Path

import pandas as pd
import xgboost as xgb
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field, field_validator

import common

MODEL_DIR = Path(os.environ.get("MODEL_DIR", Path(__file__).resolve().parent))
MODEL_PATH = MODEL_DIR / "model.bin"
METADATA_PATH = MODEL_DIR / "model_metadata.json"


def load_model():
    """Load the pipeline only if model.bin matches the checksum in the metadata."""
    metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    content = MODEL_PATH.read_bytes()
    if hashlib.sha256(content).hexdigest() != metadata["model_sha256"]:
        raise RuntimeError("model.bin does not match model_metadata.json. Run train.py again.")
    return pickle.loads(content), metadata


pipeline, metadata = load_model()
ALLOWED = metadata["options"]
THRESHOLD = float(metadata["threshold"])
BANDS = metadata["bands"]
PREP = pipeline.named_steps["prep"]
ENCODED_NAMES = [str(name) for name in PREP.get_feature_names_out()]
ENCODED_GROUPS = common.encoded_feature_groups(ENCODED_NAMES)
GROUP_INDEX: dict[str, list[int]] = {feature: [] for feature in common.FEATURES}
for _index, _group in enumerate(ENCODED_GROUPS):
    GROUP_INDEX.setdefault(_group, []).append(_index)


def _check_choice(value: str, field: str) -> str:
    if value not in ALLOWED[field]:
        raise ValueError(
            f"Unknown value for {field!r}. See GET /ui/options for allowed values."
        )
    return value


class AccidentContext(BaseModel):
    """Ex-ante context of a crash recorded by the PRF (no outcome fields)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    uf: str = Field(description="State code, e.g. MG")
    br: str = Field(description="Federal highway number, e.g. 381")
    mes: int = Field(ge=1, le=12, description="Month (1-12)")
    dia_semana: str = Field(description="Weekday in Portuguese, e.g. segunda-feira")
    hora: int = Field(ge=0, le=23, description="Hour of the day (0-23)")
    fase_dia: str = Field(description="Day phase recorded by the PRF, e.g. Pleno dia")
    condicao_metereologica: str = Field(description="Weather condition")
    tipo_pista: str = Field(description="Road layout: Simples, Dupla or Múltipla")
    tracado: str = Field(description="Grouped alignment: Reta, Curva, Aclive, Declive, Interseção, Rotatória, Retorno, Outros")
    uso_solo: str = Field(description="Land use: Urbano or Rural")
    sentido_via: str = Field(description="Direction: Crescente, Decrescente or Não Informado")

    @field_validator("uf")
    @classmethod
    def _uf(cls, value: str) -> str:
        return _check_choice(value.upper(), "uf")

    @field_validator("br", mode="before")
    @classmethod
    def _br(cls, value) -> str:
        return _check_choice(str(value).strip(), "br")

    @field_validator("mes")
    @classmethod
    def _mes(cls, value: int) -> int:
        _check_choice(str(value), "mes")
        return value

    @field_validator("hora")
    @classmethod
    def _hora(cls, value: int) -> int:
        _check_choice(str(value), "hora")
        return value

    @field_validator("dia_semana")
    @classmethod
    def _dia_semana(cls, value: str) -> str:
        return _check_choice(value, "dia_semana")

    @field_validator("fase_dia")
    @classmethod
    def _fase_dia(cls, value: str) -> str:
        return _check_choice(value, "fase_dia")

    @field_validator("condicao_metereologica")
    @classmethod
    def _clima(cls, value: str) -> str:
        return _check_choice(value, "condicao_metereologica")

    @field_validator("tipo_pista")
    @classmethod
    def _tipo_pista(cls, value: str) -> str:
        return _check_choice(value, "tipo_pista")

    @field_validator("tracado")
    @classmethod
    def _tracado(cls, value: str) -> str:
        return _check_choice(value, "tracado")

    @field_validator("uso_solo")
    @classmethod
    def _uso_solo(cls, value: str) -> str:
        return _check_choice(value, "uso_solo")

    @field_validator("sentido_via")
    @classmethod
    def _sentido_via(cls, value: str) -> str:
        return _check_choice(value, "sentido_via")

    def as_row(self) -> dict[str, str]:
        values = self.model_dump()
        return {feature: str(values[feature]) for feature in common.FEATURES}


def predict_proba(context: AccidentContext) -> float:
    row = pd.DataFrame([context.as_row()], columns=common.FEATURES)
    probability = float(pipeline.predict_proba(row)[0, 1])
    return min(max(probability, 0.0), 1.0)


def contributions(context: AccidentContext) -> tuple[list[dict], float]:
    """Per-feature contributions in log-odds (TreeSHAP) plus the base value."""
    row = pd.DataFrame([context.as_row()], columns=common.FEATURES)
    encoded = PREP.transform(row)
    booster = pipeline.named_steps["clf"].get_booster()
    contribs = booster.predict(xgb.DMatrix(encoded), pred_contribs=True)[0]
    base_value = float(contribs[-1])
    factors = []
    for feature in common.FEATURES:
        value = float(sum(contribs[i] for i in GROUP_INDEX[feature]))
        factors.append(
            {
                "feature": feature,
                "value": str(context.as_row()[feature]),
                "contribution": round(value, 6),
                "direction": "up" if value >= 0 else "down",
            }
        )
    factors.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    return factors, base_value


def prediction_payload(probability: float) -> dict:
    return {
        "priority": bool(probability >= THRESHOLD),
        "probability": round(probability, 6),
        "threshold": THRESHOLD,
        "risk_band": common.band_for(probability, BANDS),
        "model": metadata["model"],
    }


app = FastAPI(
    title="Rota Segura API",
    description=(
        "Estimates the probability that a crash recorded on a Brazilian federal highway "
        "would be fatal, using only ex-ante context (before the outcome is known). "
        "It is a prioritisation aid, not a causal model or an individual risk score."
    ),
    version=metadata["version"],
)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "model": metadata["model"],
        "model_sha256": metadata["model_sha256"],
        "threshold": THRESHOLD,
    }


@app.post("/predict")
def predict(context: AccidentContext) -> dict:
    return prediction_payload(predict_proba(context))
