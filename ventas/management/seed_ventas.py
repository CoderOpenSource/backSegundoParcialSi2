# ventas/management/commands/seed_ventas.py
import random
from datetime import timedelta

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
            "--months",
            type=int,
            default=12,
            help="Meses hacia atrás a generar (por defecto 12).",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Borrar ventas previas en el rango antes de generar.",
        )

    def handle(self, *args, **options):
        months = options["months"]
        clear = options["clear"]

        now = timezone.now()

        # inicio: primer día del mes (months - 1) hacia atrás
        approx_days = 30 * (months - 1) if months > 0 else 0
        first_month_date = (now - timedelta(days=approx_days)).replace(day=1)
        start_date = first_month_date.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = now

        self.stdout.write(self.style.WARNING(
            f"Generando ventas desde {start_date.date()} hasta {end_date.date()} "
            f"({months} meses aprox.)"
        ))

        # 1) Clientes
        clientes_qs = Usuario.objects.filter(groups__name="Cliente").distinct()
        if not clientes_qs.exists():
            self.stdout.write(self.style.WARNING(
                "No encontré usuarios con rol 'Cliente' (group). Usando todos los usuarios."
            ))
            clientes_qs = Usuario.objects.all()

        clientes = list(clientes_qs)
        if not clientes:
            self.stdout.write(self.style.ERROR("No hay usuarios para generar ventas."))
            return

        # 2) Productos
        productos_qs = Producto.objects.filter(estado=True)
        productos = list(productos_qs)
        if not productos:
            self.stdout.write(self.style.ERROR("No hay productos activos. Crea algunos primero."))
            return

        # 3) Tipos de pago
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

        # 4) Opcional: limpiar ventas en el rango
        if clear:
            deleted, _ = Venta.objects.filter(
                fecha_venta__date__gte=start_date.date(),
                fecha_venta__date__lte=end_date.date(),
            ).delete()
            self.stdout.write(self.style.WARNING(f"Eliminadas {deleted} ventas previas en el rango"))

        total_creadas = 0
        current = start_date

        # 5) Loop día por día
        while current.date() <= end_date.date():
            day = current.day
            month = current.month
            weekday = current.weekday()  # 0 = lunes, 6 = domingo

            # "estacionalidad" simple
            # más ventas en nov/dic, más ventas viernes/sábado
            base_por_dia = 4

            if month in (11, 12):
                base_por_dia += 4  # navidad
            elif month in (6, 7):
                base_por_dia += 2  # alguna promo de mitad de año

            if weekday in (4, 5):  # viernes, sábado
                base_por_dia += 3

            # un poco de aleatoriedad
            n_ventas = max(0, int(random.gauss(mu=base_por_dia, sigma=2)))

            for _ in range(n_ventas):
                cliente = random.choice(clientes)
                tipo_pago = random.choice(tipos_pago)

                # hora/minuto aleatorio en el día (9:00 - 21:00)
                hora = random.randint(9, 21)
                minuto = random.randint(0, 59)
                fecha_venta = current.replace(
                    hour=hora,
                    minute=minuto,
                    second=0,
                    microsecond=0,
                )

                estado = random.choices(
                    population=["pagado", "pendiente", "fallido"],
                    weights=[0.8, 0.15, 0.05],
                )[0]

                fulfillment_status = random.choices(
                    population=["preparando", "enviado", "entregado", "devuelto", "cancelado"],
                    weights=[0.15, 0.3, 0.45, 0.05, 0.05],
                )[0]

                with transaction.atomic():
                    venta = Venta.objects.create(
                        usuario=cliente,
                        fecha_venta=fecha_venta,
                        total=Decimal("0.00"),  # lo calculamos luego
                        tipo_pago=tipo_pago,
                        estado=estado,
                        referencia_pago=f"REF-{random.randint(100000, 999999)}",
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

                        # si tienes get_precio_con_descuento, úsalo. Si no, precio_unitario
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

                    # actualizamos total
                    venta.total = total_venta.quantize(Decimal("0.01"))
                    venta.save(update_fields=["total"])

                    total_creadas += 1

            current += timedelta(days=1)

        self.stdout.write(self.style.SUCCESS(
            f"Seed completado. Ventas creadas: {total_creadas}"
        ))
