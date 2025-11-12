# ventas/views.py
from decimal import Decimal
from datetime import datetime, timedelta
from datetime import timedelta
from django.db.models import Sum, Count
from django.utils import timezone
from django.db.models import Avg
from django.db.models.functions import TruncMonth
from productos.models import Producto
from productos.serializers import ProductoSerializer
from django.db import models, transaction
from django.utils import timezone
from django.utils.timezone import make_aware
from dateutil.relativedelta import relativedelta

from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

from ventas.pagination import CustomPagination
from usuarios.utils.bitacora_utils import registrar_bitacora
from ventas.utils.notificaciones import enviar_notificacion_campaña_activa

from .models import (
    TipoPago, Carrito, ItemCarrito, Venta, Factura,
    CampañaDescuento, Descuento, Cupon, Segmento, UserCupon  # 👈 incluye UserCupon
)
from .serializers import (
    TipoPagoSerializer, CarritoSerializer, ItemCarritoSerializer,
    VentaSerializer, CarritoConItemsSerializer, FacturaSerializer,
    CampañaDescuentoSerializer, DescuentoSerializer, CuponSerializer,
    SegmentoSerializer,
    UserCuponSerializer, CanjearCuponSerializer   # 👈 nuevos
)

# en VentaViewSet
from ventas.ml.model import train_monthly_sales_model
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser
# Services de cupones
from .services import (
    validar_cupon_para_usuario,
    calcular_descuento_sobre_subtotal,
    CuponError,
)
# ventas/views.py
from ventas.ml.predictor import predict_next_month_total



# ========================= Tipos de Pago =========================
class TipoPagoViewSet(viewsets.ModelViewSet):
    queryset = TipoPago.objects.all()
    serializer_class = TipoPagoSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        tipo = serializer.save()
        registrar_bitacora(self.request, 'Creó un tipo de pago', modulo='Pagos', objeto_afectado=tipo.nombre)

    def perform_update(self, serializer):
        tipo = serializer.save()
        registrar_bitacora(self.request, 'Actualizó un tipo de pago', modulo='Pagos', objeto_afectado=tipo.nombre)

    def perform_destroy(self, instance):
        registrar_bitacora(self.request, 'Eliminó un tipo de pago', modulo='Pagos', objeto_afectado=instance.nombre)
        instance.delete()


# ========================= Carrito =========================
class CarritoViewSet(viewsets.ModelViewSet):
    serializer_class = CarritoSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return (Carrito.objects
                .filter(usuario=self.request.user)
                .select_related('usuario', 'cupon')
                .prefetch_related('items__producto'))

    def perform_create(self, serializer):
        carrito = serializer.save()
        registrar_bitacora(self.request, 'Creó un carrito', modulo='Carrito', referencia_id=str(carrito.id))

    def perform_update(self, serializer):
        carrito = serializer.save()
        registrar_bitacora(self.request, 'Actualizó un carrito', modulo='Carrito', referencia_id=str(carrito.id))

    def perform_destroy(self, instance):
        registrar_bitacora(self.request, 'Eliminó un carrito', modulo='Carrito', referencia_id=str(instance.id))
        instance.delete()

    @action(detail=False, methods=['get'], url_path='activo')
    def obtener_carrito_activo(self, request):
        carrito = (Carrito.objects
                   .select_related('usuario', 'cupon')
                   .prefetch_related('items__producto')
                   .filter(usuario=request.user, estado='activo')
                   .first())
        if carrito:
            serializer = self.get_serializer(carrito)
            return Response(serializer.data)
        return Response({'detalle': 'No hay carrito activo'}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=False, methods=['get'], url_path='total-items')
    def contar_items_carrito(self, request):
        user = request.user
        carrito = (Carrito.objects
                   .filter(usuario=user, estado='activo')
                   .prefetch_related('items')
                   .first())
        if not carrito:
            return Response({'total_items': 0, 'total_cantidad': 0})

        total_items = carrito.items.count()
        total_cantidad = sum(item.cantidad for item in carrito.items.all())

        return Response({
            'total_items': total_items,
            'total_cantidad': total_cantidad
        })

    @action(detail=False, methods=['get'], url_path='todos', permission_classes=[permissions.IsAuthenticated])
    def obtener_todos_los_carritos(self, request):
        carritos = (Carrito.objects
                    .prefetch_related('items__producto')
                    .select_related('usuario', 'cupon')
                    .all()
                    .order_by('-fecha_actualizacion'))
        serializer = CarritoConItemsSerializer(carritos, many=True)
        return Response(serializer.data)

    # =============== CUPONES: aplicar y remover en el mismo ViewSet ===============
    @action(detail=False, methods=['post'], url_path='aplicar-cupon')
    @transaction.atomic
    def aplicar_cupon(self, request):
        codigo = (request.data.get('codigo') or '').strip().upper()
        user = request.user

        # 🔒 Lock del carrito
        carrito = (Carrito.objects
                   .select_for_update()
                   .filter(usuario=user, estado='activo')
                   .first())
        if not carrito:
            return Response({'detalle': 'No hay carrito activo.'}, status=status.HTTP_400_BAD_REQUEST)

        if not carrito.items.exists():
            return Response({'detalle': 'El carrito está vacío.'}, status=status.HTTP_400_BAD_REQUEST)

        subtotal = Decimal(str(carrito.total_estimado or '0'))

        # Buscar cupón
        try:
            cupon = Cupon.objects.get(codigo=codigo)
        except Cupon.DoesNotExist:
            return Response({'detalle': 'Cupón inválido.'}, status=status.HTTP_400_BAD_REQUEST)

        # Validaciones de negocio (vigencia / segmentos / allowlist / límites)
        try:
            validar_cupon_para_usuario(cupon, user)
        except CuponError as e:
            return Response({'detalle': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        # Si requiere canje: debe existir un UserCupon disponible para ESTE usuario
        if cupon.requiere_canje:
            uc = (UserCupon.objects
                  .select_for_update()
                  .filter(usuario=user, cupon=cupon, estado='disponible')
                  .first())
            if not uc:
                return Response(
                    {'detalle': 'Debes canjear este cupón antes de aplicarlo.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Mínimo de compra con el subtotal real del carrito
        if cupon.minimo_compra and subtotal < cupon.minimo_compra:
            return Response(
                {'detalle': f'Mínimo de compra: {cupon.minimo_compra}'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Calcular descuento y guardar en carrito
        descuento = calcular_descuento_sobre_subtotal(cupon, subtotal)

        carrito.cupon = cupon
        carrito.descuento_aplicado = descuento
        carrito.save(update_fields=['cupon', 'descuento_aplicado', 'fecha_actualizacion'])

        total = subtotal - descuento
        if total < 0:
            total = Decimal('0.00')

        return Response({
            'codigo': cupon.codigo,
            'tipo': cupon.tipo,
            'valor': str(cupon.valor or 0),
            'subtotal': str(subtotal),
            'descuento': str(descuento),
            'total': str(total),
            'requiere_canje': cupon.requiere_canje,
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=['delete'], url_path='remover-cupon')
    @transaction.atomic
    def remover_cupon(self, request):
        user = request.user
        carrito = (Carrito.objects
                   .select_for_update()
                   .filter(usuario=user, estado='activo')
                   .first())
        if not carrito:
            return Response({'detalle': 'No hay carrito activo.'}, status=status.HTTP_400_BAD_REQUEST)

        carrito.cupon = None
        carrito.descuento_aplicado = Decimal('0.00')
        carrito.save(update_fields=['cupon', 'descuento_aplicado', 'fecha_actualizacion'])

        subtotal = Decimal(str(carrito.total_estimado))

        registrar_bitacora(request, 'Removió cupón del carrito', modulo='Carrito', referencia_id=str(carrito.id))

        return Response({
            'detalle': 'Cupón removido',
            'subtotal': str(subtotal),
            'total': str(subtotal),
        }, status=status.HTTP_200_OK)


# ========================= Ítems de Carrito =========================
class ItemCarritoViewSet(viewsets.ModelViewSet):
    serializer_class = ItemCarritoSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return (ItemCarrito.objects
                .filter(carrito__usuario=user, carrito__estado='activo')
                .select_related('carrito', 'producto'))

    def perform_create(self, serializer):
        item = serializer.save()
        registrar_bitacora(
            self.request,
            'Agregó un producto al carrito',
            modulo='Carrito',
            referencia_id=str(item.carrito.id)
        )

    def perform_update(self, serializer):
        item = serializer.save()
        registrar_bitacora(
            self.request,
            'Actualizó un ítem del carrito',
            modulo='Carrito',
            referencia_id=str(item.carrito.id)
        )

    def perform_destroy(self, instance):
        carrito = instance.carrito
        precio_unitario = instance.producto.get_precio_con_descuento()
        cantidad = instance.cantidad

        carrito.total_estimado -= Decimal(str(precio_unitario)) * cantidad
        instance.delete()

        if not carrito.items.exists():
            carrito.total_estimado = Decimal('0.00')

        carrito.save()

        registrar_bitacora(
            self.request,
            'Eliminó un ítem del carrito',
            modulo='Carrito',
            referencia_id=str(carrito.id)
        )
# ========================= Ventas =========================
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db import transaction
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta

from ventas.pagination import CustomPagination
from usuarios.utils.bitacora_utils import registrar_bitacora
from .models import Venta
from .serializers import VentaSerializer
from notificaciones.utils.fmc import send_push_to_user
import logging
logger = logging.getLogger(__name__)


class VentaViewSet(viewsets.ModelViewSet):
    serializer_class = VentaSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = CustomPagination

    ESTADOS_PAGO_VALIDOS = {'pendiente', 'pagado', 'fallido'}
    TRANSICIONES_PAGO = {
        'pendiente': {'pagado', 'fallido'},
        'pagado': set(),
        'fallido': set(),
    }

    ESTADOS_ENVIO_VALIDOS = {'preparando', 'enviado', 'entregado', 'devuelto', 'cancelado'}
    TRANSICIONES_ENVIO = {
        'preparando': {'enviado', 'cancelado'},
        'enviado': {'entregado', 'devuelto'},
        'entregado': set(),
        'devuelto': set(),
        'cancelado': set(),
    }

    def get_queryset(self):
        qs = (
            Venta.objects
            .select_related('usuario', 'tipo_pago')
            .prefetch_related('detalles__producto')
            .order_by('-fecha_venta')
        )

        u = self.request.user
        if not (u.is_staff or u.is_superuser or u.has_perm('ventas.change_venta')):
            qs = qs.filter(usuario=u)

        # -------- Filtros de fecha --------
        filtro = self.request.query_params.get('filtro')
        desde = self.request.query_params.get('desde')
        hasta = self.request.query_params.get('hasta')

        hoy = timezone.now()

        if filtro == 'hoy':
            # forzamos hora local de La Paz
            hoy_local = timezone.localtime(timezone.now())
            inicio = hoy_local.replace(hour=0, minute=0, second=0, microsecond=0)
            fin = hoy_local.replace(hour=23, minute=59, second=59, microsecond=999999)
            qs = qs.filter(fecha_venta__range=(inicio, fin))

        elif filtro == 'ayer':
            ayer = hoy - timedelta(days=1)
            inicio = ayer.replace(hour=0, minute=0, second=0, microsecond=0)
            fin = ayer.replace(hour=23, minute=59, second=59, microsecond=999999)
            qs = qs.filter(fecha_venta__range=(inicio, fin))

        elif filtro == 'mes':
            inicio_mes = hoy.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            fin_mes = (inicio_mes + relativedelta(months=1)) - timedelta(microseconds=1)
            qs = qs.filter(fecha_venta__range=(inicio_mes, fin_mes))

        # 👇 aquí soportamos solo desde, solo hasta o ambos
        elif desde or hasta:
            try:
                if desde:
                    desde_date = datetime.strptime(desde, "%Y-%m-%d")
                if hasta:
                    hasta_date = datetime.strptime(hasta, "%Y-%m-%d")

                # si solo viene desde, usamos ese mismo día como hasta
                if desde and not hasta:
                    hasta_date = desde_date
                # si solo viene hasta, usamos ese mismo día como desde
                if hasta and not desde:
                    desde_date = hasta_date

                inicio = timezone.make_aware(
                    desde_date.replace(hour=0, minute=0, second=0, microsecond=0)
                )
                fin = timezone.make_aware(
                    hasta_date.replace(hour=23, minute=59, second=59, microsecond=999999)
                )
                qs = qs.filter(fecha_venta__range=(inicio, fin))
            except ValueError:
                pass

        # -------- Filtros básicos extra --------
        estado = (self.request.query_params.get('estado') or '').lower()
        if estado in self.ESTADOS_PAGO_VALIDOS:
            qs = qs.filter(estado=estado)

        fulfillment = (self.request.query_params.get('fulfillment') or '').lower()
        if fulfillment in self.ESTADOS_ENVIO_VALIDOS:
            qs = qs.filter(fulfillment_status=fulfillment)

        tipo_pago_id = self.request.query_params.get('tipo_pago')
        if tipo_pago_id and tipo_pago_id.isdigit():
            qs = qs.filter(tipo_pago_id=int(tipo_pago_id))

        cliente = (self.request.query_params.get('cliente') or '').strip()
        if cliente:
            qs = qs.filter(
                models.Q(usuario__username__icontains=cliente) |
                models.Q(usuario__first_name__icontains=cliente) |
                models.Q(usuario__last_name__icontains=cliente) |
                models.Q(usuario__ci__icontains=cliente)
            )

        total_min = self.request.query_params.get('total_min')
        if total_min:
            try:
                qs = qs.filter(total__gte=Decimal(total_min))
            except Exception:
                pass

        total_max = self.request.query_params.get('total_max')
        if total_max:
            try:
                qs = qs.filter(total__lte=Decimal(total_max))
            except Exception:
                pass

        return qs

    # ===== Bitácoras CRUD =====
    def perform_create(self, serializer):
        venta = serializer.save()
        registrar_bitacora(self.request, 'Confirmó una venta', modulo='Ventas', referencia_id=str(venta.id))

    def perform_update(self, serializer):
        venta = serializer.save()
        registrar_bitacora(self.request, 'Actualizó una venta', modulo='Ventas', referencia_id=str(venta.id))

    def perform_destroy(self, instance):
        registrar_bitacora(self.request, 'Eliminó una venta', modulo='Ventas', referencia_id=str(instance.id))
        instance.delete()

    @action(
        detail=False,
        methods=['get'],
        url_path='resumen-dashboard',
    )
    def resumen_dashboard(self, request):
        """
        Devuelve KPIs para el dashboard admin:
        - ventas_hoy
        - ventas_mes
        - ticket_promedio (solo hoy)
        - cantidad_ventas_hoy
        - cantidad_ventas_mes
        """
        ahora_local = timezone.localtime(timezone.now())

        # Hoy (La Paz)
        inicio_hoy = ahora_local.replace(hour=0, minute=0, second=0, microsecond=0)
        fin_hoy = ahora_local.replace(hour=23, minute=59, second=59, microsecond=999999)

        qs_hoy = Venta.objects.filter(
            fecha_venta__range=(inicio_hoy, fin_hoy),
            estado='pagado',  # solo pagadas
        )

        # Mes actual
        inicio_mes = ahora_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        fin_mes = (inicio_mes + relativedelta(months=1)) - timedelta(microseconds=1)

        qs_mes = Venta.objects.filter(
            fecha_venta__range=(inicio_mes, fin_mes),
            estado='pagado',
        )

        ventas_hoy = qs_hoy.aggregate(total=models.Sum('total'))['total'] or Decimal('0.00')
        ventas_mes = qs_mes.aggregate(total=models.Sum('total'))['total'] or Decimal('0.00')
        ticket_promedio = qs_hoy.aggregate(prom=models.Avg('total'))['prom'] or Decimal('0.00')

        return Response(
            {
                'ventas_hoy': str(ventas_hoy),
                'ventas_mes': str(ventas_mes),
                'ticket_promedio': str(ticket_promedio),
                'cantidad_ventas_hoy': qs_hoy.count(),
                'cantidad_ventas_mes': qs_mes.count(),
            },
            status=status.HTTP_200_OK,
        )

    @action(
        detail=False,
        methods=['get'],
        url_path='hoy',
    )
    def ventas_hoy(self, request):
        """
        Lista paginada de ventas de HOY (hora local) + comparativa vs AYER.
        """
        ahora_local = timezone.localtime(timezone.now())
        inicio = ahora_local.replace(hour=0, minute=0, second=0, microsecond=0)
        fin = ahora_local.replace(hour=23, minute=59, second=59, microsecond=999999)

        base_qs = self.get_queryset()

        # QS hoy
        qs_hoy = base_qs.filter(fecha_venta__range=(inicio, fin))

        # QS ayer (mismo rango, -1 día)
        inicio_ayer = inicio - timedelta(days=1)
        fin_ayer = fin - timedelta(days=1)
        qs_ayer = base_qs.filter(fecha_venta__range=(inicio_ayer, fin_ayer))

        # Stats hoy / ayer
        hoy_stats = qs_hoy.aggregate(
            total=Sum("total"),
            cantidad=Count("id"),
        )
        ayer_stats = qs_ayer.aggregate(
            total=Sum("total"),
            cantidad=Count("id"),
        )

        total_hoy = hoy_stats["total"] or 0
        total_ayer = ayer_stats["total"] or 0
        cant_hoy = hoy_stats["cantidad"] or 0
        cant_ayer = ayer_stats["cantidad"] or 0

        diff_total_abs = total_hoy - total_ayer
        diff_total_pct = (
            float(diff_total_abs) / float(total_ayer) * 100
            if total_ayer > 0
            else None
        )

        comparativa = {
            "total_hoy": total_hoy,
            "total_ayer": total_ayer,
            "cantidad_hoy": cant_hoy,
            "cantidad_ayer": cant_ayer,
            "diff_total_abs": diff_total_abs,
            "diff_total_pct": diff_total_pct,
        }

        page = self.paginate_queryset(qs_hoy)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            resp = self.get_paginated_response(serializer.data)
            resp.data["comparativa"] = comparativa
            return resp

        serializer = self.get_serializer(qs_hoy, many=True)
        return Response({"results": serializer.data, "comparativa": comparativa})

    @action(detail=False, methods=["get"], url_path="mes")
    def mes(self, request, *args, **kwargs):
        """
        GET /ventas/mes/?page=&page_size=
        Devuelve solo las ventas del MES actual (paginadas)
        + comparativa vs MES ANTERIOR.
        """
        today = timezone.localdate()
        first_day = today.replace(day=1)

        # mes actual
        qs_mes = self.get_queryset().filter(
            fecha_venta__date__gte=first_day,
            fecha_venta__date__lte=today,
        ).order_by("-fecha_venta", "-id")
        print("qs_mes_count", qs_mes.count())

        # mes anterior
        last_day_prev_month = first_day - timedelta(days=1)
        first_day_prev_month = last_day_prev_month.replace(day=1)

        qs_prev_mes = self.get_queryset().filter(
            fecha_venta__date__gte=first_day_prev_month,
            fecha_venta__date__lte=last_day_prev_month,
        )
        print("qs_mes_count", qs_prev_mes.count())


        mes_stats = qs_mes.aggregate(total=Sum("total"), cantidad=Count("id"))
        prev_stats = qs_prev_mes.aggregate(total=Sum("total"), cantidad=Count("id"))

        total_mes = mes_stats["total"] or 0
        total_prev = prev_stats["total"] or 0
        cant_mes = mes_stats["cantidad"] or 0
        cant_prev = prev_stats["cantidad"] or 0

        diff_total_abs = total_mes - total_prev
        diff_total_pct = (
            float(diff_total_abs) / float(total_prev) * 100
            if total_prev > 0
            else None
        )

        comparativa = {
            "total_mes": total_mes,
            "total_mes_anterior": total_prev,
            "cantidad_mes": cant_mes,
            "cantidad_mes_anterior": cant_prev,
            "diff_total_abs": diff_total_abs,
            "diff_total_pct": diff_total_pct,
        }

        page = self.paginate_queryset(qs_mes)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            resp = self.get_paginated_response(serializer.data)
            resp.data["comparativa"] = comparativa
            return resp

        serializer = self.get_serializer(qs_mes, many=True)
        return Response({"results": serializer.data, "comparativa": comparativa})

    @action(
        detail=False,
        methods=['get'],
        url_path='todas',
        permission_classes=[permissions.IsAuthenticated],
    )
    def todas_las_ventas(self, request):
        qs = (
            Venta.objects
            .select_related('usuario', 'tipo_pago')
            .prefetch_related('detalles__producto')
            .order_by('-fecha_venta')
        )

        nombre = (request.query_params.get('nombre') or "").strip()
        desde = request.query_params.get('desde')  # "YYYY-MM-DD"
        hasta = request.query_params.get('hasta')  # "YYYY-MM-DD"

        # filtro por cliente (nombre / apellido / email)
        if nombre:
            qs = qs.filter(
                Q(usuario__first_name__icontains=nombre) |
                Q(usuario__last_name__icontains=nombre) |
                Q(usuario__email__icontains=nombre)
            )

        # rango de fechas
        if desde:
            qs = qs.filter(fecha_venta__date__gte=desde)
        if hasta:
            qs = qs.filter(fecha_venta__date__lte=hasta)

        # si NO se mandó rango, por defecto solo ventas de HOY
        if not desde and not hasta:
            hoy = timezone.localdate()
            qs = qs.filter(fecha_venta__date=hoy)

        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    # ===== Helper de respuesta consistente =====
    def _resp_venta(self, venta, code=status.HTTP_200_OK):
        return Response(self.get_serializer(venta).data, status=code)

    # ================== ENDPOINTS CUSTOM ==================

    # ---- Pago ----
    @action(detail=True, methods=['post'], url_path='actualizar-pago',
            permission_classes=[permissions.IsAdminUser])
    @transaction.atomic
    def actualizar_pago(self, request, pk=None):
        venta = get_object_or_404(Venta.objects.select_related('usuario'), pk=pk)

        nuevo = (request.data.get('estado') or '').strip().lower()
        referencia = request.data.get('referencia_pago')

        if nuevo not in self.ESTADOS_PAGO_VALIDOS:
            return Response(
                {'detalle': f"Estado inválido. Usa: {', '.join(sorted(self.ESTADOS_PAGO_VALIDOS))}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        actual = venta.estado
        if nuevo != actual and nuevo not in self.TRANSICIONES_PAGO.get(actual, set()):
            return Response(
                {'detalle': f"Transición de pago no permitida: {actual} -> {nuevo}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        venta.estado = nuevo
        if referencia is not None:
            venta.referencia_pago = (referencia or '').strip() or None

        venta.save(update_fields=['estado', 'referencia_pago'])

        registrar_bitacora(request, f'Actualizó estado de pago {actual} -> {nuevo}',
                           modulo='Ventas', referencia_id=str(venta.id))
        return self._resp_venta(venta)

    # ---- Envío / Fulfillment ----
    @action(detail=True, methods=['post'], url_path='actualizar-envio',
            permission_classes=[permissions.IsAdminUser])
    @transaction.atomic
    def actualizar_envio(self, request, pk=None):
        """
        Cambia fulfillment_status (preparando|enviado|entregado|devuelto|cancelado)
        Setea fechas automáticas:
          - a 'enviado' => envio_fecha_envio (si no existía)
          - a 'entregado' => envio_fecha_entrega (siempre)
        Acepta opcionales: envio_courier, envio_tracking
        """
        venta = get_object_or_404(Venta.objects.select_related('usuario'), pk=pk)

        nuevo = (request.data.get('fulfillment_status') or '').strip().lower()
        if nuevo not in self.ESTADOS_ENVIO_VALIDOS:
            return Response(
                {'detalle': f"Estado inválido. Usa: {', '.join(sorted(self.ESTADOS_ENVIO_VALIDOS))}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        actual = venta.fulfillment_status
        if nuevo != actual and nuevo not in self.TRANSICIONES_ENVIO.get(actual, set()):
            return Response(
                {'detalle': f"Transición de envío no permitida: {actual} -> {nuevo}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        # opcionales
        if 'envio_courier' in request.data:
            venta.envio_courier = (request.data.get('envio_courier') or '').strip() or None
        if 'envio_tracking' in request.data:
            venta.envio_tracking = (request.data.get('envio_tracking') or '').strip() or None

        # timestamps automáticos
        now = timezone.now()
        if nuevo == 'enviado' and not venta.envio_fecha_envio:
            venta.envio_fecha_envio = now
        if nuevo == 'entregado':
            venta.envio_fecha_entrega = now

        venta.fulfillment_status = nuevo
        venta.save(update_fields=[
            'fulfillment_status', 'envio_courier', 'envio_tracking',
            'envio_fecha_envio', 'envio_fecha_entrega'
        ])

        # Push al dueño de la venta (y registro en BD)
        try:
            payload = {
                "venta_id": str(venta.id),
                "status": nuevo,
                "tracking": venta.envio_tracking or "",
                "courier": venta.envio_courier or "",
            }
            if nuevo == 'enviado':
                send_push_to_user(
                    venta.usuario,
                    "¡Tu pedido fue enviado!",
                    f"Pedido #{venta.id} ya está en camino{f' por {venta.envio_courier}' if venta.envio_courier else ''}.",
                    data=payload, save_db=True
                )
            elif nuevo == 'entregado':
                send_push_to_user(
                    venta.usuario,
                    "Pedido entregado",
                    f"¡Gracias! Confirmamos la entrega del pedido #{venta.id}.",
                    data=payload, save_db=True
                )
            elif nuevo == 'devuelto':
                send_push_to_user(
                    venta.usuario,
                    "Pedido devuelto",
                    f"El pedido #{venta.id} fue marcado como devuelto.",
                    data=payload, save_db=True
                )
            elif nuevo == 'cancelado':
                send_push_to_user(
                    venta.usuario,
                    "Pedido cancelado",
                    f"El pedido #{venta.id} fue cancelado.",
                    data=payload, save_db=True
                )
        except Exception as e:
            # No bloquees el flujo por fallos de FCM, pero deja evidencia en logs
            logger.exception("Error enviando push FCM para venta %s (nuevo estado=%s): %s", venta.id, nuevo, e)
            pass

        registrar_bitacora(request, f'Actualizó fulfillment {actual} -> {nuevo}',
                           modulo='Logística', referencia_id=str(venta.id))
        return self._resp_venta(venta)

    @action(
        detail=False,
        methods=['get'],
        url_path='prediccion-mes-siguiente',
        permission_classes=[permissions.IsAuthenticated],  # o IsAdminUser si quieres solo admin
    )
    def prediccion_mes_siguiente(self, request):
        """
        GET /ventas/prediccion-mes-siguiente/

        Devuelve:
        {
          "ok": true|false,
          "prediccion": 12345.67,
          "last_year": 2025,
          "last_month": 11,
          "mes_idx_next": 12,
          "detail": "..." (opcional)
        }
        """
        try:
            result = predict_next_month_total()
        except Exception as e:
            logger.exception("Error calculando predicción de ventas mensuales: %s", e)
            return Response(
                {
                    "ok": False,
                    "detail": "Error interno al calcular la predicción.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Si el predictor devuelve None o ok=False => no hay suficientes datos
        if not result or not result.get("ok", False):
            return Response(
                {
                    "ok": False,
                    "detail": result.get("detail", "No hay suficientes datos históricos para predecir.")
                    if isinstance(result, dict) else
                    "No hay suficientes datos históricos para predecir.",
                },
                status=status.HTTP_200_OK,
            )

        # Todo OK: devolvemos tal cual
        return Response(result, status=status.HTTP_200_OK)



    @action(detail=False, methods=["post"], url_path="ia/entrenar", permission_classes=[IsAdminUser])
    def entrenar_ia(self, request):
        info = train_monthly_sales_model(min_months=6)
        return Response(info)

    from django.db.models.functions import TruncMonth
    from django.db.models import Sum, Count, Avg
    from dateutil.relativedelta import relativedelta

    from django.db.models import Sum, Count, Avg
    from django.db.models.functions import TruncMonth
    from dateutil.relativedelta import relativedelta
    from rest_framework.decorators import action
    from rest_framework.response import Response
    from rest_framework import status

    @action(detail=False, methods=["get"], url_path="serie-mensual")
    def serie_mensual(self, request):
        """
        GET /ventas/serie-mensual/?meses=12
        Devuelve últimos N meses (incluyendo el actual),
        aunque algún mes tenga 0 ventas.
        """
        try:
            meses = int(request.query_params.get("meses", 12))
        except ValueError:
            meses = 12

        hoy = timezone.localdate()
        inicio = (hoy.replace(day=1) - relativedelta(months=meses - 1))

        qs = (
            self.get_queryset()
            .filter(
                fecha_venta__date__gte=inicio,
                fecha_venta__date__lte=hoy,
                estado="pagado",
            )
        )

        agregados = (
            qs.annotate(m=TruncMonth("fecha_venta"))
            .values("m")
            .annotate(
                total_sum=Sum("total"),  # 👈 renombramos
                cantidad=Count("id"),
                ticket_promedio=Avg("total"),  # 👈 promedio del campo total
            )
            .order_by("m")
        )

        # Pasamos a dict (año, mes) -> data
        map_agregados = {
            (d["m"].year, d["m"].month): d
            for d in agregados
        }

        # Recorremos mes por mes desde inicio hasta hoy
        cursor = inicio
        payload = []
        for _ in range(meses):
            year = cursor.year
            month = cursor.month
            key = (year, month)
            d = map_agregados.get(key)

            total = float(d["total_sum"]) if d and d["total_sum"] is not None else 0.0
            cant = d["cantidad"] if d else 0
            ticket = float(d["ticket_promedio"]) if d and d["ticket_promedio"] is not None else 0.0

            payload.append({
                "year": year,
                "month": month,
                "label": f"{year}-{month:02d}",
                "total": total,
                "cantidad": cant,
                "ticket_promedio": ticket,
            })

            cursor = (cursor + relativedelta(months=1))

        return Response(payload, status=status.HTTP_200_OK)


# ========================= Descuentos / Campañas =========================
class CampañaDescuentoViewSet(viewsets.ModelViewSet):
    queryset = CampañaDescuento.objects.all().order_by('-fecha_inicio')
    serializer_class = CampañaDescuentoSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def perform_create(self, serializer):
        campaña = serializer.save()
        registrar_bitacora(
            self.request,
            accion='Creó una campaña de descuentos',
            modulo='Descuentos',
            objeto_afectado=campaña.nombre
        )


    def perform_update(self, serializer):
        campaña = serializer.save()
        registrar_bitacora(
            self.request,
            accion='Actualizó una campaña de descuentos',
            modulo='Descuentos',
            objeto_afectado=campaña.nombre
        )

    def perform_destroy(self, instance):
        registrar_bitacora(
            self.request,
            accion='Eliminó una campaña de descuentos',
            modulo='Descuentos',
            objeto_afectado=instance.nombre
        )
        instance.delete()

 # ================== NUEVO ENDPOINT: /api/campanas/{id}/ofertas/ ==================
    @action(
                detail=True,
                methods=["get"],
                url_path="ofertas",
                permission_classes=[permissions.AllowAny],  # público para el storefront
            )
    def ofertas(self, request, pk=None):
        """
        Devuelve los productos con Descuento asociados a esta campaña,
        sólo si la campaña está activa y vigente.
        """
        campaña = self.get_object()
        now = timezone.now()

        qs = (
            Producto.objects.filter(
                    estado=True,
                    descuentos__campaña=campaña,
                    descuentos__activo=True,
                    descuentos__campaña__activa=True,
                    descuentos__campaña__fecha_inicio__lte=now,
                    descuentos__campaña__fecha_fin__gte=now,
                )
                .select_related("subcategoria__categoria", "marca", "stock")
                .prefetch_related("imagenes", "modelos3d")
                .distinct()
            )

        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = ProductoPublicSerializer(page, many=True, context={"request": request})
            return self.get_paginated_response(serializer.data)

        serializer = ProductoSerializer(qs, many=True, context={"request": request})
        return Response(serializer.data)


class DescuentoViewSet(viewsets.ModelViewSet):
    queryset = Descuento.objects.select_related('producto', 'campaña').all()
    serializer_class = DescuentoSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        d = serializer.save()
        registrar_bitacora(self.request, 'Creó un descuento', modulo='Descuentos', objeto_afectado=d.producto.nombre)

    def perform_update(self, serializer):
        d = serializer.save()
        registrar_bitacora(self.request, 'Actualizó un descuento', modulo='Descuentos', objeto_afectado=d.producto.nombre)

    def perform_destroy(self, instance):
        registrar_bitacora(self.request, 'Eliminó un descuento', modulo='Descuentos', objeto_afectado=instance.producto.nombre)
        instance.delete()


# ========================= Facturas =========================
class FacturaViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Factura.objects.select_related('venta', 'venta__usuario').order_by('-fecha_emision')
    serializer_class = FacturaSerializer
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request, *args, **kwargs):
        registrar_bitacora(request, 'Consultó la lista de facturas', modulo='Facturación')
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        factura = self.get_object()
        registrar_bitacora(request, f'Consultó la factura #{factura.numero_factura}', modulo='Facturación')
        return super().retrieve(request, *args, **kwargs)


# ========================= Cupones =========================
class CuponViewSet(viewsets.ModelViewSet):
    queryset = (Cupon.objects
                .all()
                .order_by('-creado')
                .prefetch_related('usuarios_permitidos', 'segmentos'))
    serializer_class = CuponSerializer
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'], url_path='mis')
    def mis_cupones(self, request):
        """
        Elegibles HOY (vigentes) por reglas backend (segmentos/allowlist/limites),
        sin considerar subtotal. Útil para mostrar “Te puede aplicar”, con
        flag requiere_canje para que el front pida canje cuando toque.
        """
        user = request.user
        now = timezone.now()

        base_qs = (Cupon.objects
                   .filter(activo=True)
                   .filter(models.Q(fecha_inicio__isnull=True) | models.Q(fecha_inicio__lte=now))
                   .filter(models.Q(fecha_fin__isnull=True) | models.Q(fecha_fin__gte=now))
                   .prefetch_related('usuarios_permitidos', 'segmentos')
                   .order_by('-creado'))

        resultados = []
        for cupon in base_qs:
            try:
                validar_cupon_para_usuario(cupon, user)
            except CuponError:
                continue

            data = CuponSerializer(cupon).data
            data['usos_totales'] = cupon.usos.count()
            data['usos_del_usuario'] = cupon.usos.filter(usuario=user).count()
            resultados.append(data)

        return Response(resultados, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='mios')
    def mis_canjeados(self, request):
        """
        Retorna la 'cartera' del usuario: UserCupon del usuario (por defecto, disponibles).
        Permite ?estado=disponible|usado|expirado|all
        """
        estado = (request.query_params.get('estado') or 'disponible').lower()
        q = UserCupon.objects.filter(usuario=request.user).select_related('cupon')
        if estado in ('disponible', 'usado', 'expirado'):
            q = q.filter(estado=estado)
        serializer = UserCuponSerializer(q.order_by('-creado'), many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    from rest_framework import status
    from rest_framework.decorators import action
    from rest_framework.response import Response
    from django.db import transaction
    import traceback
    @action(detail=False, methods=['post'], url_path='canjear')
    @transaction.atomic
    def canjear(self, request):
        """
        Canjea un código y lo agrega a la cuenta del usuario como UserCupon(disponible).
        Aplica solo para cupones con requiere_canje=True.
        """
        raw = (request.data.get('codigo') or '')
        codigo = raw.strip().upper()
        print(f"[Cupones.canjear] user_id={request.user.id} username={request.user.username} "
              f"raw='{raw}' norm='{codigo}'")

        # Normalizamos el payload por si llega con espacios/minúsculas
        payload = {'codigo': codigo}

        serializer = CanjearCuponSerializer(data=payload, context={'request': request})

        # No levantes excepción directa: imprime errores primero
        if not serializer.is_valid():
            print(f"[Cupones.canjear] VALIDATION_ERRORS={serializer.errors}")
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            uc = serializer.save()
        except Exception as ex:
            print("[Cupones.canjear] ERROR en serializer.save():", ex)
            traceback.print_exc()
            return Response({'detalle': 'Error al canjear el cupón.'},
                            status=status.HTTP_400_BAD_REQUEST)

        print(f"[Cupones.canjear] OK -> UserCupon id={uc.id} cupon={uc.cupon.codigo} estado={uc.estado}")

        registrar_bitacora(request, 'Canjeó un cupón', modulo='Cupones', objeto_afectado=uc.cupon.codigo)
        return Response(UserCuponSerializer(uc).data, status=status.HTTP_201_CREATED)

# ========================= Segmentos (CRUD) =========================
class SegmentoViewSet(viewsets.ModelViewSet):
    queryset = Segmento.objects.all().order_by('-creado')
    serializer_class = SegmentoSerializer
    permission_classes = [permissions.IsAuthenticated]

