from django.urls import path
from .views import NotificacionesUsuarioView, ReportarPagoFallidoView

urlpatterns = [
    path('mis-notificaciones/', NotificacionesUsuarioView.as_view(), name='mis-notificaciones'),
    path('notificaciones/pago-fallido/', ReportarPagoFallidoView.as_view(), name='notificaciones-pago-fallido'),

]
