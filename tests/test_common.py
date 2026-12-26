"""Tests for the shared feature, cleaning and metric helpers."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

import common


def test_data_zips_match_pinned_sha256():
    common.ensure_data(common.DATA_DIR)
    for year, filename in common.DATA_FILES.items():
        assert common.sha256_of(common.DATA_DIR / filename) == common.DATA_ZIP_SHA256[year]


def test_group_tracado_collapses_composite_strings():
    assert common.group_tracado("Reta") == "Reta"
    assert common.group_tracado("Curva") == "Curva"
    assert common.group_tracado("Aclive") == "Aclive"
    assert common.group_tracado("Declive") == "Declive"
    assert common.group_tracado("Interseção") == "Interseção"
    assert common.group_tracado("Rotatória") == "Rotatória"
    assert common.group_tracado("Retorno") == "Retorno"
    assert common.group_tracado("Curva - Aclive") in {"Curva", "Aclive"}
    assert common.group_tracado("Algo diferente") == "Outros"


def test_encoded_feature_groups_handles_prefix_like_names():
    names = [
        "uf_MG",
        "br_381",
        "mes_7",
        "dia_semana_domingo",
        "hora_6",
        "fase_dia_Amanhecer",
        "condicao_metereologica_Chuva",
        "tipo_pista_Simples",
        "tracado_Curva",
        "uso_solo_Rural",
        "sentido_via_Crescente",
    ]
    assert common.encoded_feature_groups(names) == common.FEATURES
    assert set(common.encoded_feature_groups(names)) == set(common.FEATURES)


def test_bands_are_monotone_and_cover_all_probabilities():
    assert common.band_for(0.0, common.BANDS) == "low"
    assert common.band_for(0.0599, common.BANDS) == "low"
    assert common.band_for(0.06, common.BANDS) == "moderate"
    assert common.band_for(0.0999, common.BANDS) == "moderate"
    assert common.band_for(0.10, common.BANDS) == "high"
    assert common.band_for(0.1199, common.BANDS) == "high"
    assert common.band_for(0.12, common.BANDS) == "very_high"
    assert common.band_for(1.0, common.BANDS) == "very_high"


def test_threshold_and_ranking_metrics():
    y = np.array([1, 0, 1, 0, 0, 1])
    scores = np.array([0.9, 0.8, 0.2, 0.1, 0.05, 0.0])
    m = common.threshold_metrics(y, scores, 0.5)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 2, 2)
    assert math.isclose(m["precision"], 0.5)
    assert math.isclose(m["recall"], 1 / 3)
    r = common.ranking_metrics(y, scores, 0.5)
    assert r["n_reviewed"] == 3
    assert math.isclose(r["precision"], 2 / 3)
    assert math.isclose(r["recall"], 2 / 3)
    assert math.isclose(r["lift"], 2 / 3 / 0.5)


def test_wilson_interval_bounds():
    low, high = common.wilson_interval(10, 20)
    assert 0 < low < 0.5 < high < 1
    assert common.wilson_interval(0, 0) == (0.0, 0.0)
    low, high = common.wilson_interval(0, 10)
    assert low == 0.0 and 0 < high < 0.5


def test_clean_year_maps_schema_and_drops_missing_outcome():
    raw = pd.DataFrame(
        [
            {
                "id": "1", "data_inversa": "2024-02-10", "dia_semana": "sábado",
                "horario": "06:45:00", "uf": "mg", "br": "381", "fase_dia": "Amanhecer",
                "condicao_metereologica": "Céu Claro", "tipo_pista": "Simples",
                "tracado_via": "Curva", "uso_solo": "Não", "sentido_via": "Crescente",
                "classificacao_acidente": "Com Vítimas Fatais",
            },
            {
                "id": "2", "data_inversa": "2024-03-11", "dia_semana": "domingo",
                "horario": "14:00:00", "uf": "SP", "br": "116", "fase_dia": "Pleno dia",
                "condicao_metereologica": "Chuva", "tipo_pista": "Dupla",
                "tracado_via": "Reta", "uso_solo": "Sim", "sentido_via": "Decrescente",
                "classificacao_acidente": "Sem Vítimas",
            },
            {
                "id": "3", "data_inversa": "2024-04-12", "dia_semana": "segunda-feira",
                "horario": "10:00:00", "uf": "MG", "br": "040", "fase_dia": "Pleno dia",
                "condicao_metereologica": "Granizo", "tipo_pista": "Simples",
                "tracado_via": "Curva - Aclive", "uso_solo": "Sim", "sentido_via": "Crescente",
                "classificacao_acidente": None,
            },
        ]
    )
    cleaned = common.clean_year(raw, 2024)
    assert len(cleaned) == 2
    first = cleaned.iloc[0]
    assert first["fatal_accident"] == 1
    assert first["mes"] == "2"
    assert first["hora"] == "6"
    assert first["br"] == "381"
    assert first["uf"] == "MG"
    assert first["uso_solo"] == "Rural"
    assert first["tracado"] == "Curva"
    assert cleaned.iloc[1]["fatal_accident"] == 0
    assert cleaned.iloc[1]["hora"] == "14"
    assert cleaned.iloc[1]["br"] == "116"
    assert "causa_acidente" not in cleaned.columns
    assert "classificacao_acidente" not in cleaned.columns
