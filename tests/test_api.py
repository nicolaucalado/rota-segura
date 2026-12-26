"""API and page contract tests for the Rota Segura service."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import common
from app import app

PROJECT_DIR = Path(__file__).resolve().parents[1]
METADATA = json.loads((PROJECT_DIR / "model_metadata.json").read_text(encoding="utf-8"))

EXAMPLE = {
    "uf": "MG",
    "br": "381",
    "mes": 7,
    "dia_semana": "domingo",
    "hora": 6,
    "fase_dia": "Amanhecer",
    "condicao_metereologica": "Céu Claro",
    "tipo_pista": "Simples",
    "tracado": "Curva",
    "uso_solo": "Rural",
    "sentido_via": "Crescente",
}

LOW_RISK = {
    "uf": "SP",
    "br": "116",
    "mes": 5,
    "dia_semana": "quarta-feira",
    "hora": 14,
    "fase_dia": "Pleno dia",
    "condicao_metereologica": "Céu Claro",
    "tipo_pista": "Dupla",
    "tracado": "Reta",
    "uso_solo": "Urbano",
    "sentido_via": "Crescente",
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_reports_loaded_model(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["model"] == "xgboost"
    assert body["threshold"] == METADATA["threshold"] == common.THRESHOLD
    assert body["model_sha256"] == METADATA["model_sha256"]


def test_root_serves_the_bilingual_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Rota Segura" in response.text
    assert 'lang="pt-BR"' in response.text
    assert '/static/app.js' in response.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/i18n.js").status_code == 200


def test_ui_options_cover_all_features_and_examples(client):
    body = client.get("/ui/options").json()
    assert set(body["options"]) == set(common.FEATURES)
    assert len(body["phase_by_hour"]) == 24
    assert set(body["phase_by_hour"]) <= set(body["options"]["fase_dia"])
    assert body["threshold"] == common.THRESHOLD
    assert [b["id"] for b in body["bands"]] == ["low", "moderate", "high", "very_high"]
    assert body["examples"]
    assert body["default_example"] in {e["id"] for e in body["examples"]}
    for example in body["examples"]:
        for field, value in example["values"].items():
            assert str(value) in body["options"][field]
    # Unknown category values must never be offered as simulator options.
    for field, values in body["options"].items():
        assert len(values) == len(set(values)), field
    assert "431" not in body["options"]["br"]
    assert "484" not in body["options"]["br"]


def test_predict_contract_and_bands(client):
    response = client.post("/predict", json=EXAMPLE)
    assert response.status_code == 200
    body = response.json()
    assert 0 <= body["probability"] <= 1
    assert body["model"] == "xgboost"
    assert body["threshold"] == common.THRESHOLD
    assert body["priority"] is (body["probability"] >= common.THRESHOLD)
    assert body["risk_band"] == common.band_for(body["probability"], METADATA["bands"])


def test_predict_accepts_integer_highway_and_returns_same_probability(client):
    as_string = client.post("/predict", json=EXAMPLE).json()
    as_integer = client.post("/predict", json={**EXAMPLE, "br": 381}).json()
    assert as_string == as_integer


def test_high_and_low_risk_examples_are_ordered(client):
    high = client.post("/predict", json=EXAMPLE).json()
    low = client.post("/predict", json=LOW_RISK).json()
    assert high["priority"] is True
    assert low["priority"] is False
    assert high["probability"] > low["probability"]


def test_explain_adds_up_to_the_predicted_log_odds(client):
    body = client.post("/explain", json=EXAMPLE).json()
    factors = body["factors"]
    log_odds = body["base_value_log_odds"] + sum(f["contribution"] for f in factors)
    implied = 1 / (1 + math.exp(-log_odds))
    assert math.isclose(implied, body["probability"], abs_tol=2e-5)
    assert {f["feature"] for f in factors} == set(common.FEATURES)
    assert len(factors) == 11
    magnitudes = [abs(f["contribution"]) for f in factors]
    assert magnitudes == sorted(magnitudes, reverse=True)
    for factor in factors:
        assert factor["direction"] == ("up" if factor["contribution"] >= 0 else "down")
        assert str(factor["value"]) in METADATA["options"][factor["feature"]]
    assert math.isclose(body["vs_base_rate"], body["probability"] / body["base_rate"], rel_tol=1e-5)
    assert body["base_rate"] == pytest.approx(METADATA["history"]["fatal_rate"])


def test_validation_rejects_unknown_and_extra_fields(client):
    bad_category = client.post("/predict", json={**EXAMPLE, "tipo_pista": "Inexistente"})
    assert bad_category.status_code == 422
    extra_field = client.post("/predict", json={**EXAMPLE, "mortos": 3})
    assert extra_field.status_code == 422
    bad_hour = client.post("/predict", json={**EXAMPLE, "hora": 24})
    assert bad_hour.status_code == 422
    bad_month = client.post("/predict", json={**EXAMPLE, "mes": 0})
    assert bad_month.status_code == 422
    unknown_br = client.post("/predict", json={**EXAMPLE, "br": "999"})
    assert unknown_br.status_code == 422
    missing = {k: v for k, v in EXAMPLE.items() if k != "uf"}
    assert client.post("/predict", json=missing).status_code == 422
    assert client.post("/explain", json={**EXAMPLE, "uf": "XX"}).status_code == 422


def test_insights_do_not_expose_outcome_fields_as_features(client):
    body = client.get("/ui/insights").json()
    assert set(body["features"]) == set(common.FEATURES)
    assert set(body["features"]).isdisjoint(set(common.POST_OUTCOME_COLUMNS))
    assert set(body["excluded_post_outcome"]) == set(common.POST_OUTCOME_COLUMNS)
    assert len(body["segments"]["rows"]) == 40
    assert all(row["n"] >= 40 for row in body["segments"]["rows"])
    assert body["segments"]["year"] == 2024
    assert body["segments"]["scored_by_year"] == 2023
    predicted = [row["pred_risk"] for row in body["segments"]["rows"]]
    assert predicted == sorted(predicted, reverse=True)
    assert body["test_metrics"]["rows"] == body["rows"]["test_2025"]
    assert body["test_metrics"]["fatal"] == 5209
    assert body["test_metrics"]["roc_auc"] == pytest.approx(METADATA["test_metrics"]["roc_auc"])
    assert sum(item["importance"] for item in body["global_importance"]) == pytest.approx(1.0, abs=1e-6)
    assert set(body["history"]["groups"]) >= {
        "tipo_pista", "fase_dia", "uso_solo", "condicao_metereologica", "tracado", "uf"
    }
    assert body["rows"]["train_2023"] + body["rows"]["validation_2024"] + body["rows"]["test_2025"] == 213494
    assert body["data_source_url"].startswith("https://www.gov.br/prf/")
