# email_utils.py
from django.template.loader import render_to_string
from xhtml2pdf import pisa
import tempfile
import cloudinary.uploader
import os
from decimal import Decimal

def generar_y_subir_pdf(venta, factura):
    tmp_pdf_path = None
    try:
        # Trae detalles + imágenes para usarlas en el PDF
        detalles_qs = venta.detalles.select_related('producto').prefetch_related('producto__imagenes')

        detalles = []
        subtotal_items = Decimal('0.00')

        for d in detalles_qs:
            precio_unit = (d.precio_unitario or Decimal('0.00'))
            line_total = precio_unit * d.cantidad
            subtotal_items += line_total

            # primera imagen si existe
            imagen_url = None
            try:
                img = d.producto.imagenes.all().first()
                if img and getattr(img, "imagen", None) and getattr(img.imagen, "url", None):
                    imagen_url = img.imagen.url
            except Exception:
                imagen_url = None

            detalles.append({
                "producto": d.producto,
                "cantidad": d.cantidad,
                "precio_unitario": precio_unit,
                "subtotal_linea": line_total,
                "imagen_url": imagen_url,
            })

        # Cupón (si hubo)
        uso_cupon = getattr(venta, 'uso_cupon', None)
        cupon = uso_cupon.cupon if uso_cupon else None

        descuento_cupon = subtotal_items - (venta.total or Decimal('0.00'))
        if descuento_cupon < 0:
            descuento_cupon = Decimal('0.00')

        ctx = {
            "venta": venta,
            "factura": factura,
            "detalles": detalles,              # << usamos la lista enriquecida
            "subtotal_items": subtotal_items,
            "uso_cupon": uso_cupon,
            "cupon": cupon,
            "descuento_cupon": descuento_cupon,
            "total_final": venta.total or Decimal('0.00'),
        }

        html_string = render_to_string("ventas/factura_template.html", ctx)

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp_pdf:
            pisa_status = pisa.CreatePDF(html_string, dest=tmp_pdf)
            tmp_pdf_path = tmp_pdf.name

        if pisa_status.err:
            raise Exception("❌ Error al generar el PDF con xhtml2pdf.")

        result = cloudinary.uploader.upload(
            tmp_pdf_path,
            resource_type="raw",
            folder="facturas",
            public_id=f"factura_{factura.numero_factura}"
        )
        return result['secure_url']

    finally:
        if tmp_pdf_path and os.path.exists(tmp_pdf_path):
            os.remove(tmp_pdf_path)
