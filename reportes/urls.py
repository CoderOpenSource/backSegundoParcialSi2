# reportes/urls.py
from django.urls import path
from .views import (
    VentasPorRangoFechaView,
    ReporteInventarioMixtoView,
    ProductosLookupView,
    ProductosMasVendidosView,
    UsuariosActivosView,          # 👈 nuevo
)

urlpatterns = [
    path('ventas-por-fecha/', VentasPorRangoFechaView.as_view(), name='ventas_por_fecha'),
    path('inventario/', ReporteInventarioMixtoView.as_view(), name='inventario_mixto'),
    path('inventario/productos/', ProductosLookupView.as_view(), name='inventario_productos_lookup'),
    path('productos-mas-vendidos/', ProductosMasVendidosView.as_view(), name='productos_mas_vendidos'),
    path('usuarios-activos/', UsuariosActivosView.as_view(), name='usuarios_activos'),  # 👈 nuevo
]
