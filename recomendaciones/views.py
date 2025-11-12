from time import perf_counter

from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from recomendaciones.utils.asociacion import obtener_sugerencias_desde_apriori
from recomendaciones.utils.historial import obtener_recomendaciones_por_historial
from recomendaciones.utils.similares import obtener_productos_similares
from productos.models import Producto
from productos.serializers import ProductoSerializer


class RecomendacionAprioriAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        productos_param = request.query_params.get('productos')
        if not productos_param:
            return Response({"error": "Debes proporcionar al menos un producto"},
                            status=status.HTTP_400_BAD_REQUEST)

        productos_lista = [n.strip() for n in productos_param.split(',') if n.strip()]
        if not productos_lista:
            return Response({"error": "Lista vacía"}, status=status.HTTP_400_BAD_REQUEST)

        nombres_sugeridos = obtener_sugerencias_desde_apriori(productos_lista)

        productos = Producto.objects.filter(nombre__in=nombres_sugeridos, estado=True)
        serializer = ProductoSerializer(productos, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class RecomendacionesHistorialAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        recomendaciones = obtener_recomendaciones_por_historial(request.user)
        serializer = ProductoSerializer(recomendaciones, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class ProductosSimilaresAPIView(APIView):
    """
    GET /recomendaciones/similares/<producto_id>/
    Devuelve SIEMPRE hasta 5 productos similares al objetivo.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, producto_id: int):
        t0 = perf_counter()
        print("\n[SIMILARES][IN] ===============================")
        print(f"[SIMILARES] user={getattr(request.user, 'id', None)} {getattr(request.user, 'username', '')}")
        print(f"[SIMILARES] producto_id={producto_id}")

        # ✅ fijo a 5
        top_n = 5
        print(f"[SIMILARES] top_n(used)={top_n}")

        # Producto objetivo (sin filtros estrictos para mensajes claros)
        producto_obj = (Producto.objects
                        .select_related('subcategoria__categoria', 'marca', 'stock')
                        .filter(id=producto_id)
                        .first())
        if not producto_obj:
            print(f"[SIMILARES][404] Producto {producto_id} no existe")
            return Response({"error": f"Producto {producto_id} no existe."},
                            status=status.HTTP_404_NOT_FOUND)

        if not producto_obj.estado:
            return Response({"error": f"Producto {producto_id} está inactivo."},
                            status=status.HTTP_400_BAD_REQUEST)

        has_stock = hasattr(producto_obj, 'stock') and getattr(producto_obj.stock, 'cantidad_actual', 0) > 0
        if not has_stock:
            return Response({"error": f"Producto {producto_id} sin stock; no se pueden calcular similares."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            print("[SIMILARES] llamando obtener_productos_similares(...)")
            similares = obtener_productos_similares(producto_objetivo=producto_obj, top_n=top_n)
            print(f"[SIMILARES] similares len={len(similares)} -> ids={[p.id for p in similares]}")
        except Exception as e:
            print(f"[SIMILARES][ERR] {e}")
            return Response({"error": f"Ocurrió un error: {e}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        serializer = ProductoSerializer(similares, many=True, context={'request': request})
        print(f"[SIMILARES][OK] serialized={len(serializer.data)} items")
        return Response(serializer.data, status=status.HTTP_200_OK)
