from __future__ import annotations
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.utils import timezone

User = get_user_model()

ROLES = ["Superadmin", "Administrador", "Vendedor", "Cliente"]

def ensure_group(name: str) -> Group:
    group, _ = Group.objects.get_or_create(name=name)
    return group

def ensure_user(username: str, email: str, password: str, **extra_fields) -> User:
    user, created = User.objects.get_or_create(username=username, defaults={
        "email": email,
        **extra_fields,
    })
    if created:
        user.set_password(password)
        user.save(update_fields=["password"])
    else:
        # Si ya existe, garantizamos algunos campos clave sin romper datos previos
        updates = {}
        if email and user.email != email:
            user.email = email
            updates["email"] = email
        # No forzamos password si ya existe; usa --force-password si quieres
        if updates:
            user.save(update_fields=list(updates.keys()))
    return user

class Command(BaseCommand):
    help = "Siembra roles + 1 admin + 5 vendedores para el e-commerce."

    def add_arguments(self, parser):
        parser.add_argument("--admin-username", default="admin",
                            help="Username del superadmin (default: admin)")
        parser.add_argument("--admin-email", default="admin@example.com",
                            help="Email del superadmin (default: admin@example.com)")
        parser.add_argument("--password", default="Admin1234!",
                            help="Password por defecto para admin y vendedores (default: Admin1234!)")
        parser.add_argument("--vendor-prefix", default="vendedor",
                            help="Prefijo para usernames de vendedores (default: vendedor)")
        parser.add_argument("--vendors", type=int, default=5,
                            help="Cantidad de vendedores a crear (default: 5)")
        parser.add_argument("--force-password", action="store_true",
                            help="Forzar reseteo de password en cuentas existentes.")
        parser.add_argument("--reset-vendors", action="store_true",
                            help="Eliminar vendedores con el prefijo antes de crear.")

    @transaction.atomic
    def handle(self, *args, **opts):
        admin_username = opts["admin_username"]
        admin_email = opts["admin_email"]
        password = opts["password"]
        vendor_prefix = opts["vendor_prefix"]
        vendors_count = max(1, opts["vendors"])
        force_password = opts["force_password"]
        reset_vendors = opts["reset_vendors"]

        # 1) Roles
        self.stdout.write(self.style.NOTICE("Creando/asegurando roles..."))
        groups = {name: ensure_group(name) for name in ROLES}

        # 2) Admin
        self.stdout.write(self.style.NOTICE("Creando/asegurando superadmin..."))
        admin = ensure_user(
            username=admin_username,
            email=admin_email,
            password=password,
            first_name="Super",
            last_name="Admin",
            ci="ADM-000000",
            activo=True,
            is_staff=True,
            is_superuser=True,
            fecha_ingreso=timezone.now().date(),
        )
        # Asignar grupo Superadmin
        admin.groups.add(groups["Superadmin"])
        # Forzar password si se solicitó
        if force_password:
            admin.set_password(password)
            admin.save(update_fields=["password"])

        # 3) Vendedores
        if reset_vendors:
            qs = User.objects.filter(username__startswith=f"{vendor_prefix}")
            deleted = qs.count()
            qs.delete()
            self.stdout.write(self.style.WARNING(f"Eliminados {deleted} vendedores previos con prefijo '{vendor_prefix}'"))

        self.stdout.write(self.style.NOTICE(f"Creando/asegurando {vendors_count} vendedores..."))
        for i in range(1, vendors_count + 1):
            uname = f"{vendor_prefix}{i:02d}"
            email = f"{uname}@example.com"
            vendedor = ensure_user(
                username=uname,
                email=email,
                password=password,
                first_name="Vendedor",
                last_name=f"{i:02d}",
                ci=f"VEN-{i:06d}",
                activo=True,
                is_staff=True,          # tienen acceso al admin si quieres gestionar pedidos
                is_superuser=False,
                fecha_ingreso=timezone.now().date(),
            )
            if force_password:
                vendedor.set_password(password)
                vendedor.save(update_fields=["password"])

            vendedor.groups.add(groups["Vendedor"])

        # 4) Mensaje final
        self.stdout.write(self.style.SUCCESS("✅ Seeder completado."))
        self.stdout.write(self.style.SUCCESS(f"   Superadmin: {admin_username} / {admin_email}"))
        self.stdout.write(self.style.SUCCESS(f"   Vendedores: {vendors_count} creados/asegurados con prefijo '{vendor_prefix}'"))
        self.stdout.write(self.style.WARNING("   ⚠ En producción cambia las contraseñas de inmediato."))
