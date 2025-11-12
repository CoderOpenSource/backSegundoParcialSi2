# notificaciones/utils/fmc.py
from __future__ import annotations

from typing import Iterable, Dict, Any, List
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
import logging

import firebase_admin
from firebase_admin import messaging
from notificaciones.models import Notificacion

# 👇 IMPORTA tu inicialización global de Firebase
from firebase import firebase_config  # noqa: F401

logger = logging.getLogger(__name__)
User = get_user_model()


# ===== Helpers de logging/prints =====

def _pp(msg: str):
    """Print + logger para que siempre veas algo en consola."""
    try:
        print(msg)
    except Exception:
        pass
    logger.info(msg)


# Log rápido para verificar que Firebase está inicializado
_pp(f"[FCM][INIT] Apps cargadas: {list(firebase_admin._apps.keys())}")


# ===== Helpers internos =====

def _chunked(seq: List[str], n: int) -> Iterable[List[str]]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _is_invalid_token_error(exc: Exception) -> bool:
    s = repr(exc).lower()
    return (
        "notregistered" in s
        or "unregistered" in s
        or "registration-token-not-registered" in s
        or "mismatch" in s
        or "invalid-argument" in s
    )


def _build_notification(title: str, body: str, data: Dict[str, Any] | None = None):
    return messaging.Notification(title=title, body=body), {
        k: str(v) for k, v in (data or {}).items()
    }


# ===== Creación en BD =====

def create_db_notification(user: User, title: str, body: str) -> Notificacion:
    notif = Notificacion.objects.create(
        usuario=user,
        titulo=title[:100],
        mensaje=body,
        leido=False,
    )
    _pp(
        f"[FCM][DB] Notificación creada en BD -> "
        f"user_id={user.id} notif_id={notif.id} titulo='{title[:50]}'"
    )
    return notif


def bulk_create_db_notifications(
    users: Iterable[User], title: str, body: str
) -> List[Notificacion]:
    now = timezone.now()
    users = list(users)
    objs = [
        Notificacion(
            usuario=u,
            titulo=title[:100],
            mensaje=body,
            leido=False,
            fecha_creacion=now,
        )
        for u in users
    ]
    res = Notificacion.objects.bulk_create(objs, ignore_conflicts=False, batch_size=1000)
    _pp(
        f"[FCM][DB] bulk_create -> creadas={len(res)} usuarios={len(users)} "
        f"titulo='{title[:50]}'"
    )
    return res


# ===== Envíos FCM =====

def send_push_to_user(
    user: User,
    title: str,
    body: str,
    data: Dict[str, Any] | None = None,
    save_db: bool = True,
) -> Dict[str, Any]:
    """
    Envía una notificación a UN usuario (si tiene fcm_token).
    Si save_db=True, también crea el registro en Notificacion.
    Si el token es inválido, lo limpia.
    """
    token = getattr(user, "fcm_token", None)
    if not token:
        _pp(f"[FCM][SKIP] Usuario sin fcm_token -> user_id={user.id}")
        return {"ok": False, "error": "Usuario sin fcm_token"}

    notif, data_dict = _build_notification(title, body, data)
    message = messaging.Message(
        token=token,
        notification=notif,
        data=data_dict,
        android=messaging.AndroidConfig(
            priority="high",
            notification=messaging.AndroidNotification(channel_id="default"),
        ),
    )

    _pp(
        f"[FCM][SEND->USER] user_id={user.id} token={token[:12]}... "
        f"title='{title[:40]}' data_keys={list(data_dict.keys()) if data_dict else []}"
    )

    try:
        message_id = messaging.send(message, dry_run=False)
        _pp(f"[FCM][OK] user_id={user.id} message_id={message_id}")

        if save_db:
            create_db_notification(user, title, body)

        return {"ok": True, "message_id": message_id}

    except Exception as e:
        _pp(f"[FCM][ERROR] user_id={user.id} exc={e!r}")

        if _is_invalid_token_error(e):
            _pp(
                "[FCM][CLEAN] Token inválido detectado. "
                f"Limpiando fcm_token para user_id={user.id}"
            )
            with transaction.atomic():
                User.objects.filter(id=user.id, fcm_token=token).update(fcm_token=None)

        return {"ok": False, "error": str(e)}


def send_push_to_users(
    users: Iterable[User],
    title: str,
    body: str,
    data: Dict[str, Any] | None = None,
    save_db: bool = True,
) -> Dict[str, Any]:
    """
    Envía notificaciones a una lista de usuarios sin usar /batch.
    """
    users = list({u for u in users if getattr(u, "fcm_token", None)})
    if not users:
        _pp("[FCM][SKIP] Lista vacía o sin tokens válidos.")
        return {"success": 0, "failure": 0, "total": 0}

    if save_db:
        bulk_create_db_notifications(users, title, body)

    tokens = [u.fcm_token for u in users if u.fcm_token]
    notif, data_dict = _build_notification(title, body, data)

    _pp(
        f"[FCM][MULTICAST] intent={len(tokens)} usuarios={len(users)} "
        f"title='{title[:40]}'"
    )

    success = 0
    failure = 0
    invalid_token_ids: List[int] = []

    if hasattr(messaging, "send_each_for_multicast"):
        for idx_batch, batch in enumerate(_chunked(tokens, 500), start=1):
            _pp(f"[FCM][EACH_FOR_MULTICAST][BATCH {idx_batch}] size={len(batch)}")
            message = messaging.MulticastMessage(
                tokens=batch,
                notification=notif,
                data=data_dict,
                android=messaging.AndroidConfig(priority="high"),
            )
            try:
                resp = messaging.send_each_for_multicast(message, dry_run=False)
            except Exception as e:
                _pp(
                    f"[FCM][EACH_FOR_MULTICAST][BATCH {idx_batch}][ERR] {e!r} "
                    "-> fallback 1x1"
                )
                for t in batch:
                    ok = _send_one_token(t, notif, data_dict, invalid_token_ids, users)
                    success += int(ok)
                    failure += int(not ok)
                continue

            for i, r in enumerate(resp.responses):
                if r.success:
                    success += 1
                else:
                    failure += 1
                    _pp(f"[FCM][RESP][ERR] idx={i} exc={r.exception!r}")
                    if _is_invalid_token_error(r.exception):
                        bad_token = batch[i]
                        for u in users:
                            if u.fcm_token == bad_token:
                                invalid_token_ids.append(u.id)
    else:
        _pp("[FCM] SDK sin send_each_for_multicast -> envío 1x1")
        for t in tokens:
            ok = _send_one_token(t, notif, data_dict, invalid_token_ids, users)
            success += int(ok)
            failure += int(not ok)

    if invalid_token_ids:
        _pp(
            f"[FCM][CLEAN] invalid_tokens={len(invalid_token_ids)} -> "
            "limpiando fcm_token"
        )
        with transaction.atomic():
            User.objects.filter(id__in=invalid_token_ids).update(fcm_token=None)

    _pp(f"[FCM][DONE] total={len(tokens)} success={success} failure={failure}")
    return {"success": success, "failure": failure, "total": len(tokens)}


def _send_one_token(
    token: str,
    notif: messaging.Notification,
    data_dict: Dict[str, str],
    invalid_token_ids: List[int],
    users: List[User],
) -> bool:
    try:
        msg = messaging.Message(
            token=token,
            notification=notif,
            data=data_dict,
            android=messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(channel_id="default"),
            ),
        )
        messaging.send(msg, dry_run=False)
        return True
    except Exception as e:
        _pp(f"[FCM][SEND_ONE][ERR] token={token[:12]}... exc={e!r}")
        if _is_invalid_token_error(e):
            for u in users:
                if u.fcm_token == token:
                    invalid_token_ids.append(u.id)
        return False


def send_push_to_all_clients(
    title: str,
    body: str,
    data: Dict[str, Any] | None = None,
    only_active: bool = True,
    save_db: bool = True,
) -> Dict[str, Any]:
    qs = User.objects.filter(
        groups__name="Cliente",
        fcm_token__isnull=False,
    )
    if only_active and hasattr(User, "activo"):
        qs = qs.filter(activo=True)

    qs = qs.distinct().only("id", "fcm_token")

    users = list(qs)
    _pp(
        f"[FCM][BROADCAST] Clientes con token={len(users)} "
        f"title='{title[:40]}'"
    )
    return send_push_to_users(users, title, body, data=data, save_db=save_db)
