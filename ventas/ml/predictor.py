# ventas/ml/predictor.py

from .model import (
    train_monthly_sales_model,
    predict_next_month_total,
)

__all__ = [
    "train_monthly_sales_model",
    "predict_next_month_total",
]
