#!/usr/bin/env python3
"""Check a running Rota Segura web service (page, API, bands). Standard library only.

Usage:
    python scripts/test_ui.py                         # http://localhost:9696
    python scripts/test_ui.py http://localhost:8080

For the browser-level interaction check (simulator, language switch, example
chips, priority filters, mobile layout), see the Playwright-based checks
described in the README.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE_URL = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:9696").rstrip("/")

HIGH = {
    "uf": "MG", "br": "381", "mes": 7, "dia_semana": "domingo", "hora": 6,
    "fase_dia": "Amanhecer", "condicao_metereologica": "Céu Claro",
    "tipo_pista": "Simples", "tracado": "Curva", "uso_solo": "Rural",
    "sentido_via": "Crescente",
}
LOW = {
    "uf": "SP", "br": "116", "mes": 5, "dia_semana": "quarta-feira", "hora": 14,
    "fase_dia": "Pleno dia", "condicao_metereologica": "Céu Claro",
    "tipo_pista": "Dupla", "tracado": "Reta", "uso_solo": "Urbano",
    "sentido_via": "Crescente",
}


def request(path: str, payload: dict | None = None, raw: bool = False):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read()
            return response.status, response.headers.get("Content-Type", ""), body if raw else json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read().decode("utf-8", "replace")


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  PASS  {message}")


def main() -> int:
    print(f"Testing {BASE_URL}")

    status, content_type, body = request("/", raw=True)
    html = body.decode("utf-8")
    check(status == 200 and "text/html" in content_type, "GET / returns HTML")
    check('lang="pt-BR"' in html and "Rota Segura" in html and 'id="scenario-form"' in html, "page is Portuguese with the simulator form")
    check('id="lang-en"' in html and 'id="lang-pt"' in html and "/static/i18n.js" in html and "/static/app.js" in html, "language toggle and assets are wired")
    for asset in ("/static/styles.css", "/static/i18n.js", "/static/app.js"):
        status, content_type, body = request(asset, raw=True)
        check(status == 200 and len(body) > 1000, f"GET {asset} is served ({len(body):,} bytes)")

    status, _, options = request("/ui/options")
    check(status == 200 and set(options["options"]) == {
        "uf", "br", "mes", "dia_semana", "hora", "fase_dia", "condicao_metereologica",
        "tipo_pista", "tracado", "uso_solo", "sentido_via",
    }, "GET /ui/options exposes the 11 ex-ante features")
    check(len(options["options"]["uf"]) == 27, "27 states are offered")
    check(options["threshold"] == 0.12, "shared threshold is 0.12")
    check([b["id"] for b in options["bands"]] == ["low", "moderate", "high", "very_high"], "four risk bands")
    check(len(options["phase_by_hour"]) == 24 and len(options["examples"]) == 4, "24 phase-by-hour values and 4 examples")
    valid_examples = all(
        str(value) in options["options"][field]
        for example in options["examples"]
        for field, value in example["values"].items()
    )
    check(valid_examples, "all 4 examples use valid canonical options")

    status, _, health = request("/health")
    check(status == 200 and health["status"] == "ok" and health["model"] == "xgboost", "GET /health is ok")
    check(len(health["model_sha256"]) == 64, "health exposes the model checksum")

    status, _, high = request("/predict", HIGH)
    check(status == 200 and 0 <= high["probability"] <= 1, "POST /predict returns a probability")
    check(high["priority"] is True and high["risk_band"] == "very_high", "dawn/single/rural example is high priority")
    status, _, low = request("/predict", LOW)
    check(status == 200 and low["priority"] is False and low["risk_band"] == "low", "day/dual/urban example is low risk")
    check(high["probability"] > low["probability"], "risk ordering holds")

    status, _, explained = request("/explain", HIGH)
    check(status == 200 and len(explained["factors"]) == 11, "POST /explain returns 11 grouped factors")
    import math
    log_odds = explained["base_value_log_odds"] + sum(f["contribution"] for f in explained["factors"])
    check(abs(1 / (1 + math.exp(-log_odds)) - explained["probability"]) < 1e-4, "SHAP contributions add up to the probability")
    check(explained["factors"][0]["feature"] == "tipo_pista", "road type is the top factor for the dawn example")
    check(abs(explained["vs_base_rate"] - explained["probability"] / explained["base_rate"]) < 1e-4, "base-rate comparison is consistent")

    status, _, bad = request("/predict", {**HIGH, "tipo_pista": "Inexistente"})
    check(status == 422, "unknown category returns 422")
    status, _, extra = request("/predict", {**HIGH, "mortos": 3})
    check(status == 422, "post-outcome field in the payload returns 422")

    status, _, insights = request("/ui/insights")
    check(status == 200 and len(insights["segments"]["rows"]) == 40, "GET /ui/insights exposes 40 priority segments")
    check(insights["rows"]["train_2023"] + insights["rows"]["validation_2024"] + insights["rows"]["test_2025"] == 213494, "row counts add up to 213,494")
    check(len(insights["excluded_post_outcome"]) >= 10, "insights lists the excluded post-outcome fields")
    check(abs(insights["test_metrics"]["roc_auc"] - 0.708212139796655) < 1e-9, "test ROC-AUC matches the trained model")

    status, content_type, _ = request("/docs", raw=True)
    check(status == 200 and "text/html" in content_type, "GET /docs serves the OpenAPI UI")

    print("All UI checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"  FAIL  {error}")
        sys.exit(1)
