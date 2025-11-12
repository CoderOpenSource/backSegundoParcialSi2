# ventas/services.py
from decimal import Decimal
from datetime import timedelta
from django.utils import timezone
from django.db.models import Sum, Max, Q, Count

from .models import Cupon
from ventas.models import Venta  # ajusta si este archivo está en otra app


class CuponError(Exception):
    pass


def _user_metrics(usuario):
    """
    Métricas para evaluación de segmentos:
      - orders_count: # ventas pagadas
      - total_spent:  suma de total en ventas pagadas
      - last_purchase: última fecha de venta pagada (o None)
    """
    paid_q = Q(estado='pagado')
    agg = (Venta.objects
           .filter(paid_q, usuario=usuario)
           .aggregate(
               orders_count=Count('id'),     # 👈 correcto
               total_spent=Sum('total'),
               last_purchase=Max('fecha_venta'),
           ))
    orders_count = agg['orders_count'] or 0
    total_spent = agg['total_spent'] or Decimal('0.00')
    last_purchase = agg['last_purchase']
    return orders_count, total_spent, last_purchase


def _usuario_pertenece_a_segmento(segmento, usuario, *, hoy=None) -> bool:
    """
    Soporta criterios tipo:
      - {"total_spent__gte": 500}
      - {"orders_count__eq": 0}
      - {"days_since_last_purchase__gte": 60}
    """
    hoy = hoy or timezone.now()
    crit = (getattr(segmento, 'criterios', None) or {})

    orders_count, total_spent, last_purchase = _user_metrics(usuario)

    # total_spent__gte
    min_spent = crit.get('total_spent__gte')
    if min_spent is not None:
        try:
            min_spent = Decimal(str(min_spent))
        except Exception:
            min_spent = Decimal('0.00')
        if total_spent < min_spent:
            return False

    # orders_count__eq
    eq_orders = crit.get('orders_count__eq')
    if eq_orders is not None:
        try:
            eq_orders = int(eq_orders)
        except Exception:
            eq_orders = 0
        if orders_count != eq_orders:
            return False

    # days_since_last_purchase__gte
    dormidos = crit.get('days_since_last_purchase__gte')
    if dormidos is not None:
        try:
            dormidos = int(dormidos)
        except Exception:
            dormidos = 60
        if not last_purchase:
            # Nunca compró → no pertenece a "Dormidos"; eso es "Nuevos"
            return False
        if last_purchase > hoy - timedelta(days=dormidos):
            return False

    return True


def validar_cupon_para_usuario(cupon: Cupon, usuario):
    """
    Valida TODO en backend con historial (sin subtotal).
    Lanza CuponError si no aplica.
    """
    now = timezone.now()

    # Vigencia/estado
    if not cupon.activo:
        raise CuponError('Cupón inactivo')
    if cupon.fecha_inicio and now < cupon.fecha_inicio:
        raise CuponError('Cupón aún no vigente')
    if cupon.fecha_fin and now > cupon.fecha_fin:
        raise CuponError('Cupón expirado')

    # Alcance allowlist
    if cupon.alcance == 'allowlist' and not cupon.usuarios_permitidos.filter(pk=usuario.pk).exists():
        raise CuponError('No estás permitido para este cupón')

    # Segmentos: si existen, cumplir al menos uno
    if hasattr(cupon, 'segmentos') and cupon.segmentos.exists():
        if not any(_usuario_pertenece_a_segmento(seg, usuario, hoy=now) for seg in cupon.segmentos.all()):
            raise CuponError('No perteneces al segmento del cupón')

    # Límites globales / por usuario
    if cupon.usos_maximos is not None and cupon.usos.count() >= cupon.usos_maximos:
        raise CuponError('Cupón sin usos disponibles')
    if cupon.usos_por_usuario is not None and cupon.usos.filter(usuario=usuario).count() >= cupon.usos_por_usuario:
        raise CuponError('Ya utilizaste este cupón')

    # OJO: NO validamos minimo_compra aquí (requiere subtotal real del carrito)


def calcular_descuento_sobre_subtotal(cupon: Cupon, subtotal: Decimal) -> Decimal:
    if subtotal <= 0:
        return Decimal('0.00')
    if cupon.tipo == 'percent':
        d = (subtotal * Decimal(cupon.valor) / Decimal('100')).quantize(Decimal('0.01'))
        return d
    if cupon.tipo == 'fixed':
        d = Decimal(cupon.valor or 0).quantize(Decimal('0.01'))
        return d if d < subtotal else subtotal
    # shipping: si manejas costo de envío aparte, aquí devuelve 0;
    # el front/checkout ajusta costo de envío a 0.
    return Decimal('0.00')
