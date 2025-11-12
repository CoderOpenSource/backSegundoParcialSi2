# ventas/serializers.py
import uuid
from decimal import Decimal
from django.db import transaction
from rest_framework import serializers

from usuarios.models import Usuario                     # 👈 tu modelo real
from usuarios.serializers import UsuarioSerializer
from productos.models import Producto, MovimientoInventario, Stock
from productos.serializers import ProductoSerializer
from ventas.utils.pdf_generator import generar_y_subir_pdf
from utils.email_utils import enviar_factura_por_correo
from ventas.utils.notificaciones import enviar_notificacion_stock_bajo

from .models import (
    TipoPago, Carrito, ItemCarrito, Venta, DetalleVenta, Factura,
    CampañaDescuento, Descuento, Segmento, Cupon, UsoCupon, UserCupon  # 👈 NUEVO: UserCupon
)

# Services de cupones
from .services import (
    validar_cupon_para_usuario,
    calcular_descuento_sobre_subtotal,
    CuponError,
)


# ===================== Tipos de pago =====================
class TipoPagoSerializer(serializers.ModelSerializer):
    imagen = serializers.ImageField(required=False, allow_null=True, write_only=True)
    imagen_url = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = TipoPago
        fields = '__all__'

    def get_imagen_url(self, obj):
        return obj.imagen.url if obj.imagen else None


# ===================== Segmentos =====================
class SegmentoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Segmento
        fields = ['id', 'nombre', 'criterios', 'activo', 'creado']
        read_only_fields = ['creado']


# ===================== Carrito =====================
class CarritoSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.get_full_name', read_only=True)
    cupon = serializers.PrimaryKeyRelatedField(read_only=True)
    descuento_aplicado = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Carrito
        fields = [
            'id', 'usuario', 'usuario_nombre', 'fecha_actualizacion',
            'estado', 'total_estimado', 'cupon', 'descuento_aplicado'
        ]


# ===================== Ítems de carrito =====================
class ItemCarritoSerializer(serializers.ModelSerializer):
    producto = ProductoSerializer(read_only=True)
    producto_id = serializers.PrimaryKeyRelatedField(
        queryset=Producto.objects.all(), write_only=True, source='producto'
    )

    class Meta:
        model = ItemCarrito
        fields = ['id', 'producto', 'producto_id', 'cantidad']

    def create(self, validated_data):
        request = self.context['request']
        user = request.user
        producto = validated_data['producto']
        cantidad = validated_data['cantidad']

        try:
            stock = producto.stock.cantidad_actual
        except Stock.DoesNotExist:
            raise serializers.ValidationError({"detalle": "Este producto no tiene stock registrado."})

        if cantidad > stock:
            raise serializers.ValidationError({"detalle": f"Solo hay {stock} unidades disponibles."})

        with transaction.atomic():
            carrito, _ = Carrito.objects.get_or_create(
                usuario=user, estado='activo', defaults={'total_estimado': Decimal('0.00')}
            )

            item, created = ItemCarrito.objects.get_or_create(
                carrito=carrito, producto=producto, defaults={'cantidad': cantidad}
            )
            if not created:
                total_cantidad = item.cantidad + cantidad
                if total_cantidad > stock:
                    raise serializers.ValidationError({
                        "detalle": f"Solo hay {stock} unidades disponibles. Ya tienes {item.cantidad} en tu carrito."
                    })
                item.cantidad = total_cantidad
                item.save()

            # Precio final (si tu Producto.get_precio_con_descuento ya contempla campañas)
            precio_final = producto.get_precio_con_descuento()
            carrito.total_estimado += Decimal(str(precio_final)) * cantidad
            carrito.save(update_fields=['total_estimado', 'fecha_actualizacion'])

        return item

    def update(self, instance, validated_data):
        nueva_cantidad = validated_data.get('cantidad', instance.cantidad)
        producto = instance.producto

        try:
            stock = producto.stock.cantidad_actual
        except Stock.DoesNotExist:
            raise serializers.ValidationError({"detalle": "Este producto no tiene stock registrado."})

        if nueva_cantidad > stock:
            raise serializers.ValidationError({"detalle": f"Solo hay {stock} unidades disponibles."})

        with transaction.atomic():
            precio_unitario = producto.get_precio_con_descuento()
            carrito = instance.carrito

            # Restar total anterior
            carrito.total_estimado -= Decimal(str(precio_unitario)) * instance.cantidad

            # Actualizar cantidad
            instance.cantidad = nueva_cantidad
            instance.save()

            # Sumar nuevo total
            carrito.total_estimado += Decimal(str(precio_unitario)) * nueva_cantidad
            carrito.save(update_fields=['total_estimado', 'fecha_actualizacion'])

        return instance


# ===================== Detalle de venta =====================
class DetalleVentaSerializer(serializers.ModelSerializer):
    producto = ProductoSerializer(read_only=True)

    class Meta:
        model = DetalleVenta
        fields = ['id', 'producto', 'cantidad', 'precio_unitario']


# ===================== Factura =====================
class FacturaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Factura
        fields = ['numero_factura', 'fecha_emision', 'archivo_pdf_url', 'enviado_por_correo']

# ===================== Venta =====================
from decimal import Decimal


class VentaSerializer(serializers.ModelSerializer):
    # Solo lectura (nested)
    usuario = UsuarioSerializer(read_only=True)
    detalles = DetalleVentaSerializer(many=True, read_only=True)
    factura = FacturaSerializer(read_only=True)
    tipo_pago = TipoPagoSerializer(read_only=True)

    # Escritura por PK
    tipo_pago_id = serializers.PrimaryKeyRelatedField(
        queryset=TipoPago.objects.all(), source='tipo_pago', write_only=True
    )

    # Opcional
    referencia_pago = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Venta
        fields = [
            'id', 'usuario', 'fecha_venta', 'total',
            'tipo_pago', 'tipo_pago_id',
            # === Pago ===
            'estado', 'referencia_pago',
            # === Fulfillment (nuevo) ===
            'fulfillment_status',
            'envio_fecha_envio', 'envio_fecha_entrega',
            'envio_courier', 'envio_tracking',
            # Detalles/factura
            'detalles', 'factura',
        ]
        read_only_fields = (
            'id', 'usuario', 'fecha_venta', 'total',
            'tipo_pago',
            # No se setean desde create/update genérico
            'estado', 'fulfillment_status',
            'envio_fecha_envio', 'envio_fecha_entrega',
            'envio_courier', 'envio_tracking',
            'detalles', 'factura'
        )

    def create(self, validated_data):
        # 🔎 Inicio: qué validó DRF
        request = self.context['request']
        user = request.user
        print("\n====== [VentaSerializer.create] INICIO ======")
        print("validated_data:", validated_data)
        print("Usuario autenticado:", getattr(user, "id", None), getattr(user, "username", None))

        # ⚠️ OJO: si 'tipo_pago_id' no llegó, aquí revienta por KeyError
        try:
            tipo_pago = validated_data['tipo_pago']
        except KeyError:
            print("❌ 'tipo_pago' no está en validated_data (revisa que envíes 'tipo_pago_id').")
            raise
        referencia = validated_data.get('referencia_pago', None)
        print("tipo_pago:", tipo_pago)
        print("referencia_pago:", referencia)

        try:
            with transaction.atomic():
                # Carrito activo
                carrito = Carrito.objects.filter(usuario=user, estado='activo').first()
                print("Carrito activo:", carrito)
                if not carrito:
                    print("❌ No hay carrito activo para el usuario:", user)
                    raise serializers.ValidationError("No hay carrito activo.")

                print("Total estimado del carrito:", getattr(carrito, "total_estimado", None))
                print("Items en carrito:", carrito.items.count())

                # Validar stock
                errores_stock = []
                for item in carrito.items.select_related('producto'):
                    stock_actual = item.producto.stock.cantidad_actual
                    print(f"[Stock] {item.producto.nombre} -> actual={stock_actual} | pedido={item.cantidad}")
                    if stock_actual < item.cantidad:
                        errores_stock.append(
                            f"El producto '{item.producto.nombre}' solo tiene {stock_actual} unidades disponibles."
                        )
                if errores_stock:
                    print("❌ Errores de stock:", errores_stock)
                    raise serializers.ValidationError({"stock": errores_stock})

                # Crear venta base (el TOTAL lo pone el backend)
                print("Creando venta base…")
                venta = Venta.objects.create(
                    usuario=user,
                    tipo_pago=tipo_pago,
                    total=Decimal(str(carrito.total_estimado)),
                    referencia_pago=referencia,
                    estado='pagado' if referencia else 'pendiente'
                )
                print("✅ Venta creada. ID:", venta.id, "Total:", venta.total, "Estado:", venta.estado)

                # Detalles, movimientos y stock
                for item in carrito.items.select_related('producto'):
                    print(f"Creando DetalleVenta para {item.producto.nombre} x{item.cantidad}")
                    DetalleVenta.objects.create(
                        venta=venta,
                        producto=item.producto,
                        cantidad=item.cantidad,
                        precio_unitario=item.producto.precio_unitario
                    )

                    stock = item.producto.stock
                    stock.cantidad_actual -= item.cantidad
                    stock.save()
                    print(f"Stock actualizado {item.producto.nombre} -> {stock.cantidad_actual}")

                    if stock.cantidad_actual <= stock.punto_reorden:
                        print(f"⚠️ Stock bajo para {item.producto.nombre}, enviando notificación…")
                        enviar_notificacion_stock_bajo(item.producto)

                    MovimientoInventario.objects.create(
                        producto=item.producto,
                        tipo='salida',
                        cantidad=item.cantidad,
                        descripcion=f"Venta #{venta.id}",
                        usuario=user
                    )
                    print(f"MovimientoInventario creado para {item.producto.nombre}")

                # Cupones (si hay)
                if getattr(carrito, 'cupon_id', None):
                    cupon = carrito.cupon
                    print("Revalidando cupón:", cupon)
                    try:
                        validar_cupon_para_usuario(cupon, user)
                        subtotal = Decimal(str(venta.total))
                        descuento = calcular_descuento_sobre_subtotal(cupon, subtotal)
                        nuevo_total = subtotal - descuento
                        if nuevo_total < 0:
                            nuevo_total = Decimal('0.00')
                        print(f"Cupón OK. Subtotal={subtotal} Descuento={descuento} Nuevo total={nuevo_total}")

                        venta.total = nuevo_total
                        venta.save(update_fields=['total'])

                        UsoCupon.objects.create(cupon=cupon, usuario=user, venta=venta)
                        print("UsoCupon registrado.")

                        if cupon.requiere_canje:
                            uc = (UserCupon.objects
                                  .filter(usuario=user, cupon=cupon, estado='disponible')
                                  .select_for_update().first())
                            print("UserCupon seleccionado:", uc)
                            if uc:
                                uc.estado = 'usado'
                                uc.usado_en = venta
                                uc.save(update_fields=['estado', 'usado_en'])
                                print("UserCupon marcado como usado.")

                        carrito.cupon = None
                        carrito.descuento_aplicado = Decimal('0.00')
                        carrito.save(update_fields=['cupon', 'descuento_aplicado'])
                        print("Carrito: cupón limpiado.")
                    except Exception as e:
                        print("⚠️ Cupón inválido o ya no disponible. Motivo:", str(e))

                # Cerrar carrito
                carrito.estado = 'confirmado'
                carrito.save(update_fields=['estado'])
                print("Carrito confirmado. Borrando items…")
                borrados = carrito.items.all().delete()
                print("Items borrados:", borrados)

                # Factura
                numero_factura = f"F-{uuid.uuid4().hex[:10].upper()}"
                factura = Factura.objects.create(
                    venta=venta,
                    numero_factura=numero_factura,
                    enviado_por_correo=False
                )
                print("Factura creada:", factura.numero_factura)

                url_pdf = generar_y_subir_pdf(venta, factura)
                print("PDF generado/subido. URL:", url_pdf)
                factura.archivo_pdf_url = url_pdf
                factura.save(update_fields=['archivo_pdf_url'])

                enviar_factura_por_correo(
                    destinatario=user.email,
                    nombre_cliente=user.get_full_name(),
                    numero_factura=factura.numero_factura,
                    url_pdf=url_pdf
                )
                factura.enviado_por_correo = True
                factura.save(update_fields=['enviado_por_correo'])
                print("Factura enviada por correo a:", user.email)

                print("====== [VentaSerializer.create] FIN OK ======\n")
                return venta

        except Exception as e:
            import traceback
            print("❌ EXCEPCIÓN en VentaSerializer.create:", repr(e))
            traceback.print_exc()
            print("====== [VentaSerializer.create] FIN CON ERROR ======\n")
            # Relevanta la excepción para que DRF devuelva el 400/500 correcto
            raise


from django.db import transaction
from django.utils import timezone
from .models import CampañaDescuento
from .utils.notificaciones import enviar_notificacion_campaña_activa, dentro_vigencia

from django.utils import timezone
from django.db import transaction
from rest_framework import serializers

from ventas.models import CampañaDescuento
from ventas.utils.notificaciones import enviar_notificacion_campaña_activa, dentro_vigencia

class CampañaDescuentoSerializer(serializers.ModelSerializer):
    class Meta:
        model = CampañaDescuento
        fields = '__all__'

    def validate(self, attrs):
        inicio = attrs.get('fecha_inicio', getattr(self.instance, 'fecha_inicio', None))
        fin = attrs.get('fecha_fin', getattr(self.instance, 'fecha_fin', None))

        print(f"[CDS.validate][IN] inicio={inicio} fin={fin} instance_id={getattr(self.instance, 'id', None)}")
        if inicio and fin and fin < inicio:
            print("[CDS.validate][ERR] fecha_fin < fecha_inicio")
            raise serializers.ValidationError("fecha_fin debe ser >= fecha_inicio.")
        print("[CDS.validate][OK]")
        return attrs

    def _should_notify(self, before: CampañaDescuento | None, after: CampañaDescuento) -> bool:
        """
        Notifica cuando:
          - (create) after activa y vigente
          - (update) pasa de inactiva->activa y vigente
          - (update) cambian fechas y queda vigente estando activa
        """
        now = timezone.now()
        if before is None:
            vigente = dentro_vigencia(after, now)
            print(f"[CDS._should_notify][CREATE] after(id={after.id}) activa={after.activa} "
                  f"rango=({after.fecha_inicio} -> {after.fecha_fin}) vigente={vigente}")
            return vigente

        became_active = (not before.activa) and after.activa
        dates_changed = (before.fecha_inicio != after.fecha_inicio or
                         before.fecha_fin != after.fecha_fin)
        vigente = dentro_vigencia(after, now)

        print(
            "[CDS._should_notify][UPDATE] "
            f"before(id={before.id}) activa={before.activa} rango=({before.fecha_inicio} -> {before.fecha_fin}) | "
            f"after(id={after.id}) activa={after.activa} rango=({after.fecha_inicio} -> {after.fecha_fin}) | "
            f"became_active={became_active} dates_changed={dates_changed} vigente={vigente}"
        )

        decision = bool(vigente and (became_active or (after.activa and dates_changed)))
        print(f"[CDS._should_notify][DECISION] -> {decision}")
        return decision

    def create(self, validated_data):
        print(f"[CDS.create][IN] data={validated_data}")
        before = None
        obj = super().create(validated_data)
        print(f"[CDS.create][CREATED] id={obj.id} activa={obj.activa} rango=({obj.fecha_inicio} -> {obj.fecha_fin})")

        if self._should_notify(before, obj):
            print(f"[CDS.create][NOTIFY] programando on_commit -> campaña_id={obj.id}")
            transaction.on_commit(lambda: enviar_notificacion_campaña_activa(obj))
        else:
            print("[CDS.create][NOTIFY] skip (no cumple reglas)")
        return obj

    def update(self, instance, validated_data):
        print(f"[CDS.update][IN] instance_id={instance.id} data={validated_data}")

        # snapshot previo para comparar
        before = CampañaDescuento(
            id=instance.id,
            nombre=instance.nombre,
            descripcion=instance.descripcion,
            fecha_inicio=instance.fecha_inicio,
            fecha_fin=instance.fecha_fin,
            activa=instance.activa,
        )
        obj = super().update(instance, validated_data)

        print(f"[CDS.update][UPDATED] id={obj.id} activa={obj.activa} rango=({obj.fecha_inicio} -> {obj.fecha_fin})")

        if self._should_notify(before, obj):
            print(f"[CDS.update][NOTIFY] programando on_commit -> campaña_id={obj.id}")
            transaction.on_commit(lambda: enviar_notificacion_campaña_activa(obj))
        else:
            print("[CDS.update][NOTIFY] skip (no cumple reglas)")
        return obj

class DescuentoSerializer(serializers.ModelSerializer):
    producto = ProductoSerializer(read_only=True)
    producto_id = serializers.PrimaryKeyRelatedField(
        queryset=Producto.objects.all(), source='producto', write_only=True
    )
    campana = CampañaDescuentoSerializer(read_only=True, source='campaña')
    campana_id = serializers.PrimaryKeyRelatedField(
        queryset=CampañaDescuento.objects.all(), source='campaña', write_only=True
    )

    class Meta:
        model = Descuento
        fields = ['id', 'campana', 'campana_id', 'producto', 'producto_id', 'porcentaje', 'activo']


# ===================== Carrito con items =====================
class CarritoConItemsSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    usuario_nombre = serializers.CharField(source='usuario.get_full_name', read_only=True)
    username = serializers.CharField(source='usuario.username', read_only=True)
    cupon = serializers.PrimaryKeyRelatedField(read_only=True)
    descuento_aplicado = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Carrito
        fields = [
            'id', 'usuario', 'username', 'usuario_nombre',
            'fecha_actualizacion', 'estado', 'total_estimado',
            'cupon', 'descuento_aplicado',
            'items'
        ]

    def get_items(self, obj):
        return ItemCarritoSerializer(obj.items.all(), many=True, context=self.context).data

from django.db import transaction
from django.utils import timezone
from ventas.models import CampañaDescuento, Cupon
from ventas.utils.notificaciones import (
    enviar_notificacion_campaña_activa,
    dentro_vigencia,
    enviar_notificacion_cupon_activo,
    dentro_vigencia_cupon,
)


# ===================== Cupones (CRUD desde ventas) =====================
class CuponSerializer(serializers.ModelSerializer):
    # IDs para escritura
    segmentos = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Segmento.objects.all()
    )
    usuarios_permitidos = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Usuario.objects.all()  # 👈 tu modelo real
    )
    # Detalle read-only para UX
    segmentos_detalle = SegmentoSerializer(source='segmentos', many=True, read_only=True)
    usuarios_permitidos_detalle = UsuarioSerializer(source='usuarios_permitidos', many=True, read_only=True)

    class Meta:
        model = Cupon
        fields = [
            'id', 'codigo', 'tipo', 'valor',
            'fecha_inicio', 'fecha_fin',
            'minimo_compra', 'usos_maximos', 'usos_por_usuario',
            'activo', 'alcance',
            'usuarios_permitidos', 'segmentos',
            'usuarios_permitidos_detalle', 'segmentos_detalle',
            'requiere_canje',
            'creado',
        ]
        read_only_fields = ['creado']

    # ----- reglas para cuándo notificar -----
    def _should_notify(self, before: Cupon | None, after: Cupon) -> bool:
        """
        Notifica cuando:
          - (create) el cupón está activo y vigente
          - (update) pasa de no vigente/ inactivo a vigente activo
          - (update) cambian fechas/actividad y queda vigente
        """
        now = timezone.now()

        if before is None:
            vigente = dentro_vigencia_cupon(after, now)
            print(
                f"[CUPON_S._should_notify][CREATE] id={after.id} activo={after.activo} "
                f"vigente={vigente}"
            )
            return vigente

        before_vig = dentro_vigencia_cupon(before, now)
        after_vig = dentro_vigencia_cupon(after, now)
        became_active = (not before.activo) and after.activo
        dates_changed = (
            before.fecha_inicio != after.fecha_inicio
            or before.fecha_fin != after.fecha_fin
        )

        decision = bool(after_vig and (became_active or (dates_changed and not before_vig)))

        print(
            "[CUPON_S._should_notify][UPDATE] "
            f"before(id={before.id}) activo={before.activo} rango=({before.fecha_inicio} -> {before.fecha_fin}) vig={before_vig} | "
            f"after(id={after.id}) activo={after.activo} rango=({after.fecha_inicio} -> {after.fecha_fin}) vig={after_vig} | "
            f"became_active={became_active} dates_changed={dates_changed} -> decision={decision}"
        )
        return decision

    def create(self, validated_data):
        print(f"[CUPON_S.create][IN] data={validated_data}")
        before = None
        obj = super().create(validated_data)
        print(
            f"[CUPON_S.create][CREATED] id={obj.id} codigo='{obj.codigo}' "
            f"activo={obj.activo} rango=({obj.fecha_inicio} -> {obj.fecha_fin})"
        )

        if self._should_notify(before, obj):
            print(f"[CUPON_S.create][NOTIFY] on_commit -> cupon_id={obj.id}")
            transaction.on_commit(lambda: enviar_notificacion_cupon_activo(obj))
        else:
            print("[CUPON_S.create][NOTIFY] skip")

        return obj

    def update(self, instance, validated_data):
        print(f"[CUPON_S.update][IN] instance_id={instance.id} data={validated_data}")

        # snapshot previo para comparar
        before = Cupon(
            id=instance.id,
            codigo=instance.codigo,
            tipo=instance.tipo,
            valor=instance.valor,
            fecha_inicio=instance.fecha_inicio,
            fecha_fin=instance.fecha_fin,
            minimo_compra=instance.minimo_compra,
            usos_maximos=instance.usos_maximos,
            usos_por_usuario=instance.usos_por_usuario,
            activo=instance.activo,
            alcance=instance.alcance,
        )

        obj = super().update(instance, validated_data)

        print(
            f"[CUPON_S.update][UPDATED] id={obj.id} codigo='{obj.codigo}' "
            f"activo={obj.activo} rango=({obj.fecha_inicio} -> {obj.fecha_fin})"
        )

        if self._should_notify(before, obj):
            print(f"[CUPON_S.update][NOTIFY] on_commit -> cupon_id={obj.id}")
            transaction.on_commit(lambda: enviar_notificacion_cupon_activo(obj))
        else:
            print("[CUPON_S.update][NOTIFY] skip")

        return obj


# ===================== Propiedad de cupones por usuario =====================
class UserCuponCuponMiniSerializer(serializers.ModelSerializer):
    """Detalle compacto del cupón para listar los canjeados del usuario."""
    class Meta:
        model = Cupon
        fields = ['id', 'codigo', 'tipo', 'valor', 'fecha_inicio', 'fecha_fin', 'minimo_compra', 'requiere_canje', 'activo']


class UserCuponSerializer(serializers.ModelSerializer):
    cupon = UserCuponCuponMiniSerializer(read_only=True)

    class Meta:
        model = UserCupon
        fields = ['id', 'cupon', 'estado', 'creado', 'expiracion']


# (Opcional) Serializer para canjear cupón por código (si haces endpoint POST /cupones/canjear)
class CanjearCuponSerializer(serializers.Serializer):
    codigo = serializers.CharField()

    def validate(self, attrs):
        request = self.context['request']
        user = request.user
        codigo = (attrs.get('codigo') or '').strip().upper()

        try:
            cupon = Cupon.objects.get(codigo=codigo, activo=True)
        except Cupon.DoesNotExist:
            raise serializers.ValidationError({'detalle': 'Cupón inválido.'})

        # Reglas de elegibilidad (vigencia/segmentos/allowlist/limites), SIN minimo_compra aquí
        try:
            validar_cupon_para_usuario(cupon, user)
        except CuponError as e:
            raise serializers.ValidationError({'detalle': str(e)})

        # Si no requiere canje, no tiene sentido “poseerlo”
        if not cupon.requiere_canje:
            raise serializers.ValidationError({'detalle': 'Este cupón no requiere canje. Aplícalo en el carrito.'})

        # Ya lo tienes
        if UserCupon.objects.filter(usuario=user, cupon=cupon).exists():
            raise serializers.ValidationError({'detalle': 'Este cupón ya está en tu cuenta.'})

        attrs['cupon'] = cupon
        return attrs

    def create(self, validated_data):
        request = self.context['request']
        user = request.user
        cupon = validated_data['cupon']

        # Si quieres expiración específica posterior al canje, setéala aquí (opcional)
        uc = UserCupon.objects.create(usuario=user, cupon=cupon, estado='disponible')
        return uc
