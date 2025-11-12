# ventas/models.py
from django.db import models
from django.contrib.auth import get_user_model
from decimal import Decimal
from cloudinary.models import CloudinaryField
from productos.models import Producto
from django.utils import timezone
User = get_user_model()


# ========== 1) Tipos de Pago ==========
class TipoPago(models.Model):
    nombre = models.CharField(max_length=50)
    imagen = CloudinaryField('imagen', blank=True, null=True)

    def __str__(self):
        return self.nombre


# ========== 2) Carrito ==========
class Carrito(models.Model):
    ESTADO_CHOICES = [
        ('activo', 'Activo'),
        ('confirmado', 'Confirmado'),
        ('abandonado', 'Abandonado'),
    ]

    usuario = models.ForeignKey(User, on_delete=models.CASCADE, related_name='carritos')
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='activo')

    # Subtotal estimado (ya contemplando precios con campañas vigentes si tu lógica lo hace en serializers)
    total_estimado = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    # Cupón aplicado (opcional) + cuánto descuenta sobre el subtotal
    cupon = models.ForeignKey('Cupon', null=True, blank=True, on_delete=models.SET_NULL)
    descuento_aplicado = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    class Meta:
        ordering = ['-fecha_actualizacion']

    def __str__(self):
        return f"Carrito de {self.usuario} - {self.estado}"


# ========== 3) Ítems del Carrito ==========
class ItemCarrito(models.Model):
    carrito = models.ForeignKey(Carrito, on_delete=models.CASCADE, related_name='items')
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.PositiveIntegerField(default=1)

    class Meta:
        unique_together = ('carrito', 'producto')


# ========== 4) Venta (pedido confirmado) ==========
class Venta(models.Model):
    usuario = models.ForeignKey(User, on_delete=models.CASCADE)
    fecha_venta = models.DateTimeField(auto_now_add=True)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    tipo_pago = models.ForeignKey(TipoPago, on_delete=models.SET_NULL, null=True)
    estado = models.CharField(max_length=20, choices=[
        ('pendiente', 'Pendiente'),
        ('pagado', 'Pagado'),
        ('fallido', 'Fallido'),
    ], default='pendiente')
    referencia_pago = models.CharField(max_length=100, blank=True, null=True)

    def __str__(self):
        return f"Venta #{self.id} - {self.usuario}"


# ========== 5) Detalle de Venta ==========
class DetalleVenta(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name='detalles_venta')
    cantidad = models.PositiveIntegerField()
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)


# ========== 6) Factura ==========
class Factura(models.Model):
    venta = models.OneToOneField(Venta, on_delete=models.CASCADE, related_name='factura')
    numero_factura = models.CharField(max_length=50, unique=True)
    fecha_emision = models.DateTimeField(auto_now_add=True)
    archivo_pdf_url = models.URLField()
    enviado_por_correo = models.BooleanField(default=False)

    def __str__(self):
        return f'Factura #{self.numero_factura} - {self.venta.usuario}'


# ========== 7) Comandos de voz ==========
class ComandoVoz(models.Model):
    usuario = models.ForeignKey(User, on_delete=models.CASCADE)
    texto_original = models.TextField()
    interpretacion = models.TextField(blank=True, null=True)
    accion_sugerida = models.CharField(max_length=100, blank=True, null=True)
    fecha = models.DateTimeField(auto_now_add=True)


# ========== 8) Campañas de descuento por producto ==========
class CampañaDescuento(models.Model):
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, null=True)
    fecha_inicio = models.DateTimeField()
    fecha_fin = models.DateTimeField()
    activa = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre} ({self.fecha_inicio.date()} - {self.fecha_fin.date()})"


class Descuento(models.Model):
    campaña = models.ForeignKey(
        CampañaDescuento,
        on_delete=models.CASCADE,
        related_name='descuentos'
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.CASCADE,
        related_name='descuentos'
    )
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2)
    activo = models.BooleanField(default=True)

    class Meta:
        unique_together = ('campaña', 'producto')

    def __str__(self):
        return f"{self.porcentaje}% en {self.producto.nombre} - Campaña: {self.campaña.nombre}"


# ========== 8.5) Segmentos de clientes (para cupones) ==========
class Segmento(models.Model):
    """
    Criterios soportados (ejemplos):
      {
        "orders_count__eq": 0,
        "orders_count__gte": 3,
        "total_spent__gte": 500,
        "days_since_last_purchase__gte": 60
      }
    """
    nombre = models.CharField(max_length=80, unique=True)
    criterios = models.JSONField(default=dict, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['nombre'])]

    def __str__(self):
        return self.nombre


# ========== 9) Cupones (en el mismo módulo ventas) ==========
# ventas/models.py
from decimal import Decimal

from django.conf import settings
from django.db import models

from cloudinary.models import CloudinaryField
from productos.models import Producto
from usuarios.models import Usuario  # 👈 tu modelo real

User = Usuario  # para anotaciones/ayuda; las FKs usan settings.AUTH_USER_MODEL


# ========== 1) Tipos de Pago ==========
class TipoPago(models.Model):
    nombre = models.CharField(max_length=50)
    imagen = CloudinaryField('imagen', blank=True, null=True)

    def __str__(self):
        return self.nombre


# ========== 2) Carrito ==========
class Carrito(models.Model):
    ESTADO_CHOICES = [
        ('activo', 'Activo'),
        ('confirmado', 'Confirmado'),
        ('abandonado', 'Abandonado'),
    ]

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='carritos')
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='activo')

    total_estimado = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    cupon = models.ForeignKey('Cupon', null=True, blank=True, on_delete=models.SET_NULL)
    descuento_aplicado = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    class Meta:
        ordering = ['-fecha_actualizacion']

    def __str__(self):
        return f"Carrito de {self.usuario} - {self.estado}"


# ========== 3) Ítems del Carrito ==========
class ItemCarrito(models.Model):
    carrito = models.ForeignKey(Carrito, on_delete=models.CASCADE, related_name='items')
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.PositiveIntegerField(default=1)

    class Meta:
        unique_together = ('carrito', 'producto')


# ========== 4) Venta (pedido confirmado) ==========
class Venta(models.Model):
    usuario = models.ForeignKey(User, on_delete=models.CASCADE)
    fecha_venta = models.DateTimeField(default=timezone.now)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    tipo_pago = models.ForeignKey(TipoPago, on_delete=models.SET_NULL, null=True)

    # === ESTADO DE PAGO (lo que ya tenías) ===
    ESTADO_PAGO_CHOICES = [
        ('pendiente', 'Pendiente'),
        ('pagado', 'Pagado'),
        ('fallido', 'Fallido'),
    ]
    estado = models.CharField(max_length=20, choices=ESTADO_PAGO_CHOICES, default='pendiente', db_index=True)
    referencia_pago = models.CharField(max_length=100, blank=True, null=True)

    # === ESTADO DE ENVÍO (nuevo atributo) ===
    FULFILLMENT_CHOICES = [
        ('preparando', 'Preparando'),
        ('enviado', 'Enviado'),
        ('entregado', 'Entregado'),
        ('devuelto', 'Devuelto'),
        ('cancelado', 'Cancelado'),
    ]
    fulfillment_status = models.CharField(
        max_length=20, choices=FULFILLMENT_CHOICES, default='preparando', db_index=True
    )

    # Timestamps útiles (opcionales)
    envio_fecha_envio = models.DateTimeField(blank=True, null=True)
    envio_fecha_entrega = models.DateTimeField(blank=True, null=True)

    # Tracking/courier opcional (si te sirve)
    envio_courier = models.CharField(max_length=80, blank=True, null=True)
    envio_tracking = models.CharField(max_length=120, blank=True, null=True)

    def __str__(self):
        return f"Venta #{self.id} - {self.usuario}"

# ========== 5) Detalle de Venta ==========
class DetalleVenta(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name='detalles_venta')
    cantidad = models.PositiveIntegerField()
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)


# ========== 6) Factura ==========
class Factura(models.Model):
    venta = models.OneToOneField(Venta, on_delete=models.CASCADE, related_name='factura')
    numero_factura = models.CharField(max_length=50, unique=True)
    fecha_emision = models.DateTimeField(auto_now_add=True)
    archivo_pdf_url = models.URLField()
    enviado_por_correo = models.BooleanField(default=False)

    def __str__(self):
        return f'Factura #{self.numero_factura} - {self.venta.usuario}'


# ========== 7) Comandos de voz ==========
class ComandoVoz(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    texto_original = models.TextField()
    interpretacion = models.TextField(blank=True, null=True)
    accion_sugerida = models.CharField(max_length=100, blank=True, null=True)
    fecha = models.DateTimeField(auto_now_add=True)


# ========== 8) Campañas de descuento por producto ==========
class CampañaDescuento(models.Model):
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, null=True)
    fecha_inicio = models.DateTimeField()
    fecha_fin = models.DateTimeField()
    activa = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre} ({self.fecha_inicio.date()} - {self.fecha_fin.date()})"


class Descuento(models.Model):
    campaña = models.ForeignKey(
        CampañaDescuento,
        on_delete=models.CASCADE,
        related_name='descuentos'
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.CASCADE,
        related_name='descuentos'
    )
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2)
    activo = models.BooleanField(default=True)

    class Meta:
        unique_together = ('campaña', 'producto')

    def __str__(self):
        return f"{self.porcentaje}% en {self.producto.nombre} - Campaña: {self.campaña.nombre}"


# ========== 8.5) Segmentos de clientes ==========
class Segmento(models.Model):
    """
    Criterios soportados (ejemplos):
      {
        "orders_count__eq": 0,
        "orders_count__gte": 3,
        "total_spent__gte": 500,
        "days_since_last_purchase__gte": 60
      }
    """
    nombre = models.CharField(max_length=80, unique=True)
    criterios = models.JSONField(default=dict, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['nombre'])]

    def __str__(self):
        return self.nombre


# ========== 9) Cupones ==========
class Cupon(models.Model):
    TIPO = (('percent', '%OFF'), ('fixed', 'Monto'), ('shipping', 'Envio'))
    ALCANCE = (('global', 'Global'), ('allowlist', 'Solo asignados'))

    codigo = models.CharField(max_length=40, unique=True, db_index=True)
    tipo = models.CharField(max_length=10, choices=TIPO)
    # ✅ fix: DecimalField NO usa max_length
    valor = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)  # % o monto
    fecha_inicio = models.DateTimeField(null=True, blank=True)
    fecha_fin = models.DateTimeField(null=True, blank=True)
    minimo_compra = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    usos_maximos = models.PositiveIntegerField(null=True, blank=True)          # límite global
    usos_por_usuario = models.PositiveIntegerField(null=True, blank=True, default=1)
    activo = models.BooleanField(default=True)

    alcance = models.CharField(max_length=10, choices=ALCANCE, default='global')
    usuarios_permitidos = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='cupones_asignados')

    # segmentos: si hay alguno, el usuario debe cumplir al menos uno.
    segmentos = models.ManyToManyField(Segmento, blank=True, related_name='cupones')

    # 👇 NUEVO: si True, el usuario debe “canjear” para poseerlo antes de aplicar
    requiere_canje = models.BooleanField(default=True)

    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['codigo'])]

    def __str__(self):
        return self.codigo

    # ---- Helpers opcionales ----
    def total_usos(self) -> int:
        return self.usos.count()

    def usos_de(self, usuario: User) -> int:
        return self.usos.filter(usuario=usuario).count()

    def esta_activo_y_vigente(self) -> bool:
        from django.utils import timezone
        if not self.activo:
            return False
        now = timezone.now()
        if self.fecha_inicio and now < self.fecha_inicio:
            return False
        if self.fecha_fin and now > self.fecha_fin:
            return False
        if self.usos_maximos is not None and self.total_usos() >= self.usos_maximos:
            return False
        return True

    def permitido_para(self, usuario: User) -> bool:
        if self.alcance == 'global':
            return True
        return self.usuarios_permitidos.filter(pk=usuario.pk).exists()


class UsoCupon(models.Model):
    cupon = models.ForeignKey(Cupon, on_delete=models.CASCADE, related_name='usos')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='usos_cupon')
    venta = models.OneToOneField(Venta, on_delete=models.CASCADE, related_name='uso_cupon')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['cupon', 'usuario'])]


# ========== 10) Propiedad de cupones (tras canjear/asignar) ==========
class UserCupon(models.Model):
    ESTADOS = (
        ('disponible', 'Disponible'),
        ('usado', 'Usado'),
        ('revocado', 'Revocado'),
        ('expirado', 'Expirado'),
    )
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cupones_propios')
    cupon = models.ForeignKey(Cupon, on_delete=models.CASCADE, related_name='propiedades')
    estado = models.CharField(max_length=20, choices=ESTADOS, default='disponible')
    creado = models.DateTimeField(auto_now_add=True)
    usado_en = models.OneToOneField(Venta, null=True, blank=True, on_delete=models.SET_NULL, related_name='user_cupon')
    expiracion = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('usuario', 'cupon')
        indexes = [models.Index(fields=['usuario', 'estado'])]

    def __str__(self):
        return f'{self.usuario} - {self.cupon.codigo} ({self.estado})'
