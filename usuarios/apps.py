# usuarios/apps.py
from django.apps import AppConfig
from django.db.models.signals import post_migrate

class UsuariosConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'usuarios'

    def ready(self):
        post_migrate.connect(crear_roles_predefinidos, sender=self)

def crear_roles_predefinidos(sender, **kwargs):
    from django.contrib.auth.models import Group, Permission
    from django.contrib.contenttypes.models import ContentType

    roles = ['Superadmin', 'Administrador', 'Vendedor', 'Cliente']
    for nombre in roles:
        Group.objects.get_or_create(name=nombre)

    # (Opcional) Ejemplo de permisos mínimos para Cliente:
    # Ajusta los modelos a los de tu app (Pedido, Direccion, etc.)
    try:
        from pedidos.models import Pedido
        from usuarios.models import Usuario  # si necesitas permisos de perfil
        cliente_group, _ = Group.objects.get_or_create(name='Cliente')

        perms = []
        for model in (Pedido,):
            ct = ContentType.objects.get_for_model(model)
            # view/add pedido (compra), NO delete/update por defecto
            perms += list(Permission.objects.filter(
                content_type=ct, codename__in=[f'view_{model._meta.model_name}',
                                               f'add_{model._meta.model_name}']
            ))

        cliente_group.permissions.set(perms)  # o .add(*perms) si quieres acumular
    except Exception:
        # Si los modelos aún no existen en esta fase de migrate, simplemente omite.
        pass
