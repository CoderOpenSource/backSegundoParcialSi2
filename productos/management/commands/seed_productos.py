# catalogo/management/commands/seed_tienda.py
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify
from decimal import Decimal
import random

from productos.models import Categoria, Subcategoria, Marca, Producto, Stock  # ajusta si tu app difiere


class Command(BaseCommand):
    help = (
        "Siembra Categorías, Subcategorías, Marcas, Productos (tel/informática) "
        "y crea Stock para cada producto (si no existe)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--stock-min", type=int, default=5,
            help="Cantidad mínima inicial de stock (default: 5)."
        )
        parser.add_argument(
            "--stock-max", type=int, default=80,
            help="Cantidad máxima inicial de stock (default: 80)."
        )
        parser.add_argument(
            "--reorder-min", type=int, default=5,
            help="Punto de reorden mínimo (default: 5)."
        )
        parser.add_argument(
            "--reorder-max", type=int, default=20,
            help="Punto de reorden máximo (default: 20)."
        )
        parser.add_argument(
            "--force-update-stock", action="store_true",
            help="Si ya existe Stock, lo actualiza con nuevos valores."
        )

    @transaction.atomic
    def handle(self, *args, **options):
        stock_min = options["stock_min"]
        stock_max = options["stock_max"]
        reorder_min = options["reorder_min"]
        reorder_max = options["reorder_max"]
        force_update_stock = options["force_update_stock"]

        if stock_min > stock_max:
            self.stderr.write(self.style.ERROR("--stock-min no puede ser mayor a --stock-max"))
            return
        if reorder_min > reorder_max:
            self.stderr.write(self.style.ERROR("--reorder-min no puede ser mayor a --reorder-max"))
            return

        self.stdout.write(self.style.MIGRATE_HEADING(
            "==> Iniciando seeder (categorías, subcategorías, marcas, productos y stock)"
        ))

        # =========================
        # 1) CATEGORÍAS & SUBCATEGORÍAS
        # =========================
        data_subcats = {
            "Telefonía": [
                ("Smartphones Android", "Celulares Android gama baja-media-alta."),
                ("iPhone", "Línea de teléfonos Apple iPhone."),
                ("Accesorios", "Fundas, protectores, soportes, etc."),
                ("Cargadores & Power Banks", "Cargadores de pared, inalámbricos y baterías externas."),
                ("Audio BT", "Auriculares y manos libres Bluetooth."),
            ],
            "Informática": [
                ("Laptops", "Portátiles para trabajo, estudio y gaming."),
                ("Monitores", "Monitores LED/IPS/VA de distintas pulgadas."),
                ("Teclados", "Teclados membrana y mecánicos."),
                ("Mouse", "Mouse alámbrico e inalámbrico."),
                ("Almacenamiento (SSD/HDD)", "Unidades SSD y discos duros."),
                ("Red/Networking", "Routers, repetidores, tarjetas de red."),
                ("Memorias RAM", "DDR4/DDR5 para PC/Laptop."),
                ("Periféricos", "Webcams, parlantes, hubs."),
            ],
        }

        cat_objs = {}
        subcat_objs = {}

        for cat_name, subcats in data_subcats.items():
            cat_obj, _ = Categoria.objects.get_or_create(
                nombre=cat_name,
                defaults={"descripcion": f"Categoría de {cat_name.lower()}", "estado": True},
            )
            cat_objs[cat_name] = cat_obj

            for sub_name, sub_desc in subcats:
                sub_obj, _ = Subcategoria.objects.get_or_create(
                    nombre=sub_name,
                    categoria=cat_obj,
                    defaults={"descripcion": sub_desc, "estado": True},
                )
                subcat_objs[(cat_name, sub_name)] = sub_obj

        self.stdout.write(self.style.SUCCESS(f"✓ Categorías: {len(cat_objs)}"))
        self.stdout.write(self.style.SUCCESS(f"✓ Subcategorías: {len(subcat_objs)}"))

        # =========================
        # 2) MARCAS
        # =========================
        marcas_telefonia = [
            "Samsung", "Apple", "Xiaomi", "Motorola", "Realme", "OnePlus", "Huawei", "Nokia", "Honor", "ZTE"
        ]
        marcas_info = [
            "HP", "Dell", "Lenovo", "Asus", "Acer", "MSI", "Gigabyte", "Logitech",
            "Razer", "Kingston", "Crucial", "Seagate", "Western Digital", "TP-Link", "HyperX", "Corsair"
        ]
        all_marcas = sorted(set(marcas_telefonia + marcas_info))
        marca_objs = {}

        for m in all_marcas:
            mo, _ = Marca.objects.get_or_create(nombre=m, defaults={"estado": True})
            marca_objs[m] = mo

        self.stdout.write(self.style.SUCCESS(f"✓ Marcas: {len(marca_objs)}"))

        # =========================
        # 3) PRODUCTOS (>= 60)
        # =========================
        def money(num):
            return Decimal(f"{num:.2f}")

        def precio_compra_from_publico(p):  # compra ~70-82% del público
            factor = random.uniform(0.70, 0.82)
            return (p * Decimal(str(factor))).quantize(Decimal("0.01"))

        productos_def = []

        # Telefonía: Smartphones Android
        android_models = [
            ("Samsung", ["Galaxy A15", "Galaxy A25", "Galaxy A55", "Galaxy S23 FE", "Galaxy S24", "Galaxy S24+"]),
            ("Xiaomi", ["Redmi 13C", "Redmi Note 13", "Redmi Note 13 Pro", "Poco X6", "Poco F6"]),
            ("Motorola", ["Moto G14", "Moto G54", "Moto G84", "Edge 40 Neo", "Edge 50"]),
            ("Realme", ["C53", "C67", "11 Pro", "12+", "GT Neo 6"]),
            ("OnePlus", ["Nord CE 3", "Nord 3", "11R", "12R"]),
            ("Huawei", ["Nova 11i", "Nova 12 Lite", "P60 Pro"]),
            ("Nokia", ["G42 5G", "XR21"]),
            ("Honor", ["X7b", "90 Lite", "Magic6 Lite"]),
        ]
        for brand, models in android_models:
            for model in models:
                productos_def.append({
                    "cat": "Telefonía", "sub": "Smartphones Android",
                    "marca": brand,
                    "nombre": f"{brand} {model}",
                    "unidad": "unidad",
                    "precio": random.choice([1599, 1899, 2199, 2499, 2899, 3299, 3799]),
                    "desc": f"Smartphone {brand} {model} con Android."
                })

        # Telefonía: iPhone
        for model in ["iPhone 12", "iPhone 13", "iPhone 13 mini", "iPhone 14", "iPhone 14 Plus", "iPhone 15", "iPhone 15 Pro"]:
            productos_def.append({
                "cat": "Telefonía", "sub": "iPhone",
                "marca": "Apple",
                "nombre": f"Apple {model}",
                "unidad": "unidad",
                "precio": random.choice([3999, 4499, 5299, 5899, 6999]),
                "desc": f"Apple {model} con iOS."
            })

        # Telefonía: Accesorios
        for name, price in [("Fundas Silicona Universal", 69), ("Protector de Pantalla Templado", 39), ("Soporte Magnético para Auto", 99)]:
            productos_def.append({
                "cat": "Telefonía", "sub": "Accesorios",
                "marca": random.choice(["Samsung", "Xiaomi", "Motorola", "Realme", "Apple"]),
                "nombre": name, "unidad": "unidad", "precio": price, "desc": "Accesorio esencial para tu teléfono."
            })

        # Telefonía: Cargadores & Power Banks
        for name, price in [
            ("Cargador 25W USB-C", 149), ("Cargador 45W PD", 239),
            ("Power Bank 10,000 mAh", 199), ("Power Bank 20,000 mAh", 299),
            ("Cargador Inalámbrico 15W", 189),
        ]:
            productos_def.append({
                "cat": "Telefonía", "sub": "Cargadores & Power Banks",
                "marca": random.choice(["Samsung", "Xiaomi", "Apple", "Huawei", "Realme"]),
                "nombre": name, "unidad": "unidad", "precio": price, "desc": "Carga rápida para tus dispositivos."
            })

        # Telefonía: Audio BT
        for name, price in [("Auriculares TWS Básicos", 129), ("Auriculares TWS con ANC", 349), ("Manos libres BT", 119)]:
            productos_def.append({
                "cat": "Telefonía", "sub": "Audio BT",
                "marca": random.choice(["Samsung", "Xiaomi", "Realme", "Huawei", "Apple"]),
                "nombre": name, "unidad": "unidad", "precio": price, "desc": "Audio inalámbrico."
            })

        # Informática: Laptops
        laptops = [
            ("HP", ["15s", "Pavilion 14", "Victus 16"]),
            ("Dell", ["Inspiron 15", "Vostro 14", "G15"]),
            ("Lenovo", ["IdeaPad 3", "ThinkBook 14", "LOQ 15"]),
            ("Asus", ["VivoBook 15", "TUF A15", "ROG Strix G"]),
            ("Acer", ["Aspire 5", "Nitro 5"]),
            ("MSI", ["Modern 14", "Katana 15"]),
        ]
        for brand, models in laptops:
            for model in models:
                productos_def.append({
                    "cat": "Informática", "sub": "Laptops",
                    "marca": brand,
                    "nombre": f"{brand} {model}",
                    "unidad": "unidad",
                    "precio": random.choice([2999, 3499, 3999, 4699, 5299]),
                    "desc": f"Laptop {brand} {model}."
                })

        # Informática: Monitores
        for brand, model, price in [
            ("Lenovo", "G27 27'' 165Hz", 1299),
            ("Acer", "SA242Y 24'' IPS", 899),
            ("Asus", "VG259 24.5'' 144Hz", 1199),
            ("Samsung", "Odyssey G3 24'' 144Hz", 1199),
            ("AOC", "24B2XH 24'' IPS", 799),
        ]:
            productos_def.append({
                "cat": "Informática", "sub": "Monitores",
                "marca": brand, "nombre": f"{brand} {model}",
                "unidad": "unidad", "precio": price, "desc": "Monitor con buena tasa de refresco."
            })

        # Informática: Teclados & Mouse
        for brand, model, price in [("Logitech", "K380 Bluetooth", 229), ("Razer", "BlackWidow", 799), ("HyperX", "Alloy Origins", 649)]:
            productos_def.append({"cat": "Informática", "sub": "Teclados", "marca": brand, "nombre": f"{brand} {model}",
                                  "unidad": "unidad", "precio": price, "desc": "Teclado para escribir/jugar."})
        for brand, model, price in [("Logitech", "M185 Wireless", 119), ("Razer", "DeathAdder", 349), ("Corsair", "Harpoon Wireless", 329)]:
            productos_def.append({"cat": "Informática", "sub": "Mouse", "marca": brand, "nombre": f"{brand} {model}",
                                  "unidad": "unidad", "precio": price, "desc": "Mouse preciso y confiable."})

        # Informática: SSD/HDD, RAM, Networking, Periféricos
        for brand, model, price in [("Kingston", "NV2 500GB NVMe", 279), ("Crucial", "P3 1TB NVMe", 499), ("WD", "Blue 1TB SATA", 399),
                                    ("Seagate", "Barracuda 2TB", 429), ("WD", "Blue 1TB", 349)]:
            productos_def.append({"cat": "Informática", "sub": "Almacenamiento (SSD/HDD)", "marca": brand,
                                  "nombre": f"{brand} {model}", "unidad": "unidad", "precio": price, "desc": "Almacenamiento para PC/Laptop."})
        for brand, model, price in [("Kingston", "Fury 16GB DDR4 3200", 299), ("Crucial", "16GB DDR4 2666", 279), ("Corsair", "Vengeance 32GB DDR5 6000", 799)]:
            productos_def.append({"cat": "Informática", "sub": "Memorias RAM", "marca": brand,
                                  "nombre": f"{brand} {model}", "unidad": "unidad", "precio": price, "desc": "Memoria RAM de alto rendimiento."})
        for brand, model, price in [("TP-Link", "Archer AX55 Router AX3000", 599), ("TP-Link", "RE315 Repetidor AC1200", 239)]:
            productos_def.append({"cat": "Informática", "sub": "Red/Networking", "marca": brand,
                                  "nombre": f"{brand} {model}", "unidad": "unidad", "precio": price, "desc": "Soluciones de red."})
        for brand, model, price in [("Logitech", "C920 HD Pro Webcam", 499), ("Lenovo", "HUB USB-C 6 en 1", 259)]:
            productos_def.append({"cat": "Informática", "sub": "Periféricos", "marca": brand,
                                  "nombre": f"{brand} {model}", "unidad": "unidad", "precio": price, "desc": "Periféricos útiles."})

        # =========================
        # 4) Crear Productos + Stock
        # =========================
        created_products, ensured_products = 0, 0
        created_stock, updated_stock, skipped_stock = 0, 0, 0
        sec = 1

        def rand_qtys_for(sub_name: str):
            """Heurística: más stock para Accesorios/Cargadores."""
            sub = (sub_name or "").lower()
            qty = random.randint(stock_min, stock_max)
            reord = random.randint(reorder_min, reorder_max)
            if any(k in sub for k in ["accesor", "cargador", "power bank"]):
                qty = max(qty, random.randint(max(stock_min, 15), stock_max))
                reord = max(reord, random.randint(max(reorder_min, 8), reorder_max))
            return qty, reord

        for p in productos_def:
            cat = p["cat"]
            sub = p["sub"]
            marca_name = p["marca"]

            sub_obj = subcat_objs.get((cat, sub))
            marca_obj = marca_objs.get(marca_name)
            if not sub_obj or not marca_obj:
                continue

            nombre = p["nombre"]
            code_base = slugify(f"{cat}-{sub}-{nombre}")[:35]
            codigo_barra = f"PRD-{code_base}-{sec:04d}"
            sec += 1

            precio_publico = money(p["precio"])
            precio_compra = precio_compra_from_publico(precio_publico)

            producto, created = Producto.objects.get_or_create(
                codigo_barra=codigo_barra,
                defaults={
                    "nombre": nombre,
                    "descripcion": p.get("desc", ""),
                    "precio_unitario": precio_publico,
                    "precio_compra": precio_compra,
                    "unidad_medida": p.get("unidad", "unidad"),
                    "subcategoria": sub_obj,
                    "marca": marca_obj,
                    "estado": True,
                }
            )
            if created:
                created_products += 1
            else:
                ensured_products += 1

            # Crear/actualizar Stock
            qty, reord = rand_qtys_for(sub)
            stock_obj, stock_created = Stock.objects.get_or_create(
                producto=producto,
                defaults={"cantidad_actual": qty, "punto_reorden": reord}
            )
            if stock_created:
                created_stock += 1
            else:
                if force_update_stock:
                    stock_obj.cantidad_actual = qty
                    stock_obj.punto_reorden = reord
                    stock_obj.save(update_fields=["cantidad_actual", "punto_reorden", "fecha_actualizacion"])
                    updated_stock += 1
                else:
                    skipped_stock += 1

        total_products = created_products + ensured_products
        self.stdout.write(self.style.SUCCESS(f"✓ Productos creados: {created_products}"))
        self.stdout.write(self.style.SUCCESS(f"✓ Productos existentes (asegurados): {ensured_products}"))
        self.stdout.write(self.style.SUCCESS(f"✓ Total productos procesados: {total_products}"))
        self.stdout.write(self.style.SUCCESS(f"✓ Stock creados: {created_stock}"))
        if force_update_stock:
            self.stdout.write(self.style.SUCCESS(f"✓ Stock actualizados: {updated_stock}"))
        self.stdout.write(self.style.WARNING(f"• Stock saltados (ya existían): {skipped_stock}"))
        self.stdout.write(self.style.MIGRATE_LABEL("==> Seeder finalizado correctamente ✅"))
