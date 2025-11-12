from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta

from ventas.models import (
    Segmento,
    Cupon,
    TipoPago,
)

User = get_user_model()


class Command(BaseCommand):
    help = "Crea segmentos base, tipos de pago y cupones de ejemplo para el módulo de ventas/cupones."

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("⛏  Iniciando seeding de segmentos, tipos de pago y cupones..."))

        self._seed_tipos_pago()
        segmentos = self._seed_segmentos()
        self._seed_cupones(segmentos)

        self.stdout.write(self.style.SUCCESS("✅ Seeding completado."))

    # --------------------- Tipos de pago ---------------------
    def _seed_tipos_pago(self):
        datos = ["Efectivo", "Visa", "Mastercard"]
        for nombre in datos:
            obj, created = TipoPago.objects.get_or_create(nombre=nombre)
            if created:
                self.stdout.write(self.style.SUCCESS(f"  + TipoPago creado: {nombre}"))
            else:
                self.stdout.write(f"  = TipoPago ya existía: {nombre}")

    # --------------------- Segmentos ---------------------
    def _seed_segmentos(self):
        """
        Crea tres segmentos base con los criterios que acordamos:

        - VIP: total_spent__gte 500
        - Nuevos: orders_count__eq 0
        - Dormidos60d: days_since_last_purchase__gte 60
        """
        segmentos = {}

        vip, created = Segmento.objects.get_or_create(
            nombre="VIP",
            defaults={
                "criterios": {"total_spent__gte": 500},
                "activo": True,
            },
        )
        segmentos["VIP"] = vip
        self._log_created("Segmento", vip.nombre, created)

        nuevos, created = Segmento.objects.get_or_create(
            nombre="Nuevos",
            defaults={
                "criterios": {"orders_count__eq": 0},
                "activo": True,
            },
        )
        segmentos["Nuevos"] = nuevos
        self._log_created("Segmento", nuevos.nombre, created)

        dormidos, created = Segmento.objects.get_or_create(
            nombre="Dormidos60d",
            defaults={
                "criterios": {"days_since_last_purchase__gte": 60},
                "activo": True,
            },
        )
        segmentos["Dormidos60d"] = dormidos
        self._log_created("Segmento", dormidos.nombre, created)

        return segmentos

    # --------------------- Cupones ---------------------
    def _seed_cupones(self, segmentos):
        """
        Crea cupones de ejemplo y los asocia a segmentos según corresponda.
        """
        now = timezone.now()
        inicio = now - timedelta(days=1)
        fin = now + timedelta(days=90)

        # 1) BIENVENIDA10: 10% para nuevos
        bienvenida, created = Cupon.objects.get_or_create(
            codigo="BIENVENIDA10",
            defaults={
                "tipo": "percent",
                "valor": Decimal("10.00"),
                "fecha_inicio": inicio,
                "fecha_fin": fin,
                "minimo_compra": None,
                "usos_maximos": None,           # ilimitado global
                "usos_por_usuario": 1,
                "activo": True,
                "alcance": "global",
            },
        )
        self._log_created("Cupón", bienvenida.codigo, created)
        if bienvenida.pk:  # asegurar que existe
            # Limpiar y asociar segmento Nuevos
            bienvenida.segmentos.clear()
            bienvenida.segmentos.add(segmentos["Nuevos"])

        # 2) VIP50: $50 fijo para VIP, mínimo de compra 200
        vip50, created = Cupon.objects.get_or_create(
            codigo="VIP50",
            defaults={
                "tipo": "fixed",
                "valor": Decimal("50.00"),
                "fecha_inicio": inicio,
                "fecha_fin": fin,
                "minimo_compra": Decimal("200.00"),
                "usos_maximos": None,
                "usos_por_usuario": 2,
                "activo": True,
                "alcance": "global",
            },
        )
        self._log_created("Cupón", vip50.codigo, created)
        if vip50.pk:
            vip50.segmentos.clear()
            vip50.segmentos.add(segmentos["VIP"])

        # 3) REACTIVA20: 20% para dormidos >= 60d
        reactiva, created = Cupon.objects.get_or_create(
            codigo="REACTIVA20",
            defaults={
                "tipo": "percent",
                "valor": Decimal("20.00"),
                "fecha_inicio": inicio,
                "fecha_fin": fin,
                "minimo_compra": None,
                "usos_maximos": None,
                "usos_por_usuario": 1,
                "activo": True,
                "alcance": "global",
            },
        )
        self._log_created("Cupón", reactiva.codigo, created)
        if reactiva.pk:
            reactiva.segmentos.clear()
            reactiva.segmentos.add(segmentos["Dormidos60d"])

        # 4) ENVIOGRATIS: tipo shipping global
        envio, created = Cupon.objects.get_or_create(
            codigo="ENVIOGRATIS",
            defaults={
                "tipo": "shipping",
                "valor": None,
                "fecha_inicio": inicio,
                "fecha_fin": fin,
                "minimo_compra": None,
                "usos_maximos": None,
                "usos_por_usuario": None,
                "activo": True,
                "alcance": "global",
            },
        )
        self._log_created("Cupón", envio.codigo, created)

    # --------------------- Utils ---------------------
    def _log_created(self, tipo, nombre, created: bool):
        if created:
            self.stdout.write(self.style.SUCCESS(f"  + {tipo} creado: {nombre}"))
        else:
            self.stdout.write(f"  = {tipo} ya existía: {nombre}")
