#!/usr/bin/env python3
"""Smoke-test a running Rota Segura service using only the standard library.

Usage:
    python scripts/test_service.py --url http://localhost:9696
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error
import urllib.request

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


def request(url: str, payload: dict | None = None, timeout: float = 30.0) -> tuple[int, dict | str]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            content_type = response.headers.get("Content-Type", "")
            return response.status, json.loads(body) if "json" in content_type else body
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  PASS  {message}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:9696", help="Base URL of the service")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    print(f"Testing {base}")

    status, page = request(f"{base}/")
    check(status == 200 and isinstance(page, str) and "Rota Segura" in page, "GET / serves the Rota Segura page")

    status, health = request(f"{base}/health")
    check(status == 200 and health.get("status") == "ok", "GET /health is ok")
    check(health.get("model") == "xgboost" and len(health.get("model_sha256", "")) == 64, "health exposes model and checksum")

    status, options = request(f"{base}/ui/options")
    check(status == 200 and len(options["options"]["uf"]) == 27, "GET /ui/options lists 27 states")
    check(len(options["phase_by_hour"]) == 24 and options["examples"], "options include phase-by-hour and examples")

    status, high = request(f"{base}/predict", EXAMPLE)
    check(status == 200 and 0 <= high["probability"] <= 1, "POST /predict returns a probability")
    check(high["priority"] is True and isinstance(high["risk_band"], str), "high-risk example is flagged as priority")

    status, low = request(f"{base}/predict", LOW_RISK)
    check(status == 200 and low["priority"] is False, "low-risk example is not flagged")
    check(high["probability"] > low["probability"], "high-risk example scores above low-risk example")

    status, explained = request(f"{base}/explain", EXAMPLE)
    check(status == 200 and len(explained["factors"]) == 11, "POST /explain returns all 11 grouped factors")
    log_odds = explained["base_value_log_odds"] + sum(f["contribution"] for f in explained["factors"])
    implied = 1 / (1 + math.exp(-log_odds))
    check(abs(implied - explained["probability"]) < 1e-4, "SHAP contributions add up to the predicted probability")
    check(explained["factors"][0]["feature"] == "tipo_pista", "top local factor is road type for the dawn example")

    status, error = request(f"{base}/predict", {**EXAMPLE, "tipo_pista": "Inexistente"})
    check(status == 422, "unknown category returns HTTP 422")

    status, explained_again = request(f"{base}/explain", LOW_RISK)
    check(status == 200 and explained_again["priority"] is False, "explain works for a non-priority record")

    print("All service checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"  FAIL  {error}")
        sys.exit(1)
