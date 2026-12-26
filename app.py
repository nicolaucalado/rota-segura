"""Rota Segura web application: core API from predict.py plus page and UI data.

Run locally:
    uv run uvicorn app:app --host 0.0.0.0 --port 9696
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import common
import predict as core
from predict import AccidentContext

STATIC_DIR = Path(__file__).resolve().parent / "static"
app: FastAPI = core.app
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Presets validated against metadata['options'] at startup. They span the four
# reading bands and give a visitor an immediate way to try the service.
EXAMPLES = [
    {
        "id": "dawn_single_rural",
        "values": {
            "uf": "MG", "br": "381", "mes": 7, "dia_semana": "domingo", "hora": 6,
            "fase_dia": "Amanhecer", "condicao_metereologica": "Céu Claro",
            "tipo_pista": "Simples", "tracado": "Curva", "uso_solo": "Rural",
            "sentido_via": "Crescente",
        },
    },
    {
        "id": "dawn_fog_single",
        "values": {
            "uf": "SC", "br": "101", "mes": 6, "dia_semana": "terça-feira", "hora": 6,
            "fase_dia": "Amanhecer", "condicao_metereologica": "Nevoeiro/Neblina",
            "tipo_pista": "Simples", "tracado": "Declive", "uso_solo": "Rural",
            "sentido_via": "Decrescente",
        },
    },
    {
        "id": "night_dual_urban",
        "values": {
            "uf": "DF", "br": "20", "mes": 8, "dia_semana": "sábado", "hora": 2,
            "fase_dia": "Plena Noite", "condicao_metereologica": "Nublado",
            "tipo_pista": "Dupla", "tracado": "Reta", "uso_solo": "Urbano",
            "sentido_via": "Crescente",
        },
    },
    {
        "id": "day_dual_urban",
        "values": {
            "uf": "SP", "br": "116", "mes": 5, "dia_semana": "quarta-feira", "hora": 14,
            "fase_dia": "Pleno dia", "condicao_metereologica": "Céu Claro",
            "tipo_pista": "Dupla", "tracado": "Reta", "uso_solo": "Urbano",
            "sentido_via": "Crescente",
        },
    },
]


def _check_examples() -> None:
    for example in EXAMPLES:
        AccidentContext(**example["values"])


_check_examples()


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/explain")
def explain(context: AccidentContext) -> dict:
    """Prediction plus plain-language risk band, base-rate comparison and factors."""
    probability = core.predict_proba(context)
    payload = core.prediction_payload(probability)
    factors, base_value = core.contributions(context)
    base_rate = float(core.metadata["history"]["fatal_rate"])
    payload.update(
        {
            "base_rate": base_rate,
            "vs_base_rate": probability / base_rate if base_rate else 0.0,
            "factors": factors,
            "base_value_log_odds": round(base_value, 6),
        }
    )
    return payload


@app.get("/ui/options")
def ui_options() -> dict:
    return {
        "options": core.metadata["options"],
        "phase_by_hour": core.metadata["phase_by_hour"],
        "examples": EXAMPLES,
        "default_example": EXAMPLES[0]["id"],
        "threshold": core.metadata["threshold"],
        "bands": core.metadata["bands"],
        "version": core.metadata["version"],
    }


@app.get("/ui/insights")
def ui_insights() -> dict:
    m = core.metadata
    return {
        "version": m["version"],
        "threshold": m["threshold"],
        "bands": m["bands"],
        "history": m["history"],
        "segments": m["segments"],
        "global_importance": m["global_importance"],
        "test_metrics": m["test_metrics"],
        "validation_metrics": m["validation_metrics"],
        "model": m["model_label"],
        "model_params": m["model_params"],
        "rows": m["rows"],
        "fatal_rates": m["fatal_rates"],
        "features": m["features"],
        "excluded_post_outcome": m["excluded_post_outcome"],
        "data_source": m["data"]["source"],
        "data_source_url": m["data"]["source_url"],
        "data_license_note": m["data"]["license_note"],
        "zips": m["data"]["zips"],
    }
