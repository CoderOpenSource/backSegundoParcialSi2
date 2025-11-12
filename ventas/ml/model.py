# ventas/ml/model.py
import os
from pathlib import Path

import numpy as np
from django.conf import settings

from .dataset import build_monthly_dataset

# scikit-learn
from sklearn.ensemble import RandomForestRegressor
import joblib  # pip install joblib


def _get_model_path() -> Path:
    """
    Ruta donde guardaremos el modelo entrenado.
    """
    base_dir = getattr(settings, "BASE_DIR", Path(__file__).resolve().parents[2])
    ml_dir = Path(base_dir) / "ventas" / "ml"
    ml_dir.mkdir(parents=True, exist_ok=True)
    return ml_dir / "ventas_rf_model.pkl"


def train_monthly_sales_model(min_months: int = 6) -> dict:
    """
    Entrena un RandomForestRegressor para predecir el total de ventas del próximo mes.
    Usa el dataset mensual (solo ventas pagadas).

    Devuelve un dict con info básica del entrenamiento.
    """
    df = build_monthly_dataset(min_months=min_months)
    if df is None:
        return {
            "ok": False,
            "reason": f"No hay suficientes meses con datos (min={min_months}).",
        }

    # Features
    feature_cols = [
        "mes_idx",
        "total_mes_lag1",
        "cantidad_ventas_lag1",
        "total_mes_lag2",
        "cantidad_ventas_lag2",
    ]
    X = df[feature_cols].values
    y = df["target_total_mes"].values

    # Entrenamos un RandomForest simple
    model = RandomForestRegressor(
        n_estimators=200,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(X, y)

    # Guardamos modelo a disco
    model_path = _get_model_path()
    joblib.dump(
        {
            "model": model,
            "feature_cols": feature_cols,
        },
        model_path,
    )

    return {
        "ok": True,
        "model_path": str(model_path),
        "n_samples": int(len(df)),
        "first_year": int(df["year"].iloc[0]),
        "first_month": int(df["month"].iloc[0]),
        "last_year": int(df["year"].iloc[-1]),
        "last_month": int(df["month"].iloc[-1]),
    }


def predict_next_month_total() -> dict:
    """
    Carga el modelo entrenado y calcula la predicción para el próximo mes.
    Usa la última fila del dataset mensual para generar las features 'siguientes'.

    Devuelve:
      {
        "ok": bool,
        "prediccion": float | None,
        "last_year": int,
        "last_month": int,
        "mes_idx_next": int,
        "raw": float | None,
      }
    """
    model_path = _get_model_path()
    if not model_path.exists():
        return {
            "ok": False,
            "reason": "Modelo no entrenado. Ejecuta el comando de entrenamiento primero.",
        }

    payload = joblib.load(model_path)
    model = payload["model"]
    feature_cols = payload["feature_cols"]

    df = build_monthly_dataset(min_months=3)  # mínimo 3 filas para tener lags
    if df is None or len(df) < 3:
        return {
            "ok": False,
            "reason": "No hay suficientes datos para generar features del próximo mes.",
        }

    last = df.iloc[-1]

    # Construimos features para *el próximo mes*
    mes_idx_next = int(last["mes_idx"] + 1)

    # lags para el próximo mes:
    # - lag1 del próximo mes = total del mes actual
    # - lag2 del próximo mes = lag1 actual
    total_mes_lag1_next = float(last["total_mes"])
    cantidad_ventas_lag1_next = float(last["cantidad_ventas"])
    total_mes_lag2_next = float(last["total_mes_lag1"])
    cantidad_ventas_lag2_next = float(last["cantidad_ventas_lag1"])

    X_next = np.array(
        [
            [
                mes_idx_next,
                total_mes_lag1_next,
                cantidad_ventas_lag1_next,
                total_mes_lag2_next,
                cantidad_ventas_lag2_next,
            ]
        ]
    )

    pred_raw = float(model.predict(X_next)[0])

    return {
        "ok": True,
        "prediccion": max(pred_raw, 0.0),
        "raw": pred_raw,
        "last_year": int(last["year"]),
        "last_month": int(last["month"]),
        "mes_idx_next": mes_idx_next,
    }
