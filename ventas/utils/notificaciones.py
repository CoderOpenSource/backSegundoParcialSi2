# ventas/utils/notificaciones.py
from django.utils import timezone
from django.contrib.auth import get_user_model

from ventas.models import Descuento, CampañaDescuento, Cupon
from notificaciones.utils.fmc import (
    send_push_to_all_clients,
    send_push_to_users,
)

User = get_user_model()


# ============ STOCK BAJO (ADMIN) ============

def enviar_notificacion_stock_bajo(producto) -> None:
    """
    Notifica a los administradores cuando un producto queda con stock bajo.
    Usa FCM helper + crea registros en Notificacion.
    """
    titulo = f"⚠️ Stock Bajo: {producto.nombre}"
    cuerpo = (
        f"El stock actual es {producto.stock.cantidad_actual} y el punto de "
        f"reorden es {producto.stock.punto_reorden}."
    )

    admins_qs = User.objects.filter(
        is_active=True,
        fcm_token__isnull=False,
        groups__name="Administrador",
    ).distinct().only("id", "fcm_token")

    admins = list(admins_qs)
    if not admins:
        print("[STOCK_BAJO][SKIP] No hay admins con fcm_token.")
        return

    data = {
        "kind": "stock_bajo",
        "producto_id": str(producto.id),
        "nombre": producto.nombre,
        "stock_actual": str(producto.stock.cantidad_actual),
        "punto_reorden": str(producto.stock.punto_reorden),
    }

    print(
        f"[STOCK_BAJO][SEND] admins={len(admins)} producto_id={producto.id} "
        f"nombre='{producto.nombre}'"
    )
    resp = send_push_to_users(admins, titulo, cuerpo, data=data, save_db=True)
    print(f"[STOCK_BAJO][RESP] {resp}")


# ============ CAMPAÑAS ============

def dentro_vigencia(campaña: CampañaDescuento, now=None) -> bool:
    now = now or timezone.now()
    return campaña.activa and (campaña.fecha_inicio <= now <= campaña.fecha_fin)


def productos_con_descuento_ids(campaña: CampañaDescuento) -> list[int]:
    qs = (
        Descuento.objects
        .filter(campaña=campaña, activo=True, producto__estado=True)
        .values_list("producto_id", flat=True)
    )
    return list(qs)


def enviar_notificacion_campaña_activa(campaña: CampañaDescuento) -> None:
    """
    Broadcast a usuarios del grupo 'Cliente' con fcm_token.
    """
    print(
        f"[CAMP_UTILS][IN] campaña_id={campaña.id} nombre='{campaña.nombre}' activa={campaña.activa} "
        f"rango=({campaña.fecha_inicio} -> {campaña.fecha_fin})"
    )

    if not dentro_vigencia(campaña):
        print("[CAMP_UTILS][SKIP] campaña fuera de vigencia o inactiva.")
        return

    producto_ids = productos_con_descuento_ids(campaña)
    print(f"[CAMP_UTILS][PRODUCTOS] ids_count={len(producto_ids)} preview={producto_ids[:10]}")

    title = f"¡{campaña.nombre} activa!"
    body = "Aprovecha descuentos por tiempo limitado."

    data = {
        "kind": "campaña_descuento",
        "campaña_id": str(campaña.id),
        "producto_ids": ",".join(map(str, producto_ids))[:900],
    }
    print(
        f"[CAMP_UTILS][DATA] keys={list(data.keys())} campaña_id={data['campaña_id']} "
        f"producto_ids_len={len(data['producto_ids'])}"
    )

    try:
        print(f"[CAMP_UTILS][SEND] title='{title}' body='{body}'")
        resp = send_push_to_all_clients(
            title=title,
            body=body,
            data=data,
            only_active=True,
            save_db=True,
        )
        print(f"[CAMP_UTILS][RESP] {resp}")
    except Exception as e:
        import traceback
        print(f"[CAMP_UTILS][ERR] {e!r}")
        traceback.print_exc()

    print("[CAMP_UTILS][DONE]")


# ============ CUPONES ============

def dentro_vigencia_cupon(cupon: Cupon, now=None) -> bool:
    """
    Un cupón está vigente si:
      - está activo
      - y respeta fecha_inicio / fecha_fin (si existen)
    """
    now = now or timezone.now()

    if not cupon.activo:
        return False
    if cupon.fecha_inicio and now < cupon.fecha_inicio:
        return False
    if cupon.fecha_fin and now > cupon.fecha_fin:
        return False

    return True


def enviar_notificacion_cupon_activo(cupon: Cupon) -> None:
    """
    Notifica a clientes que hay un cupón activo/vigente.
    Si el cupón tiene segmentos asociados, mandamos sus IDs en el payload.
    """
    print(
        f"[CUPON_UTILS][IN] cupon_id={cupon.id} codigo='{cupon.codigo}' "
        f"tipo={cupon.tipo} valor={cupon.valor} "
        f"rango=({cupon.fecha_inicio} -> {cupon.fecha_fin}) activo={cupon.activo}"
    )

    if not dentro_vigencia_cupon(cupon):
        print("[CUPON_UTILS][SKIP] cupón fuera de vigencia o inactivo.")
        return

    segment_ids = list(cupon.segmentos.values_list("id", flat=True))
    print(f"[CUPON_UTILS][SEGMENTOS] ids={segment_ids}")

    # Mensaje amigable según tipo
    if cupon.tipo == "percent":
        body = f"Usa el cupón {cupon.codigo} y obtén {cupon.valor}% de descuento."
    elif cupon.tipo == "fixed":
        body = f"Usa el cupón {cupon.codigo} y ahorra Bs {cupon.valor} en tu compra."
    else:
        body = f"Usa el cupón {cupon.codigo} en tu próxima compra."

    title = "🎟️ Nuevo cupón disponible"

    data = {
        "kind": "cupon",
        "cupon_id": str(cupon.id),
        "codigo": cupon.codigo,
        "tipo": cupon.tipo,
        "valor": str(cupon.valor or ""),
        "segment_ids": ",".join(map(str, segment_ids))[:900],
    }

    try:
        print(f"[CUPON_UTILS][SEND] title='{title}' body='{body}' data_keys={list(data.keys())}")
        resp = send_push_to_all_clients(
            title=title,
            body=body,
            data=data,
            only_active=True,
            save_db=True,
        )
        print(f"[CUPON_UTILS][RESP] {resp}")
    except Exception as e:
        import traceback
        print(f"[CUPON_UTILS][ERR] {e!r}")
        traceback.print_exc()

    print("[CUPON_UTILS][DONE]")
