# ventas/management/commands/train_ventas_model.py
from django.core.management.base import BaseCommand

from ventas.ml.model import train_monthly_sales_model


class Command(BaseCommand):
    help = "Entrena el modelo de IA para predicción de ventas mensuales."

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("🤖 Entrenando modelo de ventas mensuales..."))
        result = train_monthly_sales_model(min_months=6)

        if not result.get("ok"):
            self.stdout.write(self.style.ERROR(f"❌ No se pudo entrenar: {result.get('reason')}"))
            return

        self.stdout.write(self.style.SUCCESS("✅ Modelo entrenado correctamente"))
        self.stdout.write(
            f"  Archivo: {result['model_path']}\n"
            f"  Muestras usadas: {result['n_samples']}\n"
            f"  Rango: {result['first_month']}/{result['first_year']} "
            f"-> {result['last_month']}/{result['last_year']}"
        )
