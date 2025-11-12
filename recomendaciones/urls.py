import sys
print(">>> LOADED recomendaciones.urls FROM:", __file__, file=sys.stderr)
from django.urls import path
from .views import (
    RecomendacionAprioriAPIView,
    RecomendacionesHistorialAPIView,
    ProductosSimilaresAPIView,
)


urlpatterns = [
    path('apriori/', RecomendacionAprioriAPIView.as_view(), name='recomendacion-apriori'),
    path('historial/', RecomendacionesHistorialAPIView.as_view(), name='recomendacion-historial'),
    path('similares/<int:producto_id>/', ProductosSimilaresAPIView.as_view(), name='recomendacion-similares'),
]
