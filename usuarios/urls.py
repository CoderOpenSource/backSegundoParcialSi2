from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import (
    LoginView,
    UsuarioViewSet,
    logout_view,
    GroupViewSet,
    PermissionViewSet,
    RegistroClienteManualView,
    VerificarCodigoView,
    ReenviarCodigoView,
    EliminarRegistroPendienteView,
ActualizarFCMTokenView,
BitacoraViewSet, MeView,
PasswordResetConfirmView,
PasswordResetRequestView
)

router = DefaultRouter()
router.register(r'usuarios', UsuarioViewSet, basename='usuarios')
router.register(r'roles', GroupViewSet, basename='roles')
router.register('permisos', PermissionViewSet)
router.register(r'bitacora', BitacoraViewSet, basename='bitacora')

urlpatterns = [
    # Endpoint personalizado ANTES del router para evitar conflictos
    path('registro/cliente/', RegistroClienteManualView.as_view(), name='registro-cliente'),

    path('verificar-codigo/', VerificarCodigoView.as_view(), name='verificar-codigo'),
    path('reenviar-codigo/', ReenviarCodigoView.as_view(), name='reenviar-codigo'),
    path('eliminar-registro/', EliminarRegistroPendienteView.as_view(), name='eliminar-registro'),
# urls.py
path('actualizar-fcm/', ActualizarFCMTokenView.as_view(), name='actualizar-fcm'),

    # 🔐 RECUPERAR CONTRASEÑA
    path('password/solicitar-reset/', PasswordResetRequestView.as_view(), name='password-solicitar-reset'),
    path('password/confirmar-reset/', PasswordResetConfirmView.as_view(), name='password-confirmar-reset'),

    # Otros endpoints
    *router.urls,
    path('me/', MeView.as_view(), name='me'),
    path('login/', LoginView.as_view(), name='login'),
    path('logout/', logout_view, name='logout'),
]
