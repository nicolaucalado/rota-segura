"""Shared helpers for the Rota Segura notebook, training script and web service.

Everything that defines the input features, their cleaning, the target, the
temporal split and the evaluation metrics lives here, so the notebook, train.py
and the prediction service always agree.
"""

from __future__ import annotations

import hashlib
import math
import shutil
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.preprocessing import OneHotEncoder

PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "data" / "raw"

# PRF open data - Acidentes agrupados por ocorrência (BAT), one zip per year.
# The official page declares the data open, with no license restrictions:
# https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-da-prf
# Page reviewed on 2026-12-26. Note the link shift described in data/README.md.
DATA_FILES = {
    2023: "datatran2023.zip",
    2024: "datatran2024.zip",
    2025: "datatran2025.zip",
}
DATA_ZIP_SHA256 = {
    2023: "b233c47d16b3980a6692472f9fe1bbab57698700fbb918d22628a5c0a382d985",
    2024: "905dac836867297b261e4edefff6cdb470809814e7e1796b3f2f57517099d165",
    2025: "52c8a631ac9d428bf845e2fa996b8c61f66b219f7014a61d292f9d95d186bb0f",
}
DATA_CSV_SHA256 = {
    2023: "2e6a9eac714524822fc3150be4d0614e27c7f14aa674520c94e5d2e4089356dd",
    2024: "7d26e6f4528c2ca2636a8fea2c5bc8755a0ff6a182d82c238a8793b016e4366d",
    2025: "bb844d45a07b5b50f5f76011e28f47e370fa6742e9211edac5510dcbe72ce4d8",
}
DOWNLOAD_URLS = {
    2023: "https://drive.google.com/uc?export=download&id=1-WO3SfNrwwZ5_l7fRTiwBKRw7mi1-HUq",
    2024: "https://drive.google.com/uc?export=download&id=14lB0vqMFkaZj8HZ44b0njYgxs9nAN8KO",
    2025: "https://drive.google.com/uc?export=download&id=1-G3MdmHBt6CprDwcW99xxC4BZ2DU5ryR",
}

SEED = 42
TARGET = "fatal_accident"
THRESHOLD = 0.12
BANDS = [
    {"id": "low", "upper": 0.06},
    {"id": "moderate", "upper": 0.10},
    {"id": "high", "upper": THRESHOLD},
    {"id": "very_high", "upper": 1.0001},
]
RAW_COLUMNS = [
    "id",
    "data_inversa",
    "dia_semana",
    "horario",
    "uf",
    "br",
    "fase_dia",
    "condicao_metereologica",
    "tipo_pista",
    "tracado_via",
    "uso_solo",
    "sentido_via",
    "classificacao_acidente",
]
FATAL_LABEL = "Com Vítimas Fatais"
KNOWN_LABELS = (FATAL_LABEL, "Com Vítimas Feridas", "Sem Vítimas")
WEEKDAYS = [
    "domingo",
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
]
FEATURES = [
    "uf",
    "br",
    "mes",
    "dia_semana",
    "hora",
    "fase_dia",
    "condicao_metereologica",
    "tipo_pista",
    "tracado",
    "uso_solo",
    "sentido_via",
]
# Columns that only exist after the accident happened (or are derived from its
# outcome) and therefore can never be model inputs.
POST_OUTCOME_COLUMNS = [
    "causa_acidente",
    "tipo_acidente",
    "classificacao_acidente",
    "pessoas",
    "mortos",
    "feridos_leves",
    "feridos_graves",
    "ilesos",
    "ignorados",
    "feridos",
    "veiculos",
]
WEATHER_KEEP = {
    "Céu Claro",
    "Nublado",
    "Chuva",
    "Sol",
    "Garoa/Chuvisco",
    "Ignorado",
    "Nevoeiro/Neblina",
}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def ensure_data(data_dir: Path = DATA_DIR) -> None:
    """Download any missing or wrong zip, always checking the pinned SHA-256."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for year, filename in DATA_FILES.items():
        path = data_dir / filename
        expected = DATA_ZIP_SHA256[year]
        if path.exists():
            if sha256_of(path) == expected:
                continue
            raise RuntimeError(
                f"{path} exists but its SHA-256 does not match the pinned value. "
                "Delete the file and run again to download a fresh copy."
            )
        print(f"Downloading {filename} ...")
        tmp = path.with_suffix(".part")
        request = urllib.request.Request(
            DOWNLOAD_URLS[year], headers={"User-Agent": "Mozilla/5.0 (rota-segura)"}
        )
        with urllib.request.urlopen(request, timeout=120) as response, open(tmp, "wb") as out:
            shutil.copyfileobj(response, out)
        actual = sha256_of(tmp)
        if actual != expected:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(
                f"Downloaded {filename} has SHA-256 {actual}, expected {expected}. "
                "The file may have changed at the source."
            )
        tmp.replace(path)


def group_tracado(value: str) -> str:
    """Collapse the hundreds of composite alignment strings into 8 useful groups."""
    text = str(value)
    for key in ("Interseção", "Rotatória", "Retorno", "Curva", "Aclive", "Declive", "Reta"):
        if key in text:
            return key
    return "Outros"


def clean_year(df: pd.DataFrame, year: int) -> pd.DataFrame:
    """Clean one year of raw PRF occurrences, keeping ex-ante features only."""
    df = df.copy()
    for col in df.columns:
        df[col] = df[col].astype("string").str.strip()

    df = df[df["classificacao_acidente"].isin(KNOWN_LABELS)].copy()
    if df.empty:
        raise ValueError(f"No usable accident rows in {year}")

    df["ano"] = year
    df[TARGET] = (df["classificacao_acidente"] == FATAL_LABEL).astype("int8")
    dates = pd.to_datetime(df["data_inversa"], format="%Y-%m-%d", errors="raise")
    if not (dates.dt.year == year).all():
        raise ValueError(f"Unexpected dates outside {year} in {year} data")
    df["mes"] = dates.dt.month.astype("int8").astype(str)
    df["hora"] = df["horario"].str.slice(0, 2).astype("int8")
    if not df["hora"].between(0, 23).all():
        raise ValueError(f"Invalid hour values in {year} data")
    df["hora"] = df["hora"].astype(str)
    df["br"] = pd.to_numeric(df["br"], errors="raise").astype("int64").astype(str)
    df["uf"] = df["uf"].str.upper()

    df["tracado"] = df["tracado_via"].map(group_tracado)
    df["condicao_metereologica"] = df["condicao_metereologica"].where(
        df["condicao_metereologica"].isin(WEATHER_KEEP), "Outros"
    )
    df["uso_solo"] = df["uso_solo"].map({"Sim": "Urbano", "Não": "Rural"})
    if df["uso_solo"].isna().any():
        raise ValueError("Unexpected uso_solo values")

    keep = ["id", "data_inversa", "ano", TARGET, *FEATURES]
    out = df[keep].copy()
    for col in ["uf", "br", "mes", "dia_semana", "hora", "fase_dia",
                "condicao_metereologica", "tipo_pista", "tracado", "uso_solo", "sentido_via"]:
        out[col] = out[col].astype(str)
    return out


def read_year(year: int, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    path = Path(data_dir) / DATA_FILES[year]
    raw = pd.read_csv(
        path,
        sep=";",
        encoding="latin-1",
        compression="zip",
        usecols=RAW_COLUMNS,
        dtype=str,
        low_memory=False,
    )
    return clean_year(raw, year)


def load_dataset(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Load, clean and stack 2023, 2024 and 2025. Downloads the zips if needed."""
    ensure_data(data_dir)
    frames = [read_year(year, data_dir) for year in DATA_FILES]
    df = pd.concat(frames, ignore_index=True)
    for col in FEATURES:
        if df[col].isna().any():
            raise ValueError(f"Missing values in feature {col}")
    return df


def train_val_test(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return (
        df[df["ano"] == 2023].reset_index(drop=True),
        df[df["ano"] == 2024].reset_index(drop=True),
        df[df["ano"] == 2025].reset_index(drop=True),
    )


def make_preprocessor() -> OneHotEncoder:
    return OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float32)


def feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    return df[FEATURES].astype(str)


def option_values(df: pd.DataFrame) -> dict[str, list[str]]:
    """Canonical values seen in 2023-2024, ready for API validation and the UI."""
    options = {
        "uf": sorted(df["uf"].unique()),
        "br": sorted(df["br"].unique(), key=lambda x: int(x)),
        "mes": [str(i) for i in range(1, 13)],
        "dia_semana": [d for d in WEEKDAYS if d in set(df["dia_semana"])],
        "hora": [str(i) for i in range(24)],
        "fase_dia": sorted(df["fase_dia"].unique()),
        "condicao_metereologica": sorted(df["condicao_metereologica"].unique()),
        "tipo_pista": sorted(df["tipo_pista"].unique()),
        "tracado": sorted(df["tracado"].unique()),
        "uso_solo": sorted(df["uso_solo"].unique()),
        "sentido_via": sorted(df["sentido_via"].unique()),
    }
    for key, values in options.items():
        if key in {"dia_semana"}:
            order = {v: i for i, v in enumerate(WEEKDAYS)}
            options[key] = sorted(values, key=lambda v: order.get(v, 99))
        elif key in {"br"}:
            options[key] = sorted(values, key=lambda x: int(x))
        elif key in {"mes", "hora"}:
            options[key] = sorted(values, key=lambda x: int(x))
    return options


def phase_by_hour(df: pd.DataFrame) -> list[str]:
    """Most frequent recorded fase_dia for each hour (used to pre-fill the UI)."""
    table = pd.crosstab(df["hora"].astype(int), df["fase_dia"])
    return [str(table.loc[h].idxmax()) for h in range(24)]


def encoded_feature_groups(encoded_names) -> list[str]:
    """Map each one-hot column name back to its original feature name."""
    groups = []
    ordered = sorted(FEATURES, key=len, reverse=True)
    for name in encoded_names:
        for feature in ordered:
            if name.startswith(feature + "_"):
                groups.append(feature)
                break
        else:
            groups.append(name)
    return groups


def band_for(probability: float, bands: list[dict]) -> str:
    for band in bands:
        if probability < band["upper"]:
            return band["id"]
    return bands[-1]["id"]


def threshold_metrics(y_true, scores, threshold: float) -> dict:
    y_true = np.asarray(y_true)
    scores = np.asarray(scores)
    flagged = scores >= threshold
    tp = int((flagged & (y_true == 1)).sum())
    fp = int((flagged & (y_true == 0)).sum())
    fn = int((~flagged & (y_true == 1)).sum())
    tn = int((~flagged & (y_true == 0)).sum())
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {
        "threshold": float(threshold),
        "flag_rate": float(flagged.mean()),
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def ranking_metrics(y_true, scores, fraction: float = 0.10) -> dict:
    """Metrics when the highest-risk `fraction` of records is reviewed."""
    y_true = np.asarray(y_true)
    scores = np.asarray(scores)
    n = max(1, int(round(len(y_true) * fraction)))
    top = np.argsort(-scores, kind="stable")[:n]
    base_rate = float(y_true.mean())
    precision = float(y_true[top].mean())
    recall = float(y_true[top].sum() / y_true.sum()) if y_true.sum() else 0.0
    return {
        "fraction": float(fraction),
        "n_reviewed": int(n),
        "precision": precision,
        "recall": recall,
        "lift": float(precision / base_rate) if base_rate else 0.0,
    }


def core_metrics(y_true, scores) -> dict:
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    y_true = np.asarray(y_true)
    scores = np.asarray(scores)
    base_rate = float(y_true.mean())
    return {
        "rows": int(len(y_true)),
        "fatal": int(y_true.sum()),
        "base_rate": base_rate,
        "roc_auc": float(roc_auc_score(y_true, scores)),
        "pr_auc": float(average_precision_score(y_true, scores)),
        "brier": float(brier_score_loss(y_true, scores)),
        "brier_base": float(base_rate * (1 - base_rate)),
    }


def calibration_table(y_true, scores, n_bins: int = 10) -> list[dict]:
    """Quantile-binned calibration table (mean prediction vs observed rate)."""
    frame = pd.DataFrame({"y": np.asarray(y_true), "s": np.asarray(scores)})
    frame["bin"] = pd.qcut(frame["s"], q=n_bins, duplicates="drop")
    table = (
        frame.groupby("bin", observed=True)
        .agg(n=("y", "size"), mean_predicted=("s", "mean"), observed=("y", "mean"))
        .reset_index(drop=True)
    )
    return [
        {
            "n": int(row.n),
            "mean_predicted": float(row.mean_predicted),
            "observed": float(row.observed),
        }
        for row in table.itertuples(index=False)
    ]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return max(0.0, center - half), min(1.0, center + half)


def full_metrics(y_true, scores, threshold: float = THRESHOLD) -> dict:
    """All numbers reported in metadata, notebook tables and the model card."""
    out = core_metrics(y_true, scores)
    out["top10"] = ranking_metrics(y_true, scores, 0.10)
    out["top15"] = ranking_metrics(y_true, scores, 0.15)
    out["top20"] = ranking_metrics(y_true, scores, 0.20)
    out["at_threshold"] = threshold_metrics(y_true, scores, threshold)
    out["calibration"] = calibration_table(y_true, scores)
    return out
