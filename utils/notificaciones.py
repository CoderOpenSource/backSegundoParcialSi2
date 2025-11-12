# ventas/utils/notificaciones.py
from django.utils import timezone
from ventas.models import Descuento, CampañaDescuento
from notificaciones.utils.fcm import send_push_to_all_clients

def dentro_vigencia(campaña: CampañaDescuento, now=None) -> bool:
    now = now or timezone.now()
    return campaña.activa and (campaña.fecha_inicio <= now <= campaña.fecha_fin)

def productos_con_descuento_ids(campaña: CampañaDescuento) -> list[int]:
    qs = (Descuento.objects
          .filter(campaña=campaña, activo=True, producto__estado=True)
          .values_list('producto_id', flat=True))
    return list(qs)

def enviar_notificacion_campaña_activa(campaña: CampañaDescuento) -> None:
    """
    Broadcast a usuarios del grupo 'Cliente' con fcm_token.
    Ajusta el filtro en send_push_to_all_clients si usas otro mecanismo de roles.
    """
    if not dentro_vigencia(campaña):
        return

    producto_ids = productos_con_descuento_ids(campaña)
    title = f"¡{campaña.nombre} activa!"
    body = "Aprovecha descuentos por tiempo limitado."

    data = {
        "kind": "campaña_descuento",
        "campaña_id": str(campaña.id),
        # payloads de FCM deben ser strings
        "producto_ids": ",".join(map(str, producto_ids))[:900],
    }

    # Envía y guarda en BD (tu util ya hace bulk create de Notificacion si save_db=True)
    send_push_to_all_clients(title=title, body=body, data=data, only_active=True, save_db=True)
