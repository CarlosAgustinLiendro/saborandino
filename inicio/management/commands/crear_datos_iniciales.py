import uuid
from datetime import date, datetime, time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from acopio.models import (
    Anticipo,
    Campania,
    ComprobanteAcopio,
    HistorialActividad,
    PrecioReferencia,
    Productor,
    TipoMateriaPrima,
    registrar_historial,
    siguiente_numero,
)
from acopio.services import emitir_liquidacion

CLAVE = "SaborAndino2026!"


def momento(dia, hora=9, minuto=0):
    return timezone.make_aware(datetime.combine(dia, time(hora, minuto)))


class Command(BaseCommand):
    help = (
        "Crea los usuarios iniciales, carga el catálogo y los datos de Acopio de demostración "
        "(al menos 10 registros por tabla). Se puede ejecutar varias veces: no duplica registros."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        usuarios = self.crear_usuarios()
        call_command("cargar_demo", usuario="carlos")
        campania_2026 = self.crear_campanias()
        materias = self.crear_materias()
        productores = self.crear_productores()
        self.cargar_campania_2026(usuarios, campania_2026, materias, productores)
        self.stdout.write(self.style.SUCCESS(
            "Usuarios, productores, campañas, precios, recepciones, anticipos y liquidaciones cargados correctamente."
        ))

    # ------------------------------------------------------------------
    # Usuarios: los cuatro perfiles, las dos cuentas de acopiador de Cachi (Q5)
    # y solicitudes de alta para mostrar la aprobación.
    # ------------------------------------------------------------------
    def crear_usuarios(self):
        User = get_user_model()
        cuentas = [
            ("carlos", "liendrocarlosagustin@gmail.com", "Carlos Agustín", "Liendro", "hombre", "socio_gerente",
             {"is_superuser": True, "is_staff": True}),
            ("operador", "operador@saborandino.com", "María", "González", "mujer", "acopiador", {}),
            ("compras", "compras@saborandino.com", "Responsable", "de Compras", "neutral", "responsable_compras", {}),
            ("rzerpa", "rzerpa@saborandino.com", "Roberto", "Zerpa", "hombre", "socio_gerente", {}),
            ("acopiador2", "acopiador2@saborandino.com", "Ramón", "Tolaba", "hombre", "acopiador", {}),
            ("administracion", "administracion@saborandino.com", "Lucía", "Cardozo", "mujer", "administracion", {}),
            # Solicitudes de alta todavía sin resolver (personal temporario de la campaña)
            ("julio.cruz", "julio.cruz@saborandino.com", "Julio", "Cruz", "hombre", "acopiador",
             {"is_active": False, "estado": "pendiente"}),
            ("silvia.mamani", "silvia.mamani@saborandino.com", "Silvia", "Mamaní", "mujer", "acopiador",
             {"is_active": False, "estado": "pendiente"}),
            # Solicitud rechazada y cuenta dada de baja: no pueden ingresar (HU-08)
            ("pedro.vilte", "pedro.vilte@saborandino.com", "Pedro", "Vilte", "hombre", "acopiador",
             {"is_active": False, "estado": "rechazado"}),
            ("nestor.guanuco", "nestor.guanuco@saborandino.com", "Néstor", "Guanuco", "hombre", "acopiador",
             {"is_active": False}),
        ]
        usuarios = {}
        for username, email, nombre, apellido, avatar, rol, extra in cuentas:
            defaults = {
                "email": email, "first_name": nombre, "last_name": apellido, "avatar": avatar, "rol": rol,
                "is_superuser": False, "is_staff": False, "is_active": True, "estado": "aprobado",
            }
            defaults.update(extra)
            usuario = User.objects.filter(Q(username=username) | Q(email__iexact=email)).first()
            if usuario is None:
                usuario = User(username=username, **defaults)
                usuario.set_password(CLAVE)
                usuario.save()
                self.stdout.write(self.style.SUCCESS(f"Usuario '{username}' creado."))
            usuarios[username] = usuario
        return usuarios

    def crear_campanias(self):
        Campania.objects.get_or_create(
            nombre="Campaña Cosecha 2025",
            defaults={"fecha_inicio": date(2025, 1, 10), "fecha_fin": date(2025, 6, 25), "activa": False},
        )
        for anio in range(2017, 2025):
            Campania.objects.get_or_create(
                nombre=f"Campaña Cosecha {anio}",
                defaults={"fecha_inicio": date(anio, 1, 10), "fecha_fin": date(anio, 6, 25), "activa": False},
            )
        campania_2026, _ = Campania.objects.get_or_create(
            nombre="Campaña Pimiento y Especias 2026",
            defaults={"fecha_inicio": date(2026, 1, 15), "fecha_fin": date(2026, 6, 30), "activa": True},
        )
        return campania_2026

    def crear_materias(self):
        nombres = [
            "Pimiento para pimentón", "Comino criollo", "Orégano de altura", "Anís estrellado y dulce",
            "Ají seco calchaquí", "Páprika dulce", "Ají cayena", "Coriandro en grano", "Peperina", "Romero",
        ]
        return {n: TipoMateriaPrima.objects.get_or_create(nombre=n)[0] for n in nombres}

    def crear_productores(self):
        padron = [
            ("Finca Las Pailas (Familia Alancay)", "20-14285940-3", "Cachi, Salta", "+54 9 3868 49-1020"),
            ("Cooperativa Agropecuaria Calchaquí", "30-71124589-4", "San Carlos, Salta", "+54 9 3868 49-2045"),
            ("Productores Unidos de Molinos", "30-68954120-7", "Molinos, Salta", "+54 9 3868 49-3011"),
            ("Agropecuaria Cafayateña S.A.", "30-58963214-9", "Cafayate, Salta", "+54 9 3868 42-1540"),
            ("Finca La Poma Alta (Marcos Choque)", "20-22458710-5", "La Poma, Salta", "+54 9 3868 49-4088"),
            ("Asociación de Pequeños Productores Seclantás", "30-70894561-2", "Seclantás, Salta", "+54 9 3868 49-8012"),
            ("Establecimiento El Chañar (Héctor Guitián)", "20-18965412-3", "Cachi Adentro, Salta", "+54 9 3868 49-1155"),
            ("Agro San José (Faustino Mamaní)", "20-25632147-8", "San José de Cachi, Salta", "+54 9 3868 49-1240"),
            ("Finca Buena Vista (Valeriano Flores)", "20-16524890-4", "Payogasta, Salta", "+54 9 3868 49-5020"),
            ("Cooperativa Cachi Adentro Ltda.", "30-65478912-3", "Cachi, Salta", "+54 9 3868 49-1300"),
            ("Don Evaristo Colque", "20-13654789-2", "Molinos, Salta", "+54 9 3868 49-3050"),
            ("Finca El Colomé (Aromáticas)", "30-54123698-7", "Colomé, Salta", "+54 9 3868 49-3120"),
            ("Hermanos Tolaba (Finca Potrero)", "20-28745120-6", "Potrero de Payogasta, Salta", "+54 9 3868 49-5110"),
            ("Agropecuaria Santa Rosa (Fabián Burgos)", "20-21458963-1", "San Carlos, Salta", "+54 9 3868 49-2180"),
            ("Finca Las Flechas (Esteban Liendro)", "20-17854123-9", "Angastaco, Salta", "+54 9 3868 49-6010"),
            ("Productores Orgánicos de Seclantás", "30-71452369-8", "Seclantás, Salta", "+54 9 3868 49-8050"),
            ("Comunidad Originaria Cachi", "30-69852147-1", "Cachi, Salta", "+54 9 3868 49-1420"),
            ("Finca El Algarrobal (Néstor Cruz)", "20-24158963-5", "Cafayate, Salta", "+54 9 3868 42-1890"),
            ("Agropecuaria El Barreal (Raúl Ramos)", "20-19852147-4", "San Carlos, Salta", "+54 9 3868 49-2230"),
            ("Finca Las Tipas (Domingo Chaile)", "20-23654128-0", "Cachi, Salta", "+54 9 3868 49-1510"),
            ("Establecimiento San Antonio", "30-63258741-9", "Animaná, Salta", "+54 9 3868 42-2010"),
            ("Agrícola Los Sauces (Lucio Quispe)", "20-26985412-3", "Payogasta, Salta", "+54 9 3868 49-5240"),
            ("Finca Los Molles (Severo Calpanchay)", "20-15896324-7", "Molinos, Salta", "+54 9 3868 49-3220"),
            ("Emprendimiento El Churqui", "30-72154896-3", "Cachi, Salta", "+54 9 3868 49-1600"),
            ("Finca Valle Hermoso (Simón Condorí)", "20-20147852-6", "Seclantás, Salta", "+54 9 3868 49-8110"),
            ("Agro San Bernardo (Tomás Vilca)", "20-27412589-5", "La Poma, Salta", "+54 9 3868 49-4150"),
            ("Productores Asociados de Tolombón", "30-67895412-4", "Tolombón, Salta", "+54 9 3868 42-3020"),
            ("Finca Las Arcas (Felipe Morales)", "20-18452178-9", "San Carlos, Salta", "+54 9 3868 49-2310"),
            ("Establecimiento Cachi Viejo", "30-70145896-1", "Cachi, Salta", "+54 9 3868 49-1720"),
            ("Finca La Falda (Bernardino Yapura)", "20-22145896-3", "Angastaco, Salta", "+54 9 3868 49-6120"),
            ("Cooperativa Aromas del Valle", "30-71895241-0", "Molinos, Salta", "+54 9 3868 49-3340"),
            ("Finca El Cardón (Vicente Viveros)", "20-16985214-8", "Payogasta, Salta", "+54 9 3868 49-5310"),
            ("Agropecuaria Las Pircas", "30-64589632-8", "Cafayate, Salta", "+54 9 3868 42-2550"),
            ("Finca Monte Carmelo (Celso Casimiro)", "20-25412896-4", "Seclantás, Salta", "+54 9 3868 49-8230"),
            ("Establecimiento San Rafael", "30-68412596-7", "Cachi, Salta", "+54 9 3868 49-1830"),
            ("Finca La Aguada (Eusebio Lamas)", "20-21896541-2", "La Poma, Salta", "+54 9 3868 49-4220"),
            ("Agropecuaria Calchaquí Norte", "30-72654128-5", "San Carlos, Salta", "+54 9 3868 49-2450"),
            ("Finca La Candelaria (Mario Guaymás)", "20-19458712-0", "Molinos, Salta", "+54 9 3868 49-3460"),
            ("Emprendimiento Especias del Sol", "30-70589632-4", "Animaná, Salta", "+54 9 3868 42-2680"),
            ("Finca Bella Vista (Justo Zerpa)", "20-23412589-7", "Cachi, Salta", "+54 9 3868 49-1910"),
            ("Agro El Rodeo (Santos Corregidor)", "20-26145896-1", "Payogasta, Salta", "+54 9 3868 49-5420"),
            ("Finca Las Rosas (Damiano Mamaní)", "20-17452189-6", "Angastaco, Salta", "+54 9 3868 49-6230"),
            ("Establecimiento Los Pinos", "30-69124587-3", "Cafayate, Salta", "+54 9 3868 42-2890"),
            ("Finca La Puerta (Bonifacio Choque)", "20-24895632-5", "Seclantás, Salta", "+54 9 3868 49-8350"),
            ("Agropecuaria Los Sauces del Valle", "30-71325896-9", "Molinos, Salta", "+54 9 3868 49-3580"),
            ("Finca El Trébol (Crisanto Alancay)", "20-20895412-8", "Cachi, Salta", "+54 9 3868 49-1990"),
            ("Sociedad Agrícola Calchaquí", "30-65894123-6", "San Carlos, Salta", "+54 9 3868 49-2590"),
        ]
        productores = {}
        for nombre, cuit, localidad, telefono in padron:
            productores[nombre], _ = Productor.objects.get_or_create(
                nombre_completo=nombre,
                defaults={"cuit": cuit, "localidad": localidad, "telefono": telefono, "activo": True},
            )
        return productores

    # ------------------------------------------------------------------
    # Campaña 2026: precios, recepciones, anticipos y liquidaciones en orden de fecha,
    # para que la imputación FIFO vea solo lo que existía en cada momento. En una base que ya
    # tiene comprobantes o anticipos pendientes de estos productores, los importes imputados
    # pueden diferir de los de una base nueva: la regla FIFO se aplica igual.
    # ------------------------------------------------------------------
    def cargar_campania_2026(self, usuarios, campania, materias, productores):
        gerente, compras, admin = usuarios["rzerpa"], usuarios["compras"], usuarios["administracion"]
        acop1, acop2 = usuarios["operador"], usuarios["acopiador2"]
        p = productores
        p1 = p["Finca Las Pailas (Familia Alancay)"]
        p2 = p["Cooperativa Agropecuaria Calchaquí"]
        p3 = p["Productores Unidos de Molinos"]
        p4 = p["Finca La Poma Alta (Marcos Choque)"]
        p5 = p["Asociación de Pequeños Productores Seclantás"]
        p6 = p["Establecimiento El Chañar (Héctor Guitián)"]
        p7 = p["Agro San José (Faustino Mamaní)"]
        p8 = p["Finca Buena Vista (Valeriano Flores)"]
        m = materias

        # Precios vigentes desde el inicio de la campaña y dos cambios durante la campaña (Q2)
        precios_base = [
            ("Pimiento para pimentón", "2850.00"), ("Comino criollo", "4200.00"), ("Orégano de altura", "3600.00"),
            ("Anís estrellado y dulce", "4800.00"), ("Ají seco calchaquí", "3100.00"), ("Páprika dulce", "3300.00"),
            ("Ají cayena", "3400.00"), ("Coriandro en grano", "2600.00"), ("Peperina", "3900.00"),
            ("Romero", "2400.00"),
        ]
        eventos = [(momento(date(2026, 1, 15), 8), "precio", (n, v, True)) for n, v in precios_base]
        eventos += [
            (momento(date(2026, 4, 1), 8), "precio", ("Pimiento para pimentón", "3000.00", False)),
            (momento(date(2026, 4, 15), 8), "precio", ("Ají seco calchaquí", "3250.00", False)),
        ]

        # Recepciones: (fecha, productor, materia, bruto, tara, humedad, acopiador, extra)
        recepciones = [
            (date(2026, 2, 18), p1, "Pimiento para pimentón", "3450.00", "1200.00", "12.50", acop1,
             {"procedencia": "Cachi, Salta", "observaciones": "Cargamento en bolsas de arpillera en óptimas condiciones."}),
            (date(2026, 2, 25), p2, "Comino criollo", "2100.00", "950.00", "10.80", acop1,
             {"procedencia": "San Carlos, Salta", "observaciones": "Comino criollo seleccionado primera calidad."}),
            (date(2026, 3, 2), p3, "Orégano de altura", "1800.00", "850.00", "9.50", acop1,
             {"procedencia": "Molinos, Salta", "observaciones": "Orégano en hoja seca despalillada."}),
            (date(2026, 3, 5), p4, "Ají seco calchaquí", "1650.00", "420.00", "11.20", acop2, {}),
            (date(2026, 3, 9), p5, "Pimiento para pimentón", "2900.00", "880.00", "12.00", acop1, {}),
            (date(2026, 3, 12), p1, "Páprika dulce", "1320.00", "360.00", "10.50", acop2, {}),
            (date(2026, 3, 16), p6, "Anís estrellado y dulce", "780.00", "190.00", "9.00", acop1, {}),
            (date(2026, 3, 20), p7, "Pimiento para pimentón", "3100.00", "950.00", "12.80", acop2, {}),
            (date(2026, 3, 24), p8, "Ají cayena", "1180.00", "310.00", "11.00", acop1, {"rectificar": "340.00"}),
            (date(2026, 3, 27), p2, "Coriandro en grano", "1460.00", "400.00", "8.50", acop2, {}),
            (date(2026, 4, 2), p5, "Peperina", "640.00", "150.00", "10.00", acop1, {"offline": True}),
            (date(2026, 4, 6), p3, "Pimiento para pimentón", "2750.00", "820.00", "12.20", acop2, {}),
            (date(2026, 4, 20), p4, "Ají seco calchaquí", "1590.00", "400.00", "11.50", acop1, {"offline": True}),
            (date(2026, 4, 24), p6, "Romero", "720.00", "170.00", "9.80", acop2, {}),
        ]
        for i, (dia, prod, materia, bruto, tara, humedad, acop, extra) in enumerate(recepciones):
            eventos.append((momento(dia, 8, 30 + i), "recepcion", (dia, prod, materia, bruto, tara, humedad, acop, extra)))

        # Anticipos en efectivo: (fecha, productor, importe, autorizante, motivo)
        socio = "Roberto Zerpa (Socio Gerente)"
        resp = "Responsable de Compras y Acopio"
        anticipos = [
            (date(2026, 2, 10), p1, "350000.00", socio, "Anticipo de flete y jornal de cosecha."),
            (date(2026, 2, 20), p2, "500000.00", socio, "Adelanto en efectivo para acopio de comino criollo."),
            (date(2026, 2, 27), p3, "400000.00", resp, "Adelanto para la cosecha de orégano."),
            (date(2026, 3, 1), p4, "600000.00", resp, "Flete desde La Poma."),
            (date(2026, 3, 3), p5, "6200000.00", socio, "Adelanto de campaña para los socios de la asociación."),
            (date(2026, 3, 8), p1, "450000.00", resp, "Jornales de cosecha de páprika."),
            (date(2026, 3, 14), p6, "300000.00", resp, "Adelanto para el secado del anís."),
            (date(2026, 3, 18), p7, "1200000.00", socio, "Flete y bolsas de arpillera."),
            (date(2026, 3, 22), p8, "250000.00", resp, "Adelanto para la cosecha de ají cayena."),
            (date(2026, 3, 25), p2, "700000.00", resp, "Adelanto para la trilla del coriandro."),
            (date(2026, 4, 22), p6, "200000.00", resp, "Adelanto para la cosecha de romero."),
        ]
        for dia, prod, importe, autoriza, motivo in anticipos:
            eventos.append((momento(dia, 11), "anticipo", (dia, prod, importe, autoriza, motivo)))

        # Liquidaciones (Administración, unos días después de cada recepción). Las tres últimas
        # recepciones quedan pendientes; el anticipo de $6.200.000 se reparte entre dos comprobantes.
        liquidaciones = [
            (date(2026, 2, 19), p1, "Pimiento para pimentón", date(2026, 2, 18)),
            (date(2026, 3, 2), p2, "Comino criollo", date(2026, 2, 25)),
            (date(2026, 3, 6), p3, "Orégano de altura", date(2026, 3, 2)),
            (date(2026, 3, 10), p4, "Ají seco calchaquí", date(2026, 3, 5)),
            (date(2026, 3, 13), p5, "Pimiento para pimentón", date(2026, 3, 9)),
            (date(2026, 3, 17), p1, "Páprika dulce", date(2026, 3, 12)),
            (date(2026, 3, 20), p6, "Anís estrellado y dulce", date(2026, 3, 16)),
            (date(2026, 3, 25), p7, "Pimiento para pimentón", date(2026, 3, 20)),
            (date(2026, 3, 30), p8, "Ají cayena", date(2026, 3, 24)),
            (date(2026, 4, 1), p2, "Coriandro en grano", date(2026, 3, 27)),
            (date(2026, 4, 7), p5, "Peperina", date(2026, 4, 2)),
        ]
        for dia, prod, materia, recepcion in liquidaciones:
            eventos.append((momento(dia, 16), "liquidacion", (dia, prod, materia, recepcion)))

        for cuando, tipo, datos in sorted(eventos, key=lambda e: e[0]):
            if tipo == "precio":
                self.precio(campania, m[datos[0]], Decimal(datos[1]), cuando, datos[2], gerente)
            elif tipo == "recepcion":
                self.recepcion(campania, m, cuando, compras, *datos)
            elif tipo == "anticipo":
                self.anticipo(cuando, compras, *datos)
            else:
                self.liquidacion(campania, m, cuando, admin, *datos)

    def historial(self, usuario, accion, modulo, descripcion, referencia, cuando):
        evento = registrar_historial(usuario, accion, modulo, descripcion, referencia)
        HistorialActividad.objects.filter(pk=evento.pk).update(fecha_hora=cuando)

    def precio(self, campania, materia, valor, cuando, es_base, gerente):
        existentes = PrecioReferencia.objects.filter(tipo_producto=materia, campania=campania)
        ya_cargado = existentes.filter(vigente_desde__lte=cuando) if es_base else existentes.filter(
            precio_por_kg=valor, vigente_desde=cuando
        )
        if ya_cargado.exists():
            return
        PrecioReferencia.objects.create(
            tipo_producto=materia, campania=campania, precio_por_kg=valor, vigente_desde=cuando, fijado_por=gerente
        )
        self.historial(
            gerente, "PRECIO_MODIFICAR", "Precios de Referencia",
            f"Precio de referencia fijado para {materia.nombre} ({campania.nombre}): ${valor}/kg, "
            f"vigente desde {timezone.localtime(cuando).strftime('%d/%m/%Y %H:%M')}",
            f"{materia.nombre} - {campania.nombre}", cuando,
        )

    def recepcion(self, campania, materias, cuando, compras, dia, prod, materia, bruto, tara, humedad, acop, extra):
        tipo = materias[materia]
        if ComprobanteAcopio.objects.filter(productor=prod, tipo_producto=tipo, campania=campania, fecha=dia).exists():
            return
        precio = PrecioReferencia.vigente(tipo, campania, cuando)
        numero = siguiente_numero(ComprobanteAcopio, "REC-2026")
        offline = extra.get("offline", False)
        tara_cargada = extra.get("rectificar", tara)
        comprobante = ComprobanteAcopio.objects.create(
            numero=numero, productor=prod, tipo_producto=tipo, campania=campania, fecha=dia,
            procedencia=extra.get("procedencia", prod.localidad), kilos_brutos=Decimal(bruto),
            tara=Decimal(tara_cargada), porcentaje_humedad=Decimal(humedad), precio_referencia=precio.precio_por_kg,
            usuario_responsable=acop, observaciones=extra.get("observaciones", ""), fecha_hora_pesaje=cuando,
            origen_offline=offline,
            uuid_local=uuid.uuid5(uuid.NAMESPACE_URL, f"saborandino/demo/{numero}") if offline else None,
        )
        self.historial(
            acop, "RECEPCION_CREAR", "Recepción y Pesaje",
            f"Comprobante {numero} emitido para {prod.nombre_completo} ({comprobante.kilos_netos} kg de {tipo.nombre})"
            + (" · sincronizado desde Cachi" if offline else ""),
            numero, cuando,
        )
        if "rectificar" in extra:
            antes = f"Tara: {comprobante.tara} kg, Netos: {comprobante.kilos_netos} kg"
            comprobante.tara = Decimal(tara)
            comprobante.rectificado = True
            comprobante.motivo_rectificacion = (
                "Tara de cajones mal cargada en la báscula; se corrigió con la planilla de envases."
            )
            comprobante.save()
            self.historial(
                compras, "RECEPCION_RECTIFICAR", "Recepción y Pesaje",
                f"Rectificación de comprobante {numero}. Motivo: {comprobante.motivo_rectificacion} "
                f"Antes: [{antes}] -> Ahora: [Tara: {comprobante.tara} kg, Netos: {comprobante.kilos_netos} kg]",
                numero, cuando.replace(hour=12),
            )

    def anticipo(self, cuando, compras, dia, prod, importe, autoriza, motivo):
        if Anticipo.objects.filter(productor=prod, fecha=dia, importe=Decimal(importe)).exists():
            return
        numero = siguiente_numero(Anticipo, "ANT-2026")
        Anticipo.objects.create(
            numero=numero, productor=prod, fecha=dia, importe=Decimal(importe), usuario_registro=compras,
            autorizado_por=autoriza, observaciones=motivo,
        )
        self.historial(
            compras, "ANTICIPO_REGISTRAR", "Anticipos",
            f"Anticipo {numero} por ${importe} registrado para {prod.nombre_completo} (Autorizado por: {autoriza})",
            numero, cuando,
        )

    def liquidacion(self, campania, materias, cuando, admin, dia, prod, materia, recepcion):
        comprobante = ComprobanteAcopio.objects.filter(
            productor=prod, tipo_producto=materias[materia], campania=campania, fecha=recepcion
        ).first()
        if comprobante is None or hasattr(comprobante, "liquidacion") or comprobante.pendiente_revision:
            return
        liquidacion = emitir_liquidacion(comprobante, admin, fecha_liquidacion=dia)
        evento = HistorialActividad.objects.filter(
            accion="LIQUIDACION_EMITIR", comprobante_relacionado=liquidacion.numero
        ).latest("id")
        HistorialActividad.objects.filter(pk=evento.pk).update(fecha_hora=cuando)
