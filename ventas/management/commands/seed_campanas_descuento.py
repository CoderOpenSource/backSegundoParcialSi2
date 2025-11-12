from datetime import timedelta
from decimal import Decimal
import random

from django.core.management.base import BaseCommand
from django.utils import timezone

from ventas.models import CampañaDescuento, Descuento
from productos.models import Producto


class Command(BaseCommand):
    help = "Crea campañas de descuento (Black Friday y una de prueba) y asigna descuentos a varios productos."

    def handle(self, *args, **options):
        ahora = timezone.now()

        # ===============================
        # 1) Crear/obtener campañas
        # ===============================
        bf_inicio = ahora - timedelta(days=1)
        bf_fin = ahora + timedelta(days=7)

        black_friday, bf_created = CampañaDescuento.objects.get_or_create(
            nombre="Black Friday",
            defaults={
                "descripcion": "Descuentos especiales por Black Friday",
                "fecha_inicio": bf_inicio,
                "fecha_fin": bf_fin,
                "activa": True,
            },
        )

        prueba_inicio = ahora
        prueba_fin = ahora + timedelta(days=14)

        camp_prueba, cp_created = CampañaDescuento.objects.get_or_create(
            nombre="Campaña de Prueba",
            defaults={
                "descripcion": "Campaña de prueba para testear descuentos",
                "fecha_inicio": prueba_inicio,
                "fecha_fin": prueba_fin,
                "activa": True,
            },
        )

        self.stdout.write(self.style.SUCCESS(
            f"Campaña Black Friday {'creada' if bf_created else 'ya existía'} (id={black_friday.id})"
        ))
        self.stdout.write(self.style.SUCCESS(
            f"Campaña de Prueba {'creada' if cp_created else 'ya existía'} (id={camp_prueba.id})"
        ))

        # ===============================
        # 2) Seleccionar productos
        # ===============================
        productos = list(
            Producto.objects.filter(estado=True).order_by("id")
        )

        total_productos = len(productos)
        if total_productos == 0:
            self.stdout.write(self.style.ERROR("No hay productos activos para asignar descuentos."))
            return

        # Queremos al menos 20 productos para Black Friday
        n_black_friday = min(20, total_productos)

        # Toma una muestra aleatoria (o los primeros si hay pocos)
        productos_bf = random.sample(productos, n_black_friday) if total_productos >= n_black_friday else productos

        # Para la campaña de prueba, usa otra muestra (puede solaparse, no pasa nada)
        n_prueba = min(10, total_productos)  # puedes subir este número si quieres más
        productos_prueba = random.sample(productos, n_prueba)

        # ===============================
        # 3) Asignar descuentos a Black Friday
        # ===============================
        creados_bf = 0
        for p in productos_bf:
            # % aleatorio entre 20% y 60%
            porcentaje = Decimal(random.choice([20, 25, 30, 35, 40, 50, 60]))

            descuento, created = Descuento.objects.get_or_create(
                campaña=black_friday,
                producto=p,
                defaults={
                    "porcentaje": porcentaje,
                    "activo": True,
                },
            )
            if created:
                creados_bf += 1

        self.stdout.write(self.style.SUCCESS(
            f"Asignados {creados_bf} descuentos a productos en la campaña Black Friday (mínimo 20 si había suficientes productos)."
        ))

        # ===============================
        # 4) Asignar descuentos a Campaña de Prueba
        # ===============================
        creados_cp = 0
        for p in productos_prueba:
            # % aleatorio entre 5% y 25%
            porcentaje = Decimal(random.choice([5, 10, 15, 20, 25]))

            descuento, created = Descuento.objects.get_or_create(
                campaña=camp_prueba,
                producto=p,
                defaults={
                    "porcentaje": porcentaje,
                    "activo": True,
                },
            )
            if created:
                creados_cp += 1

        self.stdout.write(self.style.SUCCESS(
            f"Asignados {creados_cp} descuentos a productos en la Campaña de Prueba."
        ))

        self.stdout.write(self.style.SUCCESS("Seeder de campañas de descuento ejecutado correctamente."))
