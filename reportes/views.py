from django.http import HttpResponse
from django.views import View
from django.utils import timezone
from ventas.models import Venta, DetalleVenta
from productos.models import Producto, MovimientoInventario
from .utils.pdf import generar_pdf_ventas_por_fecha, generar_pdf_productos_mas_vendidos, generar_pdf_inventario
from .utils.excel import generar_excel_ventas_por_fecha, generar_excel_inventario, generar_excel_productos_mas_vendidos
from django.contrib.auth import get_user_model
from datetime import datetime, timedelta
from datetime import datetime, timedelta
from django.http import HttpResponse, JsonResponse
from django.views import View
from django.contrib.auth import get_user_model

from ventas.models import Venta
from .utils.pdf import generar_pdf_ventas_por_fecha
from .utils.excel import generar_excel_ventas_por_fecha


from datetime import datetime, timedelta
from django.db.models import Q
from datetime import datetime, timedelta
from django.db.models import Q
from django.contrib.auth import get_user_model

from ventas.models import Venta


def _build_ventas_queryset(params):
    """
    Centraliza la construcción del queryset de ventas según los query params.
    Retorna (ventas_qs, filtros_dict, columnas_extra, usuario_obj)

    Filtros soportados (todos opcionales):
      - fecha_inicio=YYYY-MM-DD
      - fecha_fin=YYYY-MM-DD
      - cliente=<id o nombre/ci/username>
      - tipo_pago=<id o nombre>
      - estado=<valor>
      - categoria=<id o nombre>
      - subcategoria=<id o nombre>
      - marca=<id o nombre>
      - producto=<id o nombre o código de barra>
    """
    fecha_inicio = params.get('fecha_inicio')
    fecha_fin = params.get('fecha_fin')
    cliente_param = params.get('cliente')
    tipo_pago_param = params.get('tipo_pago')
    estado = params.get('estado')

    # filtros por producto/categorías
    categoria_param = params.get('categoria')
    subcategoria_param = params.get('subcategoria')
    marca_param = params.get('marca')
    producto_param = params.get('producto')

    filtros = {}
    columnas_extra = []
    usuario_obj = None

    # ---------- Fechas ----------
    fi = datetime.strptime(fecha_inicio, "%Y-%m-%d") if fecha_inicio else None
    ff = datetime.strptime(fecha_fin, "%Y-%m-%d") + timedelta(days=1) if fecha_fin else None

    if fi and ff:
        filtros['fecha_venta__range'] = [fi, ff]
    elif fi:
        filtros['fecha_venta__gte'] = fi
    elif ff:
        filtros['fecha_venta__lt'] = ff

    # ---------- Cliente (id o texto) ----------
    cliente_text = None
    if cliente_param:
        columnas_extra.append('cliente')
        if str(cliente_param).isdigit():
            filtros['usuario_id'] = int(cliente_param)
            User = get_user_model()
            usuario_obj = User.objects.filter(id=cliente_param).first()
        else:
            cliente_text = cliente_param.strip()

    # ---------- Tipo de pago (id o nombre) ----------
    tipo_pago_text = None
    if tipo_pago_param:
        columnas_extra.append('metodo_pago')
        if str(tipo_pago_param).isdigit():
            filtros['tipo_pago_id'] = int(tipo_pago_param)
        else:
            tipo_pago_text = tipo_pago_param.strip()

    # ---------- Estado ----------
    if estado:
        filtros['estado'] = estado
        columnas_extra.append('estado')

    # ---------- Queryset base ----------
    ventas_qs = (
        Venta.objects
        .filter(**filtros)
        .select_related('usuario', 'tipo_pago')
        .prefetch_related('detalles__producto')
    )

    # Cliente por texto (nombre / username / ci)
    if cliente_text:
        ventas_qs = ventas_qs.filter(
            Q(usuario__username__icontains=cliente_text) |
            Q(usuario__first_name__icontains=cliente_text) |
            Q(usuario__last_name__icontains=cliente_text) |
            Q(usuario__ci__icontains=cliente_text)
        )

    # Tipo de pago por nombre
    if tipo_pago_text:
        ventas_qs = ventas_qs.filter(
            Q(tipo_pago__nombre__icontains=tipo_pago_text)
        )

    # ---------- Filtros por producto / categoría / subcategoría / marca ----------
    prod_q = Q()
    applied_prod_filter = False

    # Producto (id o nombre/código)
    if producto_param:
        applied_prod_filter = True
        if str(producto_param).isdigit():
            prod_q &= Q(detalles__producto_id=int(producto_param))
        else:
            term = producto_param.strip()
            prod_q &= (
                Q(detalles__producto__nombre__icontains=term) |
                Q(detalles__producto__codigo_barra__icontains=term)
            )

    # Marca (id o nombre)
    if marca_param:
        applied_prod_filter = True
        if str(marca_param).isdigit():
            prod_q &= Q(detalles__producto__marca_id=int(marca_param))
        else:
            term = marca_param.strip()
            prod_q &= Q(detalles__producto__marca__nombre__icontains=term)

    # Subcategoría (id o nombre)
    if subcategoria_param:
        applied_prod_filter = True
        if str(subcategoria_param).isdigit():
            prod_q &= Q(detalles__producto__subcategoria_id=int(subcategoria_param))
        else:
            term = subcategoria_param.strip()
            prod_q &= Q(detalles__producto__subcategoria__nombre__icontains=term)

    # Categoría (id o nombre)
    if categoria_param:
        applied_prod_filter = True
        if str(categoria_param).isdigit():
            prod_q &= Q(detalles__producto__subcategoria__categoria_id=int(categoria_param))
        else:
            term = categoria_param.strip()
            prod_q &= Q(detalles__producto__subcategoria__categoria__nombre__icontains=term)

    if applied_prod_filter:
        ventas_qs = ventas_qs.filter(prod_q)

    # Evita duplicados
    ventas_qs = ventas_qs.order_by('-fecha_venta', '-id').distinct()

    filtros_dict = {
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
        "cliente": cliente_param,
        "tipo_pago": tipo_pago_param,
        "estado": estado,
        "categoria": categoria_param,
        "subcategoria": subcategoria_param,
        "marca": marca_param,
        "producto": producto_param,
    }

    return ventas_qs, filtros_dict, columnas_extra, usuario_obj


class VentasPorRangoFechaView(View):
    """
    Un solo endpoint para:
      - JSON:   ?format=json (default)
      - PDF:    ?format=pdf
      - Excel:  ?format=excel|xlsx

    Query params soportados:
      - fecha_inicio=YYYY-MM-DD
      - fecha_fin=YYYY-MM-DD
      - cliente=<usuario_id>
      - tipo_pago=<id>
      - estado=<valor>
    """
    def get(self, request):
        fmt = (request.GET.get('format') or 'json').lower()

        ventas_qs, filtros, columnas_extra, usuario_obj = _build_ventas_queryset(request.GET)

        # ---------- JSON ----------
        if fmt == 'json':
            # ¡OJO! Pagina si puede ser grande (ejemplo simple: limita a 500)
            data = []
            for v in ventas_qs[:500]:
                data.append({
                    "id": v.id,
                    "fecha_venta": v.fecha_venta.isoformat(),
                    "cliente": getattr(v.usuario, "username", None),
                    "tipo_pago": getattr(v.tipo_pago, "nombre", None),
                    "estado": v.estado,
                    "total": str(v.total),
                    "items": [
                        {
                            "producto": dv.producto.nombre,
                            "cantidad": dv.cantidad,
                            "precio_unitario": str(dv.precio_unitario),
                        } for dv in v.detalles.all()
                    ],
                })
            return JsonResponse({
                "count": ventas_qs.count(),
                "results": data
            }, safe=False)

        # ---------- PDF ----------
        if fmt == 'pdf':
            pdf = generar_pdf_ventas_por_fecha(
                ventas_qs,
                request.GET.get('fecha_inicio'),
                request.GET.get('fecha_fin'),
                columnas_extra,
                request.GET.get('cliente')  # usuario_id string
            )
            return HttpResponse(pdf, content_type='application/pdf')

        # ---------- Excel ----------
        if fmt in ('excel', 'xlsx'):
            excel = generar_excel_ventas_por_fecha(
                ventas_qs,
                request.GET.get('fecha_inicio'),
                request.GET.get('fecha_fin'),
                columnas_extra,
                usuario_obj  # objeto User (o None)
            )
            resp = HttpResponse(
                excel,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            )
            resp['Content-Disposition'] = 'attachment; filename="ventas_por_fecha.xlsx"'
            return resp

        # Formato inválido
        return JsonResponse({"error": "format inválido. Usa json|pdf|excel"}, status=400)

# reportes/views.py
from datetime import datetime, timedelta
from typing import Dict, Any, List

from django.http import HttpResponse, JsonResponse
from django.views import View
from django.db.models import Sum, Max

from productos.models import Producto, Categoria, Subcategoria, Marca
from ventas.models import DetalleVenta
from .utils.pdf import generar_pdf_productos_mas_vendidos
from .utils.excel import generar_excel_productos_mas_vendidos
class ProductosMasVendidosView(View):
    """
    Endpoint unificado:
      GET /api/reportes/productos-mas-vendidos/?format=json|pdf|excel
          &fecha_inicio=YYYY-MM-DD
          &fecha_fin=YYYY-MM-DD
          &categoria=<id o nombre>
          &subcategoria=<id o nombre>
          &marca=<id o nombre>
          &limit=<n>          (opcional, default=10)

    - format=json  -> devuelve {filters, items:[{producto,...}]}
    - format=pdf   -> descarga PDF
    - format=excel -> descarga Excel
    """

    def get(self, request):
        # -------- parámetros --------
        fecha_inicio = request.GET.get('fecha_inicio')
        fecha_fin = request.GET.get('fecha_fin')

        # pueden venir como id ("3") o como nombre ("Celulares")
        categoria_param = request.GET.get('categoria')
        subcategoria_param = request.GET.get('subcategoria')
        marca_param = request.GET.get('marca')

        fmt = (request.GET.get('format') or 'json').lower()
        try:
            limit = int(request.GET.get('limit') or 10)
        except ValueError:
            limit = 10

        # -------- filtros --------
        filtros: Dict[str, Any] = {}

        # rango de fechas (en venta__fecha_venta)
        fi_dt = datetime.strptime(fecha_inicio, "%Y-%m-%d") if fecha_inicio else None
        ff_dt = datetime.strptime(fecha_fin, "%Y-%m-%d") + timedelta(days=1) if fecha_fin else None

        if fi_dt and ff_dt:
            filtros['venta__fecha_venta__range'] = [fi_dt, ff_dt]
        elif fi_dt:
            filtros['venta__fecha_venta__gte'] = fi_dt
        elif ff_dt:
            filtros['venta__fecha_venta__lt'] = ff_dt

        # --- categoria: id o nombre ---
        categoria_id: int | None = None
        categoria_nombre: str | None = None
        if categoria_param:
            if str(categoria_param).isdigit():
                categoria_id = int(categoria_param)
                filtros['producto__subcategoria__categoria_id'] = categoria_id
                categoria_nombre = (
                    Categoria.objects.filter(id=categoria_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = categoria_param.strip()
                filtros['producto__subcategoria__categoria__nombre__icontains'] = term
                categoria_nombre = term

        # --- subcategoria: id o nombre ---
        subcategoria_id: int | None = None
        subcategoria_nombre: str | None = None
        if subcategoria_param:
            if str(subcategoria_param).isdigit():
                subcategoria_id = int(subcategoria_param)
                filtros['producto__subcategoria_id'] = subcategoria_id
                subcategoria_nombre = (
                    Subcategoria.objects.filter(id=subcategoria_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = subcategoria_param.strip()
                filtros['producto__subcategoria__nombre__icontains'] = term
                subcategoria_nombre = term

        # --- marca: id o nombre ---
        marca_id: int | None = None
        marca_nombre: str | None = None
        if marca_param:
            if str(marca_param).isdigit():
                marca_id = int(marca_param)
                filtros['producto__marca_id'] = marca_id
                marca_nombre = (
                    Marca.objects.filter(id=marca_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = marca_param.strip()
                filtros['producto__marca__nombre__icontains'] = term
                marca_nombre = term

        # -------- agregación: top productos --------
        agg = (
            DetalleVenta.objects.filter(**filtros)
            .values('producto_id')
            .annotate(
                total_vendido=Sum('cantidad'),
                ultima_venta=Max('venta__fecha_venta'),
            )
            .order_by('-total_vendido')[:limit]
        )

        producto_ids = [row['producto_id'] for row in agg]
        ventas_dict = {
            row['producto_id']: {
                'total': row['total_vendido'],
                'fecha': row['ultima_venta'],
            }
            for row in agg
        }

        # productos + relaciones
        productos = (
            Producto.objects.filter(id__in=producto_ids)
            .select_related('subcategoria__categoria', 'marca', 'stock')
        )

        # mantener el orden del ranking por total_vendido
        productos_sorted = sorted(
            productos,
            key=lambda p: ventas_dict.get(p.id, {}).get('total', 0),
            reverse=True,
        )

        filtros_dict = {
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "categoria_id": categoria_id,
            "subcategoria_id": subcategoria_id,
            "marca_id": marca_id,
            "categoria": categoria_nombre,
            "subcategoria": subcategoria_nombre,
            "marca": marca_nombre,
            "limit": limit,
        }

        # -------- archivos --------
        if fmt == 'pdf':
            pdf = generar_pdf_productos_mas_vendidos(
                productos_sorted,
                ventas_dict,
                fecha_inicio,
                fecha_fin,
                categoria_nombre,
                subcategoria_nombre,
                marca_nombre,
            )
            resp = HttpResponse(pdf, content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="productos_mas_vendidos.pdf"'
            return resp

        if fmt == 'excel':
            xlsx = generar_excel_productos_mas_vendidos(
                productos_sorted,
                ventas_dict,
                fecha_inicio,
                fecha_fin,
                categoria_nombre,
                subcategoria_nombre,
                marca_nombre,
            )
            resp = HttpResponse(
                xlsx,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
            resp['Content-Disposition'] = 'attachment; filename="productos_mas_vendidos.xlsx"'
            return resp

        # -------- JSON --------
        items: List[Dict[str, Any]] = []
        for p in productos_sorted:
            vmeta = ventas_dict.get(p.id, {})
            items.append({
                "producto_id": p.id,
                "producto": p.nombre,
                "categoria": p.subcategoria.categoria.nombre if p.subcategoria else None,
                "subcategoria": p.subcategoria.nombre if p.subcategoria else None,
                "marca": p.marca.nombre if p.marca else None,
                "stock": getattr(getattr(p, 'stock', None), 'cantidad_actual', None),
                "punto_reorden": getattr(getattr(p, 'stock', None), 'punto_reorden', None),
                "precio_unitario": float(p.precio_unitario),
                "total_vendido": int(vmeta.get('total') or 0),
                "ultima_venta": (
                    vmeta.get('fecha').isoformat()
                    if vmeta.get('fecha')
                    else None
                ),
            })

        return JsonResponse({
            "filters": filtros_dict,
            "count": len(items),
            "results": items,
        }, status=200)

# reportes/views.py
from django.views import View
from django.http import JsonResponse
from django.db.models import Q
from django.db.models.functions import Lower

from productos.models import Producto

class ProductosLookupView(View):
    """
    GET /api/reportes/inventario/productos/?q=texto&categoria=<id>&subcategoria=<id>&order=asc|desc&limit=30

    Devuelve lista ligera de productos: [{id, nombre, subcategoria_id}]
    con búsqueda case-insensitive y orden alfabético en el servidor.
    """
    def get(self, request):
        q = (request.GET.get('q') or '').strip()
        categoria_id = request.GET.get('categoria')
        subcategoria_id = request.GET.get('subcategoria')
        order = (request.GET.get('order') or 'asc').lower()
        try:
            limit = max(1, min(int(request.GET.get('limit') or 30), 200))
        except ValueError:
            limit = 30

        filtros = Q(estado=True)
        if categoria_id:
            filtros &= Q(subcategoria__categoria_id=categoria_id)
        if subcategoria_id:
            filtros &= Q(subcategoria_id=subcategoria_id)
        if q:
            filtros &= (Q(nombre__icontains=q) | Q(codigo_barra__icontains=q))

        order_expr = Lower('nombre')
        if order == 'desc':
            order_expr = order_expr.desc()

        qs = (
            Producto.objects
            .filter(filtros)
            .only('id', 'nombre', 'subcategoria_id')   # ligero
            .order_by(order_expr)[:limit]
        )

        data = [{"id": p.id, "nombre": p.nombre, "subcategoria_id": p.subcategoria_id} for p in qs]
        return JsonResponse({"results": data}, status=200)


# reportes/views.py
from datetime import datetime, timedelta
from typing import Dict, Any, List

from django.http import HttpResponse, JsonResponse
from django.views import View
from django.db.models import Q, F, DecimalField, IntegerField, ExpressionWrapper, Value
from django.db.models.functions import Coalesce

from productos.models import Producto, MovimientoInventario
from .utils.pdf import generar_pdf_inventario
from .utils.excel import generar_excel_inventario

class ReporteInventarioMixtoView(View):
    """
    Endpoint unificado:
      GET /api/reportes/inventario/?format=json|pdf|excel
          &fecha_inicio=YYYY-MM-DD
          &fecha_fin=YYYY-MM-DD
          &tipo=entrada|salida
          &categoria=<id o nombre>
          &subcategoria=<id o nombre>
          &producto=<id o nombre o código>
          &marca=<id o nombre>
          &bajo_minimo=1
          &order=asc|desc     (orden por fecha de movimientos; default desc)

    - format=json  -> devuelve {stock:[], movimientos:[], resumen:{...}}
    - format=pdf   -> descarga PDF (Stock + Movimientos)
    - format=excel -> descarga Excel (hoja Stock + hoja Movimientos)
    """

    def get(self, request):
        # -------- Parámetros básicos --------
        fecha_inicio = request.GET.get('fecha_inicio')
        fecha_fin = request.GET.get('fecha_fin')
        tipo_mov = request.GET.get('tipo')  # 'entrada' | 'salida'
        fmt = (request.GET.get('format') or 'json').lower()
        order = (request.GET.get('order') or 'desc').lower()
        bajo_minimo = request.GET.get('bajo_minimo') == '1'

        # pueden venir como id o como texto
        categoria_param = request.GET.get('categoria')
        subcategoria_param = request.GET.get('subcategoria')
        producto_param = request.GET.get('producto')
        marca_param = request.GET.get('marca')

        # -------- Filtros de PRODUCTO (para stock y movimientos) --------
        prod_filtros = Q(estado=True)
        mov_filtros = Q(producto__estado=True)

        # Variables para ids/nombres "resueltos"
        categoria_id: int | None = None
        categoria_nombre: str | None = None
        subcategoria_id: int | None = None
        subcategoria_nombre: str | None = None
        producto_id: int | None = None
        producto_nombre: str | None = None
        marca_id: int | None = None
        marca_nombre: str | None = None

        # --- Categoria (id o nombre) ---
        if categoria_param:
            if str(categoria_param).isdigit():
                categoria_id = int(categoria_param)
                prod_filtros &= Q(subcategoria__categoria_id=categoria_id)
                mov_filtros &= Q(producto__subcategoria__categoria_id=categoria_id)
                categoria_nombre = (
                    Categoria.objects.filter(id=categoria_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = categoria_param.strip()
                prod_filtros &= Q(subcategoria__categoria__nombre__icontains=term)
                mov_filtros &= Q(producto__subcategoria__categoria__nombre__icontains=term)
                categoria_nombre = term

        # --- Subcategoria (id o nombre) ---
        if subcategoria_param:
            if str(subcategoria_param).isdigit():
                subcategoria_id = int(subcategoria_param)
                prod_filtros &= Q(subcategoria_id=subcategoria_id)
                mov_filtros &= Q(producto__subcategoria_id=subcategoria_id)
                subcategoria_nombre = (
                    Subcategoria.objects.filter(id=subcategoria_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = subcategoria_param.strip()
                prod_filtros &= Q(subcategoria__nombre__icontains=term)
                mov_filtros &= Q(producto__subcategoria__nombre__icontains=term)
                subcategoria_nombre = term

        # --- Marca (id o nombre) ---
        if marca_param:
            if str(marca_param).isdigit():
                marca_id = int(marca_param)
                prod_filtros &= Q(marca_id=marca_id)
                mov_filtros &= Q(producto__marca_id=marca_id)
                marca_nombre = (
                    Marca.objects.filter(id=marca_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = marca_param.strip()
                prod_filtros &= Q(marca__nombre__icontains=term)
                mov_filtros &= Q(producto__marca__nombre__icontains=term)
                marca_nombre = term

        # --- Producto (id o nombre/código) ---
        if producto_param:
            if str(producto_param).isdigit():
                producto_id = int(producto_param)
                prod_filtros &= Q(id=producto_id)
                mov_filtros &= Q(producto_id=producto_id)
                producto_nombre = (
                    Producto.objects.filter(id=producto_id)
                    .values_list('nombre', flat=True)
                    .first()
                )
            else:
                term = producto_param.strip()
                prod_filtros &= (
                    Q(nombre__icontains=term) |
                    Q(codigo_barra__icontains=term)
                )
                mov_filtros &= (
                    Q(producto__nombre__icontains=term) |
                    Q(producto__codigo_barra__icontains=term)
                )
                producto_nombre = term

        # -------- Query de STOCK (anotaciones con tipos explícitos) --------
        productos_qs = (
            Producto.objects
            .select_related('subcategoria__categoria', 'marca', 'stock')
            .filter(prod_filtros)
            .annotate(
                stock_actual=Coalesce(
                    F('stock__cantidad_actual'),
                    Value(0, output_field=IntegerField())
                ),
                punto_reorden=Coalesce(
                    F('stock__punto_reorden'),
                    Value(0, output_field=IntegerField())
                ),
                precio_unit=Coalesce(
                    F('precio_unitario'),
                    Value(0, output_field=DecimalField(max_digits=10, decimal_places=2))
                ),
                valor_total=ExpressionWrapper(
                    Coalesce(
                        F('precio_unitario'),
                        Value(0, output_field=DecimalField(max_digits=10, decimal_places=2))
                    ) * Coalesce(
                        F('stock__cantidad_actual'),
                        Value(0, output_field=IntegerField())
                    ),
                    output_field=DecimalField(max_digits=14, decimal_places=2)
                )
            )
            .order_by('subcategoria__categoria__nombre', 'subcategoria__nombre', 'nombre')
        )

        if bajo_minimo:
            productos_qs = productos_qs.filter(stock_actual__lte=F('punto_reorden'))

        # -------- Filtros de MOVIMIENTOS (fechas / tipo) --------
        if fecha_inicio:
            fi_dt = datetime.strptime(fecha_inicio, "%Y-%m-%d")
            mov_filtros &= Q(fecha_movimiento__gte=fi_dt)
        if fecha_fin:
            ff_dt = datetime.strptime(fecha_fin, "%Y-%m-%d") + timedelta(days=1)
            mov_filtros &= Q(fecha_movimiento__lt=ff_dt)
        if tipo_mov in ("entrada", "salida"):
            mov_filtros &= Q(tipo=tipo_mov)

        movimientos_qs = (
            MovimientoInventario.objects
            .filter(mov_filtros)
            .select_related('producto__subcategoria__categoria', 'producto__marca')
        )
        movimientos_qs = (
            movimientos_qs.order_by('fecha_movimiento')
            if order == 'asc'
            else movimientos_qs.order_by('-fecha_movimiento')
        )

        # -------- Filtros que se pasan al PDF/Excel/JSON --------
        filtros_dict = {
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "tipo": tipo_mov,
            "categoria_id": categoria_id,
            "subcategoria_id": subcategoria_id,
            "producto_id": producto_id,
            "marca_id": marca_id,
            "categoria": categoria_nombre,
            "subcategoria": subcategoria_nombre,
            "producto": producto_nombre,
            "marca": marca_nombre,
            "bajo_minimo": bajo_minimo,
            "order": order,
        }

        # -------- PDF --------
        if fmt == 'pdf':
            pdf = generar_pdf_inventario(
                productos=productos_qs,
                movimientos=movimientos_qs,
                filtros=filtros_dict,
            )
            resp = HttpResponse(pdf, content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="inventario.pdf"'
            return resp

        # -------- Excel --------
        if fmt == 'excel':
            xlsx = generar_excel_inventario(
                productos=productos_qs,
                movimientos=movimientos_qs,
                filtros=filtros_dict,
            )
            resp = HttpResponse(
                xlsx,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
            resp['Content-Disposition'] = 'attachment; filename="inventario.xlsx"'
            return resp

        # -------- JSON (vista previa) --------
        stock = []
        total_unidades = 0
        total_valor = 0.0

        for p in productos_qs:
            cat = p.subcategoria.categoria.nombre if p.subcategoria else '---'
            sub = p.subcategoria.nombre if p.subcategoria else '---'
            marca = p.marca.nombre if p.marca else '---'
            stock_actual = int(getattr(p, 'stock_actual', 0) or 0)
            valor_total = float(getattr(p, 'valor_total', 0) or 0)
            total_unidades += stock_actual
            total_valor += valor_total

            stock.append({
                "id": p.id,
                "producto": p.nombre,
                "categoria": cat,
                "subcategoria": sub,
                "marca": marca,
                "stock": stock_actual,
                "punto_reorden": int(getattr(p, 'punto_reorden', 0) or 0),
                "precio": float(getattr(p, 'precio_unit', 0) or 0),
                "valor": valor_total,
            })

        movimientos = []
        totales = {"entrada": 0, "salida": 0}
        for m in movimientos_qs[:1000]:  # límite razonable de preview
            p = m.producto
            cat = p.subcategoria.categoria.nombre if p.subcategoria else '---'
            sub = p.subcategoria.nombre if p.subcategoria else '---'
            marca = p.marca.nombre if p.marca else '---'
            totales[m.tipo] += int(m.cantidad or 0)

            movimientos.append({
                "id": m.id,
                "fecha": m.fecha_movimiento.isoformat() if m.fecha_movimiento else None,
                "producto": p.nombre,
                "categoria": cat,
                "subcategoria": sub,
                "marca": marca,
                "tipo": m.tipo,
                "cantidad": m.cantidad,
                "descripcion": m.descripcion or "",
            })

        resumen = {
            "total_productos": len(stock),
            "total_unidades": total_unidades,
            "valor_inventario": round(total_valor, 2),
            "total_movimientos": movimientos_qs.count(),
            "total_entradas": totales["entrada"],
            "total_salidas": totales["salida"],
        }

        return JsonResponse({
            "filters": filtros_dict,
            "resumen": resumen,
            "stock": stock,
            "movimientos": movimientos,
        }, status=200)


# reportes/views.py
from datetime import datetime, timedelta
from typing import Dict, Any, List

from django.http import HttpResponse, JsonResponse
from django.views import View
from django.db.models import Q, Count, Max, Value
from django.db.models.functions import Concat, Lower
from django.contrib.auth import get_user_model

from usuarios.models import Bitacora  # ya lo tienes
from .utils.pdf import generar_pdf_usuarios_activos   # <-- crea igual que tus otras utils
from .utils.excel import generar_excel_usuarios_activos  # <-- idem

User = get_user_model()


def _parse_date(s: str | None):
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d")

# reportes/views.py
from datetime import datetime, timedelta
from typing import Optional

from django.views import View
from django.http import JsonResponse, HttpResponse
from django.contrib.auth import get_user_model
from django.db.models import Q, Count, Max, Value
from django.db.models.functions import Lower, Concat

from .utils.pdf import generar_pdf_usuarios_activos
from .utils.excel import generar_excel_usuarios_activos


def _parse_date(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except Exception:
        return None


class UsuariosActivosView(View):
    """
    GET /api/reportes/usuarios-activos/?format=json|pdf|excel
      &fecha_inicio=YYYY-MM-DD
      &fecha_fin=YYYY-MM-DD
      &modo=login|actividad            (default: actividad)
      &min_acciones=<n>                (default: 1; solo en modo=actividad)
      &dispositivo=<str>               (opcional; solo en modo=actividad)
      &rol=<nombre_grupo>              (opcional)
      &activo=1                        (opcional; filtra Usuario.activo=True)
      &q=<texto>                       (opcional; búsqueda)
      &orden=acciones|login|nombre     (opcional)
    """
    def get(self, request):
        fmt = (request.GET.get('format') or 'json').lower()
        modo = (request.GET.get('modo') or 'actividad').lower()
        try:
            min_acc = int(request.GET.get('min_acciones') or 1)
        except ValueError:
            min_acc = 1

        dispositivo = request.GET.get('dispositivo')
        rol = request.GET.get('rol')
        activo_flag = request.GET.get('activo') == '1'
        q = (request.GET.get('q') or '').strip()
        orden = (request.GET.get('orden') or '').lower()

        fi = _parse_date(request.GET.get('fecha_inicio'))
        ff_raw = _parse_date(request.GET.get('fecha_fin'))
        ff = (ff_raw + timedelta(days=1)) if ff_raw else None  # rango [fi, ff)

        User = get_user_model()

        # --------- base usuarios ---------
        users = User.objects.all()

        if activo_flag:
            # Tu modelo tiene campo "activo" (además de is_active)
            users = users.filter(activo=True)

        if rol:
            users = users.filter(groups__name=rol)

        if q:
            users = users.filter(
                Q(username__icontains=q) |
                Q(first_name__icontains=q) |
                Q(last_name__icontains=q) |
                Q(email__icontains=q) |
                Q(ci__icontains=q)
            )

        # --------- agregaciones según modo ---------
        if modo == 'login':
            # Filtra last_login por rango si se indica
            if fi and ff:
                users = users.filter(last_login__gte=fi, last_login__lt=ff)
            elif fi:
                users = users.filter(last_login__gte=fi)
            elif ff:
                users = users.filter(last_login__lt=ff)

            users = users.annotate(
                nombre_completo=Concat('first_name', Value(' '), 'last_name')
            )

            # Orden
            if orden == 'nombre':
                users = users.order_by(Lower('first_name'), Lower('last_name'))
            else:
                users = users.order_by('-last_login', 'id')

            # Serialización JSON
            data = []
            for u in users[:1000]:
                data.append({
                    "id": u.id,
                    "username": u.username,
                    "nombre": f"{u.first_name} {u.last_name}".strip() or None,
                    "email": u.email or None,
                    "rol": (u.groups.first().name if u.groups.exists() else None),
                    "activo": bool(getattr(u, 'activo', False)),
                    "ultimo_login": u.last_login.isoformat() if u.last_login else None,
                    "acciones": None,          # no aplica en modo login
                    "ultima_accion": None,
                    "dispositivo": None,
                })

            resumen = {
                "modo": "login",
                "total_usuarios": users.count(),
                "rango_aplicado": bool(fi or ff_raw),
            }

        else:
            # ---- modo = actividad (Bitácora en rango) ----
            bit_filters = Q()
            if fi and ff:
                bit_filters &= Q(bitacoras__fecha__gte=fi, bitacoras__fecha__lt=ff)
            elif fi:
                bit_filters &= Q(bitacoras__fecha__gte=fi)
            elif ff:
                bit_filters &= Q(bitacoras__fecha__lt=ff)

            if dispositivo:
                bit_filters &= Q(bitacoras__dispositivo__iexact=dispositivo)

            users = users.annotate(
                acciones=Count('bitacoras', filter=bit_filters, distinct=True),
                ultima_accion=Max('bitacoras__fecha', filter=bit_filters),
                nombre_completo=Concat('first_name', Value(' '), 'last_name')
            ).filter(acciones__gte=min_acc)

            # Orden
            if orden == 'nombre':
                users = users.order_by(Lower('first_name'), Lower('last_name'))
            elif orden == 'login':
                users = users.order_by('-last_login', 'id')
            else:
                users = users.order_by('-acciones', '-ultima_accion', 'id')

            # Serialización JSON
            data = []
            for u in users[:2000]:
                data.append({
                    "id": u.id,
                    "username": u.username,
                    "nombre": f"{u.first_name} {u.last_name}".strip() or None,
                    "email": u.email or None,
                    "rol": (u.groups.first().name if u.groups.exists() else None),
                    "activo": bool(getattr(u, 'activo', False)),
                    "ultimo_login": u.last_login.isoformat() if u.last_login else None,
                    "acciones": int(getattr(u, 'acciones', 0) or 0),
                    "ultima_accion": u.ultima_accion.isoformat() if getattr(u, 'ultima_accion', None) else None,
                    "dispositivo": dispositivo or "todos",
                })

            resumen = {
                "modo": "actividad",
                "total_usuarios": users.count(),
                "min_acciones": min_acc,
                "rango_aplicado": bool(fi or ff_raw),
                "dispositivo": dispositivo or "todos",
            }

        filtros_dict = {
            "fecha_inicio": request.GET.get('fecha_inicio'),
            "fecha_fin": request.GET.get('fecha_fin'),
            "modo": modo,
            "min_acciones": min_acc,
            "dispositivo": dispositivo,
            "rol": rol,
            "activo": activo_flag,
            "q": q,
            "orden": orden or None,
        }

        # ---------- formatos ----------
        if fmt == 'json':
            return JsonResponse({
                "filters": filtros_dict,
                "summary": resumen,
                "count": len(data),
                "results": data
            }, status=200)

        if fmt == 'pdf':
            # ✅ Pasamos el queryset 'users', no la lista de dicts
            pdf = generar_pdf_usuarios_activos(
                usuarios=users,
                filtros={
                    "activo": activo_flag if request.GET.get('activo') in ('0', '1') else None,
                    "rol": rol,
                    "q": q,
                    "fecha_ingreso_inicio": request.GET.get('fecha_inicio'),
                    "fecha_ingreso_fin": request.GET.get('fecha_fin'),
                    "ultimo_login_inicio": request.GET.get('fecha_inicio') if modo == 'login' else None,
                    "ultimo_login_fin": request.GET.get('fecha_fin') if modo == 'login' else None,
                },
            )
            resp = HttpResponse(pdf, content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="usuarios_activos.pdf"'
            return resp

        if fmt in ('excel', 'xlsx'):
            # ✅ Igual: queryset 'users'
            xlsx = generar_excel_usuarios_activos(
                usuarios=users,
                filtros={
                    "activo": activo_flag if request.GET.get('activo') in ('0', '1') else None,
                    "rol": rol,
                    "q": q,
                    "fecha_ingreso_inicio": request.GET.get('fecha_inicio'),
                    "fecha_ingreso_fin": request.GET.get('fecha_fin'),
                    "ultimo_login_inicio": request.GET.get('fecha_inicio') if modo == 'login' else None,
                    "ultimo_login_fin": request.GET.get('fecha_fin') if modo == 'login' else None,
                },
            )
            resp = HttpResponse(
                xlsx,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            )
            resp['Content-Disposition'] = 'attachment; filename="usuarios_activos.xlsx"'
            return resp

        return JsonResponse({"error": "format inválido. Usa json|pdf|excel"}, status=400)
