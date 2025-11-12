# urls.py

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import CategoriaViewSet, ValoracionProductoViewSet, SubcategoriaViewSet, ProductoViewSet, StockViewSet, MovimientoInventarioViewSet, ProductoFavoritoViewSet, MarcaViewSet, Modelo3DViewSet

router = DefaultRouter()
router.register(r'categorias', CategoriaViewSet, basename='categoria')
router.register(r'subcategorias', SubcategoriaViewSet, basename='subcategoria')
router.register(r'productos', ProductoViewSet, basename='producto')
router.register(r'stock', StockViewSet, basename='stock')
router.register(r'movimientos', MovimientoInventarioViewSet, basename='movimientos')
router.register(r'favoritos', ProductoFavoritoViewSet, basename='favorito')
router.register(r'marcas', MarcaViewSet, basename='marcas')
router.register(r'modelos3d', Modelo3DViewSet, basename='modelos3d')
router.register(r'valoraciones', ValoracionProductoViewSet, basename='valoraciones')

urlpatterns = [
    path('', include(router.urls)),
]
