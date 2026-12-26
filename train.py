"""Train the final Rota Segura model and write model.bin + model_metadata.json.

Usage:
    uv run python train.py
    uv run python train.py --data-dir path/to/zips --out-dir path/to/output

Protocol (same as notebook.ipynb):
  * train 2023 -> validation 2024: select the model, the threshold and the
    hyperparameters; compute global feature importance and the 2024 segment panel.
  * refit the same pipeline on 2023 + 2024 -> score 2025 once as the test set.
"""

from __future__ import annotations

import argparse
import json
import pickle
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost as xgb
from sklearn.pipeline import Pipeline

import common

# Chosen on the 2024 validation year in notebook.ipynb (sections 5 and 7).
FINAL_ESTIMATORS = 400
XGB_PARAMS = {
    "objective": "binary:logistic",
    "eval_metric": "aucpr",
    "tree_method": "hist",
    "learning_rate": 0.03,
    "max_depth": 4,
    "min_child_weight": 5,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
    "n_estimators": FINAL_ESTIMATORS,
    "random_state": common.SEED,
    "n_jobs": 8,
}
VALIDATION_PARAMS = {
    "eta": XGB_PARAMS["learning_rate"],
    "max_depth": XGB_PARAMS["max_depth"],
    "min_child_weight": XGB_PARAMS["min_child_weight"],
    "subsample": XGB_PARAMS["subsample"],
    "colsample_bytree": XGB_PARAMS["colsample_bytree"],
    "reg_lambda": XGB_PARAMS["reg_lambda"],
    "objective": "binary:logistic",
    "eval_metric": "aucpr",
    "tree_method": "hist",
    "nthread": 8,
    "seed": common.SEED,
}
HISTORY_DIMENSIONS = [
    "tipo_pista",
    "fase_dia",
    "uso_solo",
    "condicao_metereologica",
    "tracado",
    "uf",
]


def build_classifier(n_estimators: int = FINAL_ESTIMATORS) -> xgb.XGBClassifier:
    params = dict(XGB_PARAMS)
    params["n_estimators"] = int(n_estimators)
    return xgb.XGBClassifier(**params)


def fit_validation_model(X_tr: pd.DataFrame, y_tr, X_va: pd.DataFrame, y_va):
    """Fit on 2023 with early stopping on 2024; returns scores and best rounds."""
    prep = common.make_preprocessor()
    Z_tr = prep.fit_transform(X_tr)
    Z_va = prep.transform(X_va)
    d_tr = xgb.DMatrix(Z_tr, label=y_tr)
    d_va = xgb.DMatrix(Z_va, label=y_va)
    booster = xgb.train(
        VALIDATION_PARAMS,
        d_tr,
        num_boost_round=2000,
        evals=[(d_va, "validation")],
        early_stopping_rounds=30,
        verbose_eval=False,
    )
    rounds = int(booster.best_iteration) + 1
    scores = booster.predict(d_va, iteration_range=(0, rounds))
    return prep, booster, rounds, Z_va, scores


def global_importance(booster, Z_va, encoded_names, rounds: int) -> list[dict]:
    """Mean absolute TreeSHAP contribution on 2024, aggregated by original feature."""
    contribs = booster.predict(
        xgb.DMatrix(Z_va), pred_contribs=True, iteration_range=(0, rounds)
    )
    groups = common.encoded_feature_groups(encoded_names)
    means = {}
    for index, feature in enumerate(groups):
        value = float(np.abs(contribs[:, index]).mean())
        means[feature] = means.get(feature, 0.0) + value
    total = sum(means.values())
    ranked = sorted(means.items(), key=lambda item: item[1], reverse=True)
    return [
        {"feature": feature, "importance": float(value / total) if total else 0.0}
        for feature, value in ranked
    ]


def history_groups(df: pd.DataFrame) -> dict[str, list[dict]]:
    groups = {}
    for dim in HISTORY_DIMENSIONS:
        table = (
            df.groupby(dim)["fatal_accident"]
            .agg(n="size", fatal="sum", rate="mean")
            .reset_index()
            .sort_values(["rate", "n"], ascending=[False, False])
        )
        groups[dim] = [
            {
                "value": str(row[dim]),
                "n": int(row["n"]),
                "fatal": int(row["fatal"]),
                "rate": float(row["rate"]),
            }
            for _, row in table.iterrows()
        ]
    return groups


def segment_panel(va: pd.DataFrame, y_va, val_scores, min_accidents: int = 40, top: int = 40) -> list[dict]:
    """2024 road segments (UF + BR) scored by the 2023 model (out-of-time)."""
    frame = va[["uf", "br"]].copy()
    frame["fatal"] = np.asarray(y_va)
    frame["score"] = np.asarray(val_scores)
    table = (
        frame.groupby(["uf", "br"])
        .agg(
            n=("fatal", "size"),
            fatal=("fatal", "sum"),
            observed_rate=("fatal", "mean"),
            pred_risk=("score", "mean"),
            expected_fatal=("score", "sum"),
        )
        .reset_index()
    )
    table = table[table["n"] >= min_accidents].copy()
    table["ci_low"], table["ci_high"] = zip(
        *[common.wilson_interval(int(f), int(n)) for f, n in zip(table["fatal"], table["n"])]
    )
    table = table.sort_values(["pred_risk", "n"], ascending=[False, False]).head(top).reset_index(drop=True)
    segments = []
    for rank, row in table.iterrows():
        segments.append(
            {
                "rank": int(rank + 1),
                "uf": str(row["uf"]),
                "br": str(row["br"]),
                "n": int(row["n"]),
                "fatal": int(row["fatal"]),
                "observed_rate": float(row["observed_rate"]),
                "ci_low": float(row["ci_low"]),
                "ci_high": float(row["ci_high"]),
                "pred_risk": float(row["pred_risk"]),
                "expected_fatal": float(row["expected_fatal"]),
            }
        )
    return segments


def train(data_dir: Path, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    common.ensure_data(data_dir)
    df = common.load_dataset(data_dir)
    tr, va, te = common.train_val_test(df)
    X_tr, y_tr = common.feature_frame(tr), tr[common.TARGET].to_numpy()
    X_va, y_va = common.feature_frame(va), va[common.TARGET].to_numpy()
    X_te, y_te = common.feature_frame(te), te[common.TARGET].to_numpy()
    dev = pd.concat([tr, va], ignore_index=True)
    X_dev, y_dev = common.feature_frame(dev), dev[common.TARGET].to_numpy()

    print(f"Train 2023: {len(tr):,} rows ({y_tr.mean():.2%} fatal)")
    print(f"Validation 2024: {len(va):,} rows ({y_va.mean():.2%} fatal)")
    print(f"Test 2025: {len(te):,} rows ({y_te.mean():.2%} fatal)")

    prep_val, booster, rounds, Z_va, val_scores = fit_validation_model(X_tr, y_tr, X_va, y_va)
    val_metrics = common.full_metrics(y_va, val_scores, common.THRESHOLD)
    encoded_names = [str(n) for n in prep_val.get_feature_names_out()]
    importance = global_importance(booster, Z_va, encoded_names, rounds)
    segments = segment_panel(va, y_va, val_scores)

    print(
        f"Validation 2024 (2023 model, {rounds} trees): "
        f"ROC-AUC {val_metrics['roc_auc']:.4f} | PR-AUC {val_metrics['pr_auc']:.4f} | "
        f"recall@top15% {val_metrics['top15']['recall']:.4f} | "
        f"at {common.THRESHOLD:.0%}: recall {val_metrics['at_threshold']['recall']:.4f}, "
        f"precision {val_metrics['at_threshold']['precision']:.4f}, "
        f"flags {val_metrics['at_threshold']['flag_rate']:.4f}"
    )

    # Final model: refit on 2023 + 2024, then score 2025 exactly once.
    final_pipeline = Pipeline(
        [
            ("prep", common.make_preprocessor()),
            ("clf", build_classifier(FINAL_ESTIMATORS)),
        ]
    )
    final_pipeline.fit(X_dev, y_dev)
    test_scores = final_pipeline.predict_proba(X_te)[:, 1]
    test_metrics = common.full_metrics(y_te, test_scores, common.THRESHOLD)
    print(
        f"Test 2025 (final model, {FINAL_ESTIMATORS} trees): "
        f"ROC-AUC {test_metrics['roc_auc']:.4f} | PR-AUC {test_metrics['pr_auc']:.4f} | "
        f"Brier {test_metrics['brier']:.4f} | "
        f"recall@top15% {test_metrics['top15']['recall']:.4f} | "
        f"at {common.THRESHOLD:.0%}: recall {test_metrics['at_threshold']['recall']:.4f}, "
        f"precision {test_metrics['at_threshold']['precision']:.4f}, "
        f"flags {test_metrics['at_threshold']['flag_rate']:.4f}"
    )

    model_path = out_dir / "model.bin"
    model_path.write_bytes(pickle.dumps(final_pipeline, protocol=pickle.HIGHEST_PROTOCOL))
    model_sha = common.sha256_of(model_path)

    options = common.option_values(dev)
    hist_groups = history_groups(dev)
    metadata = {
        "name": "Rota Segura",
        "version": "0.1.0",
        "model": "xgboost",
        "model_label": "XGBoost (gradient boosted trees)",
        "target": common.TARGET,
        "threshold": common.THRESHOLD,
        "bands": common.BANDS,
        "features": common.FEATURES,
        "excluded_post_outcome": common.POST_OUTCOME_COLUMNS,
        "options": options,
        "phase_by_hour": common.phase_by_hour(dev),
        "model_params": {k: v for k, v in XGB_PARAMS.items() if k != "n_jobs"},
        "validation_training": {
            "train_year": 2023,
            "validation_year": 2024,
            "best_iteration_trees": rounds,
            "early_stopping_rounds": 30,
            "max_rounds": 2000,
        },
        "rows": {
            "train_2023": int(len(tr)),
            "validation_2024": int(len(va)),
            "test_2025": int(len(te)),
            "final_train_2023_2024": int(len(dev)),
        },
        "fatal_rates": {
            "train_2023": float(y_tr.mean()),
            "validation_2024": float(y_va.mean()),
            "test_2025": float(y_te.mean()),
            "final_train_2023_2024": float(y_dev.mean()),
        },
        "validation_metrics": val_metrics,
        "test_metrics": test_metrics,
        "history": {
            "years": [2023, 2024],
            "rows": int(len(dev)),
            "fatal": int(y_dev.sum()),
            "fatal_rate": float(y_dev.mean()),
            "groups": hist_groups,
        },
        "segments": {
            "year": 2024,
            "scored_by_year": 2023,
            "min_accidents": 40,
            "rows": segments,
        },
        "global_importance": importance,
        "data": {
            "source": "PRF - Dados Abertos, Acidentes agrupados por ocorrencia (BAT)",
            "source_url": "https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-da-prf",
            "license_note": "PRF declares its open data free to use, reuse and redistribute without license restrictions.",
            "zips": {
                str(year): {
                    "file": common.DATA_FILES[year],
                    "sha256": common.DATA_ZIP_SHA256[year],
                    "csv_sha256": common.DATA_CSV_SHA256[year],
                }
                for year in common.DATA_FILES
            },
        },
        "model_sha256": model_sha,
        "versions": {
            "python": platform.python_version(),
            "scikit-learn": sklearn.__version__,
            "xgboost": xgb.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
    }
    metadata_path = out_dir / "model_metadata.json"
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {model_path} ({model_path.stat().st_size / 1e6:.2f} MB) and {metadata_path}")
    print("global importance:", [(d["feature"], round(d["importance"], 3)) for d in importance[:6]])
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=str(common.DATA_DIR))
    parser.add_argument("--out-dir", default=str(common.PROJECT_DIR))
    args = parser.parse_args()
    train(Path(args.data_dir), Path(args.out_dir))


if __name__ == "__main__":
    main()
