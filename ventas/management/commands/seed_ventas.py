# ventas/management/commands/seed_ventas.py
import random
from datetime import datetime, timedelta, time
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction

from usuarios.models import Usuario
from productos.models import Producto
from ventas.models import Venta, DetalleVenta, TipoPago


class Command(BaseCommand):
    help = "Genera ventas ficticias históricas (para dashboards / IA)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=365,  # 👈 por defecto 1 año
            help="Días hacia atrás a generar (por defecto 365).",
        )
        parser.add_argument(
            "--clear_seeded",
            action="store_true",
            help="Borra primero SOLO ventas sembradas (referencia_pago que empieza con 'SEED-').",
        )

    def handle(self, *args, **options):
        days = options["days"]
        clear_seeded = options["clear_seeded"]

        today = timezone.localdate()
        start_date = today - timedelta(days=days - 1)
        end_date = today

        self.stdout.write(self.style.WARNING(
            f"Generando ventas desde {start_date} hasta {end_date} "
            f"({days} días)."
        ))

        # 1) Borrar solo ventas "fake" anteriores si se pide
        if clear_seeded:
            qs_del = Venta.objects.filter(referencia_pago__startswith="SEED-")
            deleted = qs_del.count()
            qs_del.delete()
            self.stdout.write(self.style.WARNING(
                f"Eliminadas {deleted} ventas sembradas previas (SEED-)."
            ))

        # 2) Clientes con rol Cliente (group) o todos si no hay
        clientes_qs = Usuario.objects.filter(groups__name="Cliente").distinct()
        if not clientes_qs.exists():
            self.stdout.write(self.style.WARNING(
                "No encontré usuarios con rol 'Cliente'. Usando todos los usuarios."
            ))
            clientes_qs = Usuario.objects.all()

        clientes = list(clientes_qs)
        if not clientes:
            self.stdout.write(self.style.ERROR("No hay usuarios para generar ventas."))
            return

        # 3) Productos activos
        productos_qs = Producto.objects.filter(estado=True)
        productos = list(productos_qs)
        if not productos:
            self.stdout.write(self.style.ERROR("No hay productos activos. Crea algunos primero."))
            return

        # 4) Tipos de pago
        tipos_pago = list(TipoPago.objects.all())
        if not tipos_pago:
            self.stdout.write(self.style.WARNING(
                "No hay TipoPago creados. Creando algunos por defecto..."
            ))
            tipos_pago = [
                TipoPago.objects.create(nombre="Efectivo"),
                TipoPago.objects.create(nombre="Tarjeta"),
                TipoPago.objects.create(nombre="Transferencia"),
            ]

        total_creadas = 0
        current_date = start_date

        # 5) Loop día por día
        while current_date <= end_date:
            weekday = current_date.weekday()  # 0 = lunes, 6 = domingo

            # base ventas por día
            base_por_dia = 3

            # fines de semana un poco más
            if weekday in (4, 5):  # viernes, sábado
                base_por_dia += 2

            # último mes: subimos un poco para que se vea más movimiento
            if (end_date - current_date).days <= 30:
                base_por_dia += 2

            # número de ventas ese día (mínimo 1)
            n_ventas = max(1, int(random.gauss(mu=base_por_dia, sigma=1.5)))

            for i in range(n_ventas):
                cliente = random.choice(clientes)
                tipo_pago = random.choice(tipos_pago)

                # hora/minuto aleatorio (9:00 - 21:00)
                hora = random.randint(9, 21)
                minuto = random.randint(0, 59)
                fecha_venta_dt = datetime.combine(
                    current_date,
                    time(hour=hora, minute=minuto)
                )
                fecha_venta = timezone.make_aware(
                    fecha_venta_dt,
                    timezone.get_current_timezone()
                )

                estado = random.choices(
                    ["pagado", "pendiente", "fallido"],
                    weights=[0.8, 0.15, 0.05],
                )[0]

                fulfillment_status = random.choices(
                    ["preparando", "enviado", "entregado", "devuelto", "cancelado"],
                    weights=[0.15, 0.3, 0.45, 0.05, 0.05],
                )[0]

                with transaction.atomic():
                    venta = Venta.objects.create(
                        usuario=cliente,
                        fecha_venta=fecha_venta,
                        total=Decimal("0.00"),  # se actualiza luego
                        tipo_pago=tipo_pago,
                        estado=estado,
                        referencia_pago=f"SEED-{current_date.strftime('%Y%m%d')}-{i}",
                        fulfillment_status=fulfillment_status,
                    )

                    # Envío: si está enviado/entregado, seteamos fechas coherentes
                    envio_fecha_envio = None
                    envio_fecha_entrega = None
                    envio_courier = None
                    envio_tracking = None

                    if fulfillment_status in ("enviado", "entregado"):
                        envio_fecha_envio = fecha_venta + timedelta(hours=random.randint(1, 12))
                        envio_courier = random.choice(["FEDEX", "DHL", "LocalExpress", "Moto"])
                        envio_tracking = f"TRK-{random.randint(1000000, 9999999)}"

                    if fulfillment_status == "entregado":
                        envio_fecha_entrega = (
                            envio_fecha_envio + timedelta(days=random.randint(0, 3))
                            if envio_fecha_envio
                            else fecha_venta + timedelta(days=1)
                        )

                    if envio_fecha_envio:
                        venta.envio_fecha_envio = envio_fecha_envio
                    if envio_fecha_entrega:
                        venta.envio_fecha_entrega = envio_fecha_entrega
                    if envio_courier:
                        venta.envio_courier = envio_courier
                    if envio_tracking:
                        venta.envio_tracking = envio_tracking

                    venta.save(update_fields=[
                        "envio_fecha_envio",
                        "envio_fecha_entrega",
                        "envio_courier",
                        "envio_tracking",
                    ])

                    # Detalles de venta
                    n_items = random.randint(1, 4)
                    productos_sample = random.sample(
                        productos,
                        k=min(n_items, len(productos))
                    )

                    total_venta = Decimal("0.00")

                    for prod in productos_sample:
                        cantidad = random.randint(1, 5)

                        try:
                            precio = prod.get_precio_con_descuento()
                        except AttributeError:
                            precio = prod.precio_unitario

                        precio = Decimal(precio)

                        DetalleVenta.objects.create(
                            venta=venta,
                            producto=prod,
                            cantidad=cantidad,
                            precio_unitario=precio,
                        )

                        total_venta += (precio * Decimal(cantidad))

                    venta.total = total_venta.quantize(Decimal("0.01"))
                    venta.save(update_fields=["total"])

                    total_creadas += 1

            current_date += timedelta(days=1)

        self.stdout.write(self.style.SUCCESS(
            f"Seed completado. Ventas creadas: {total_creadas}"
        ))
