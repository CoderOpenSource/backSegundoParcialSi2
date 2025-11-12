# ventas/ml/dataset.py
import pandas as pd
from django.db.models import Sum, Count

from ventas.models import Venta


def build_monthly_dataset(min_months: int = 6):
    """
    Devuelve un DataFrame con columnas, por ejemplo:

    year, month, total_mes, cantidad_ventas, mes_idx,
    total_mes_lag1, cantidad_ventas_lag1,
    total_mes_lag2, cantidad_ventas_lag2,
    target_total_mes
    """

    # 1) Agregamos por año/mes SOLO ventas pagadas
    qs = (
        Venta.objects
        .filter(estado="pagado")
        .values("fecha_venta__year", "fecha_venta__month")
        .annotate(
            total_mes=Sum("total"),
            cantidad_ventas=Count("id"),
        )
        .order_by("fecha_venta__year", "fecha_venta__month")
    )

    rows = list(qs)
    if not rows:
        return None

    # 2) Pasamos a DataFrame
    df = pd.DataFrame(rows)
    df.rename(
        columns={
            "fecha_venta__year": "year",
            "fecha_venta__month": "month",
        },
        inplace=True,
    )

    # Aseguramos orden por año/mes
    df = df.sort_values(["year", "month"]).reset_index(drop=True)

    # Índice de mes (1,2,3,...) – útil como feature temporal simple
    df["mes_idx"] = range(1, len(df) + 1)

    # 3) Lags del mes anterior (1) y hace 2 meses (2)
    df["total_mes_lag1"] = df["total_mes"].shift(1)
    df["cantidad_ventas_lag1"] = df["cantidad_ventas"].shift(1)

    df["total_mes_lag2"] = df["total_mes"].shift(2)
    df["cantidad_ventas_lag2"] = df["cantidad_ventas"].shift(2)

    # 4) Target: total del mes actual
    df["target_total_mes"] = df["total_mes"]

    # Quitamos filas sin lags (primeros meses)
    df = df.dropna().reset_index(drop=True)

    # 5) Exigimos mínimo de meses para entrenar algo decente
    if len(df) < min_months:
        return None

    return df
