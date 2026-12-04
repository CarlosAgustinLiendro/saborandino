import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from .models import (
    Productor,
    Campania,
    TipoMateriaPrima,
    PrecioReferencia,
    ComprobanteAcopio,
    Anticipo,
    Liquidacion,
    HistorialActividad,
)

User = get_user_model()


class AcopioFlujosPrincipalesTests(TestCase):
    def setUp(self):
        self.gerente = User.objects.create_superuser(
            username="gerente_test",
            email="gerente@saborandino.com",
            password="GerentePassword2026!",
            first_name="Roberto",
            last_name="Zerpa",
        )
        self.acopiador = User.objects.create_user(
            username="acopiador_cachi",
            email="acopiador@saborandino.com",
            password="AcopiadorPassword2026!",
            first_name="María",
            last_name="González",
            is_active=True,
            estado="aprobado",
        )
        self.productor = Productor.objects.create(
            nombre_completo="Finca Las Pailas (Familia Alancay)",
            cuit="20-14285940-3",
            localidad="Cachi, Salta",
        )
        self.campania = Campania.objects.create(
            nombre="Campaña 2026 Test",
            fecha_inicio=date(2026, 1, 1),
            fecha_fin=date(2026, 6, 30),
        )
        self.tipo_producto = TipoMateriaPrima.objects.create(
            nombre="Pimiento para pimentón"
        )
        self.precio_ref = PrecioReferencia.objects.create(
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            precio_por_kg=Decimal("2850.00"),
            vigente_desde=timezone.make_aware(datetime(2026, 1, 1, 8, 0)),
            fijado_por=self.gerente,
        )

    def test_calculo_kilos_netos_y_validacion_tara(self):
        """Calcula kilos netos (bruto - tara) y valida que bruto > tara."""
        comprobante = ComprobanteAcopio(
            numero="REC-2026-TEST1",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 2, 20),
            kilos_brutos=Decimal("3500.00"),
            tara=Decimal("1200.00"),
            porcentaje_humedad=Decimal("12.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        comprobante.full_clean()
        comprobante.save()
        self.assertEqual(comprobante.kilos_netos, Decimal("2300.00"))

        # Validar rechazo si bruto <= tara
        comprobante_invalido = ComprobanteAcopio(
            numero="REC-2026-TEST2",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 2, 20),
            kilos_brutos=Decimal("1000.00"),
            tara=Decimal("1200.00"),
            porcentaje_humedad=Decimal("12.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        with self.assertRaises(ValidationError):
            comprobante_invalido.full_clean()

    def test_emision_comprobante_humedad_y_detalle(self):
        """Humedad en rango 0-100%, vista de comprobante imprimible."""
        client = Client(SERVER_NAME="localhost")
        client.force_login(self.acopiador)

        resp = client.post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id,
                "tipo_producto": self.tipo_producto.id,
                "campania": self.campania.id,
                "fecha": "2026-03-01",
                "procedencia": "Cachi Adentro",
                "kilos_brutos": "4000.00",
                "tara": "1500.00",
                "porcentaje_humedad": "11.5",
                "observaciones": "Lote impecable",
            },
        )
        # Redirige al detalle del nuevo comprobante
        self.assertEqual(resp.status_code, 302)
        comprobante = ComprobanteAcopio.objects.get(numero="REC-2026-001")
        self.assertEqual(comprobante.kilos_netos, Decimal("2500.00"))

        # Acceder a la vista de comprobante oficial
        resp_detalle = client.get(reverse("acopio:recepcion_detalle", args=[comprobante.id]))
        self.assertEqual(resp_detalle.status_code, 200)
        self.assertContains(resp_detalle, "COMPROBANTE DE ACOPIO")
        self.assertContains(resp_detalle, "REC-2026-001")
        self.assertContains(resp_detalle, "2.500")

    def test_precios_referencia_restringido_a_socio_gerente(self):
        """Solo el Socio Gerente (superuser) puede fijar o modificar precios."""
        client_acopiador = Client(SERVER_NAME="localhost")
        client_acopiador.force_login(self.acopiador)
        resp_denegado = client_acopiador.get(reverse("acopio:precio_crear"))
        # Operador común no tiene permiso
        self.assertEqual(resp_denegado.status_code, 403)

        client_gerente = Client(SERVER_NAME="localhost")
        client_gerente.force_login(self.gerente)
        resp_permitido = client_gerente.get(reverse("acopio:precio_crear"))
        self.assertEqual(resp_permitido.status_code, 200)

        # Gerente modifica el precio
        resp_mod = client_gerente.post(
            reverse("acopio:precio_editar", args=[self.precio_ref.id]),
            {
                "tipo_producto": self.tipo_producto.id,
                "campania": self.campania.id,
                "precio_por_kg": "3200.00",
            },
        )
        self.assertEqual(resp_mod.status_code, 302)
        # Q2: el precio anterior no se sobrescribe; el nuevo queda vigente
        self.precio_ref.refresh_from_db()
        self.assertEqual(self.precio_ref.precio_por_kg, Decimal("2850.00"))
        self.assertEqual(PrecioReferencia.objects.count(), 2)
        vigente = PrecioReferencia.vigente(self.tipo_producto, self.campania)
        self.assertEqual(vigente.precio_por_kg, Decimal("3200.00"))

    def test_registro_anticipo_y_validacion_importe(self):
        """Registro de anticipo en efectivo con rechazo de importes <= 0."""
        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)

        # Rechazar importe <= 0
        resp_error = client.post(
            reverse("acopio:anticipo_crear"),
            {
                "productor": self.productor.id,
                "fecha": "2026-02-15",
                "importe": "-1000.00",
                "autorizado_por": "Roberto Zerpa",
            },
        )
        self.assertEqual(Anticipo.objects.count(), 0)

        # Aceptar importe positivo
        resp_ok = client.post(
            reverse("acopio:anticipo_crear"),
            {
                "productor": self.productor.id,
                "fecha": "2026-02-15",
                "importe": "150000.00",
                "autorizado_por": "Roberto Zerpa",
                "observaciones": "Anticipo de cosecha",
            },
        )
        self.assertEqual(resp_ok.status_code, 302)
        anticipo = Anticipo.objects.first()
        self.assertEqual(anticipo.importe, Decimal("150000.00"))
        self.assertFalse(anticipo.imputado)

    def test_liquidacion_saldo_vencimiento_30_dias_y_sin_duplicar(self):
        """
        Liquidación calcula bruto, descuenta anticipos sin duplicar,
        establece vencimiento a 30 días corridos e incluye aclaración fiscal.
        """
        # Crear anticipo de $ 100.000
        anticipo = Anticipo.objects.create(
            numero="ANT-TEST-001",
            productor=self.productor,
            fecha=date(2026, 2, 1),
            importe=Decimal("100000.00"),
            usuario_registro=self.gerente,
            autorizado_por="Roberto Zerpa",
            imputado=False,
        )

        # Crear comprobante de 1000 kg a $ 2850 = $ 2.850.000 bruto
        comprobante = ComprobanteAcopio.objects.create(
            numero="REC-TEST-LIQ",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 2, 10),
            kilos_brutos=Decimal("2000.00"),
            tara=Decimal("1000.00"),
            kilos_netos=Decimal("1000.00"),
            porcentaje_humedad=Decimal("12.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)

        # Generar liquidación
        resp_gen = client.get(reverse("acopio:liquidacion_generar", args=[comprobante.id]))
        self.assertEqual(resp_gen.status_code, 302)

        liquidacion = Liquidacion.objects.get(comprobante=comprobante)
        self.assertEqual(liquidacion.importe_bruto, Decimal("2850000.00"))
        self.assertEqual(liquidacion.total_anticipos, Decimal("100000.00"))
        self.assertEqual(liquidacion.saldo_neto, Decimal("2750000.00"))

        # Vencimiento debe ser exactamente 30 días corridos desde comprobante.fecha
        self.assertEqual(liquidacion.fecha_vencimiento, comprobante.fecha + timedelta(days=30))

        # Verificar que el anticipo quedó marcado como imputado
        anticipo.refresh_from_db()
        self.assertTrue(anticipo.imputado)

        # Verificar comprobante impreso con aclaración fiscal
        resp_det = client.get(reverse("acopio:liquidacion_detalle", args=[liquidacion.id]))
        self.assertEqual(resp_det.status_code, 200)
        self.assertContains(resp_det, "El presente comprobante interno de liquidación no reemplaza una factura fiscal.")

    def test_reestablecer_password_flujo_seguro_correo(self):
        """Prueba que el reseteo de contraseña requiere confirmación vía enlace seguro por correo."""
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes

        client = Client(SERVER_NAME="localhost")
        # 1. Pantalla de solicitud de enlace por correo
        resp_get = client.get(reverse("cuentas:reestablecer"))
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, "Enviar enlace a mi correo")

        # 2. Solicitar enlace para el correo del usuario
        resp_post = client.post(
            reverse("cuentas:reestablecer"),
            {"email": "acopiador@saborandino.com"},
        )
        self.assertEqual(resp_post.status_code, 302)
        self.assertTrue(resp_post.url.startswith(reverse("cuentas:reestablecer_enviado")))

        resp_enviado = client.get(resp_post.url)
        self.assertEqual(resp_enviado.status_code, 200)
        self.assertContains(resp_enviado, "¡Revisá tu correo!")

        # 3. Acceder al enlace con token criptográfico
        token = default_token_generator.make_token(self.acopiador)
        uidb64 = urlsafe_base64_encode(force_bytes(self.acopiador.pk))
        confirmar_url = reverse(
            "cuentas:reestablecer_confirmar",
            kwargs={"uidb64": uidb64, "token": token},
        )

        resp_conf = client.get(confirmar_url)
        self.assertEqual(resp_conf.status_code, 200)
        self.assertContains(resp_conf, "Definir nueva contraseña")

        # 4. Establecer la nueva contraseña
        nueva_clave = "NuevaClaveSegura2026!"
        resp_cambio = client.post(
            confirmar_url,
            {"password1": nueva_clave, "password2": nueva_clave},
        )
        self.assertEqual(resp_cambio.status_code, 302)
        self.assertRedirects(resp_cambio, reverse("cuentas:login"))

        # 5. Iniciar sesión con la nueva clave restablecida vía login
        resp_login = client.post(
            reverse("cuentas:login"),
            {"username": "acopiador_cachi", "password": nueva_clave},
        )
        self.assertEqual(resp_login.status_code, 302)
        self.assertRedirects(resp_login, reverse("inicio:home"))

    # ==========================================================================
    # CASOS DE PRUEBA DE LA MATRIZ DE ACEPTACIÓN DEL INFORME (PÁGINA 15)
    # ==========================================================================

    def test_matriz_01_crear_comprobante_completo_y_rechazar_vacios(self):
        """Matriz P1: Crear comprobante con datos completos; rechazar campos obligatorios vacíos."""
        client = Client(SERVER_NAME="localhost")
        client.force_login(self.acopiador)

        # 1. Intento con campos vacíos
        resp_vacio = client.post(reverse("acopio:recepcion_crear"), {})
        self.assertEqual(resp_vacio.status_code, 200)
        self.assertTrue(resp_vacio.context["form"].errors)

        # 2. Envío con datos completos y válidos
        resp_ok = client.post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id,
                "tipo_producto": self.tipo_producto.id,
                "campania": self.campania.id,
                "fecha": "2026-03-10",
                "procedencia": "Finca Las Pailas, Cachi",
                "kilos_brutos": "5200.00",
                "tara": "1200.00",
                "porcentaje_humedad": "10.5",
                "observaciones": "Entrega de prueba",
            },
        )
        self.assertEqual(resp_ok.status_code, 302)
        nuevo_comp = ComprobanteAcopio.objects.get(kilos_brutos=Decimal("5200.00"))
        self.assertEqual(nuevo_comp.kilos_netos, Decimal("4000.00"))

    def test_matriz_02_simular_18_entradas_jornada_y_recuperar_por_filtros(self):
        """Matriz P1: Registrar 18 entradas de prueba en una jornada simulada y recuperarlas por filtros."""
        fecha_simulada = date(2026, 3, 15)
        for i in range(1, 19):
            ComprobanteAcopio.objects.create(
                numero=f"REC-2026-SIM-{i:03d}",
                productor=self.productor,
                tipo_producto=self.tipo_producto,
                campania=self.campania,
                fecha=fecha_simulada,
                kilos_brutos=Decimal("3000.00") + Decimal(i * 10),
                tara=Decimal("1000.00"),
                porcentaje_humedad=Decimal("11.0"),
                precio_referencia=Decimal("2850.00"),
                usuario_responsable=self.acopiador,
            )

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.acopiador)

        # Recuperar por filtro de fecha de la jornada
        resp = client.get(reverse("acopio:recepciones_lista"), {"fecha": "2026-03-15"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["comprobantes"].count(), 18)

    def test_matriz_03_bruto_100_tara_2_netos_98_y_casos_borde(self):
        """Matriz P1: Probar bruto 100 kg / tara 2 kg -> 98 kg netos; casos borde bruto <= tara -> ValidationError."""
        # 1. Caso base 100 kg / 2 kg = 98 kg
        comp_98 = ComprobanteAcopio(
            numero="REC-2026-98KG",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 20),
            kilos_brutos=Decimal("100.00"),
            tara=Decimal("2.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        comp_98.full_clean()
        comp_98.save()
        self.assertEqual(comp_98.kilos_netos, Decimal("98.00"))

        # 2. Caso borde: bruto == tara (100 kg == 100 kg) -> debe rechazarse
        comp_igual = ComprobanteAcopio(
            numero="REC-2026-IGUAL",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 20),
            kilos_brutos=Decimal("100.00"),
            tara=Decimal("100.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        with self.assertRaises(ValidationError):
            comp_igual.full_clean()

        # 3. Caso borde: bruto < tara (80 kg < 100 kg) -> debe rechazarse
        comp_menor = ComprobanteAcopio(
            numero="REC-2026-MENOR",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 20),
            kilos_brutos=Decimal("80.00"),
            tara=Decimal("100.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        with self.assertRaises(ValidationError):
            comp_menor.full_clean()

    def test_matriz_04_denegar_cambio_precio_acopiador_y_administracion(self):
        """Matriz P1: Intentar cambiar precio con perfil Acopiador y Administración; ambas operaciones deben negarse (403)."""
        admin_user = User.objects.create_user(
            username="admin_salta",
            email="admin_salta@saborandino.com",
            password="AdminPassword2026!",
            is_active=True,
            estado="aprobado",
            rol="administracion",
        )

        client = Client(SERVER_NAME="localhost")

        # Intento de Acopiador -> Denegado 403
        client.force_login(self.acopiador)
        self.assertEqual(client.get(reverse("acopio:precio_crear")).status_code, 403)
        self.assertEqual(
            client.post(
                reverse("acopio:precio_editar", args=[self.precio_ref.id]),
                {"tipo_producto": self.tipo_producto.id, "campania": self.campania.id, "precio_por_kg": "5000.00"},
            ).status_code,
            403,
        )

        # Intento de Administración -> Denegado 403
        client.force_login(admin_user)
        self.assertEqual(client.get(reverse("acopio:precio_crear")).status_code, 403)
        self.assertEqual(
            client.post(
                reverse("acopio:precio_editar", args=[self.precio_ref.id]),
                {"tipo_producto": self.tipo_producto.id, "campania": self.campania.id, "precio_por_kg": "5000.00"},
            ).status_code,
            403,
        )

    def test_matriz_05_anticipos_multiples_productores_y_consulta(self):
        """Matriz P2: Crear anticipos de distintos importes para productores diferentes y comprobar consultas, autor y fecha."""
        prod2 = Productor.objects.create(
            nombre_completo="Cooperativa Calchaquí",
            cuit="30-71122334-9",
            localidad="San Carlos, Salta",
        )
        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)

        # Anticipo 1
        client.post(
            reverse("acopio:anticipo_crear"),
            {"productor": self.productor.id, "fecha": "2026-03-01", "importe": "80000.00", "autorizado_por": "Roberto Zerpa"},
        )
        # Anticipo 2
        client.post(
            reverse("acopio:anticipo_crear"),
            {"productor": prod2.id, "fecha": "2026-03-02", "importe": "120000.00", "autorizado_por": "Roberto Zerpa"},
        )

        resp_list = client.get(reverse("acopio:anticipos_lista"))
        self.assertEqual(resp_list.status_code, 200)
        self.assertEqual(resp_list.context["anticipos"].count(), 2)

        # Consulta con filtro por productor 2
        resp_filtro = client.get(reverse("acopio:anticipos_lista"), {"q": "Cooperativa"})
        self.assertEqual(resp_filtro.context["anticipos"].count(), 1)
        self.assertEqual(resp_filtro.context["anticipos"].first().importe, Decimal("120000.00"))

    def test_matriz_06_ingreso_ultimo_dia_mes_vencimiento_30_dias_corridos(self):
        """Matriz P2: Probar ingresos el último día del mes y comprobar vencimiento a 30 días corridos."""
        # 31 de Enero de 2026 + 30 días corridos = 2 de Marzo de 2026 (2026 no es bisiesto, Feb tiene 28 días)
        fecha_ingreso = date(2026, 1, 31)
        comp = ComprobanteAcopio.objects.create(
            numero="REC-2026-ENERO31",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=fecha_ingreso,
            kilos_brutos=Decimal("2000.00"),
            tara=Decimal("500.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)
        client.get(reverse("acopio:liquidacion_generar", args=[comp.id]))

        liq = Liquidacion.objects.get(comprobante=comp)
        fecha_esperada = fecha_ingreso + timedelta(days=30)
        self.assertEqual(liq.fecha_vencimiento, fecha_esperada)
        self.assertEqual(liq.fecha_vencimiento, date(2026, 3, 2))

    def test_matriz_07_no_duplicar_anticipos_imputados_en_liquidaciones(self):
        """Matriz P2: Verificar la liquidación y no duplicar anticipos imputados."""
        # Crear un anticipo de $ 50.000
        ant = Anticipo.objects.create(
            numero="ANT-2026-UNICO",
            productor=self.productor,
            fecha=date(2026, 3, 1),
            importe=Decimal("50000.00"),
            usuario_registro=self.gerente,
            autorizado_por="Roberto Zerpa",
            imputado=False,
        )

        # Comprobante 1: 1000 kg a $ 2850 = $ 2.850.000
        comp1 = ComprobanteAcopio.objects.create(
            numero="REC-2026-COMP1",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 2),
            kilos_brutos=Decimal("2000.00"),
            tara=Decimal("1000.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )

        # Comprobante 2: 1000 kg a $ 2850 = $ 2.850.000
        comp2 = ComprobanteAcopio.objects.create(
            numero="REC-2026-COMP2",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 3),
            kilos_brutos=Decimal("2000.00"),
            tara=Decimal("1000.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)

        # Primera liquidación: Debe descontar los $ 50.000
        client.get(reverse("acopio:liquidacion_generar", args=[comp1.id]))
        liq1 = Liquidacion.objects.get(comprobante=comp1)
        self.assertEqual(liq1.total_anticipos, Decimal("50000.00"))
        self.assertEqual(liq1.saldo_neto, Decimal("2800000.00"))

        ant.refresh_from_db()
        self.assertTrue(ant.imputado)

        # Segunda liquidación del mismo productor: NO debe descontar el anticipo nuevamente (debe ser $ 0)
        client.get(reverse("acopio:liquidacion_generar", args=[comp2.id]))
        liq2 = Liquidacion.objects.get(comprobante=comp2)
        self.assertEqual(liq2.total_anticipos, Decimal("0.00"))
        self.assertEqual(liq2.saldo_neto, Decimal("2850000.00"))

    def test_matriz_08_filtros_productor_campania_y_exportar_csv(self):
        """Matriz P1/P2: Aplicar filtros de productor/campaña, exportar la consulta y comparar su contenido con la pantalla."""
        comp = ComprobanteAcopio.objects.create(
            numero="REC-2026-CSV1",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 25),
            kilos_brutos=Decimal("4000.00"),
            tara=Decimal("1000.00"),
            porcentaje_humedad=Decimal("10.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.acopiador)

        # 1. Consulta en pantalla con filtros
        resp_pantalla = client.get(
            reverse("acopio:reportes"),
            {"productor": self.productor.id, "campania": self.campania.id},
        )
        self.assertEqual(resp_pantalla.status_code, 200)
        self.assertContains(resp_pantalla, "REC-2026-CSV1")
        self.assertContains(resp_pantalla, "3.000")

        # 2. Descarga del archivo CSV exportado
        resp_csv = client.get(
            reverse("acopio:reportes_exportar_csv"),
            {"tipo": "recepciones", "productor": self.productor.id, "campania": self.campania.id},
        )
        self.assertEqual(resp_csv.status_code, 200)
        self.assertEqual(resp_csv["Content-Type"], "text/csv; charset=utf-8")
        csv_contenido = resp_csv.content.decode("utf-8")
        self.assertIn("REC-2026-CSV1", csv_contenido)
        self.assertIn("3000.00", csv_contenido)
        self.assertIn("Finca Las Pailas", csv_contenido)

    def test_rectificacion_autorizada_sin_borrado_silencioso(self):
        """Pág. 8 y 14: Rectificaciones autorizadas conservando el historial sin borrado."""
        comp = ComprobanteAcopio.objects.create(
            numero="REC-2026-RECTIF",
            productor=self.productor,
            tipo_producto=self.tipo_producto,
            campania=self.campania,
            fecha=date(2026, 3, 26),
            kilos_brutos=Decimal("5000.00"),
            tara=Decimal("1500.00"),
            porcentaje_humedad=Decimal("12.0"),
            precio_referencia=Decimal("2850.00"),
            usuario_responsable=self.acopiador,
        )
        self.assertEqual(comp.kilos_netos, Decimal("3500.00"))

        client = Client(SERVER_NAME="localhost")
        client.force_login(self.gerente)

        # Rectificar tara a 1200 kg con motivo justificado
        resp_rect = client.post(
            reverse("acopio:recepcion_rectificar", args=[comp.id]),
            {
                "kilos_brutos": "5000.00",
                "tara": "1200.00",
                "porcentaje_humedad": "11.0",
                "observaciones": "Báscula recalibrada",
                "motivo_rectificacion": "Error de tara de acoplado - Autorizado por Roberto Zerpa",
            },
        )
        self.assertEqual(resp_rect.status_code, 302)
        comp.refresh_from_db()
        self.assertTrue(comp.rectificado)
        self.assertEqual(comp.kilos_netos, Decimal("3800.00"))
        self.assertIn("Error de tara", comp.motivo_rectificacion)

        # Verificar que quedó registrado en el Historial de Actividades
        ultimo_evento = HistorialActividad.objects.filter(accion="RECEPCION_RECTIFICAR").first()
        self.assertIsNotNone(ultimo_evento)
        self.assertIn("REC-2026-RECTIF", ultimo_evento.descripcion)

    def test_ficha_productor_integral(self):
        """Módulo 2 (Pág. 11-12): Ficha integral del productor con todos sus comprobantes y balances."""
        client = Client(SERVER_NAME="localhost")
        client.force_login(self.acopiador)

        resp = client.get(reverse("acopio:productor_detalle", args=[self.productor.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Finca Las Pailas", resp.context["productor"].nombre_completo)
        self.assertContains(resp, "Ficha Integral de Productor")



def _momento(*args):
    return timezone.make_aware(datetime(*args))


class RespuestasProductOwnerTests(TestCase):
    """Reglas que el referente definió como Product Owner (Anexo A del informe: Q1 a Q5 y SR1)."""

    def setUp(self):
        self.gerente = User.objects.create_superuser(
            username="gerente_po", email="gerente_po@saborandino.com", password="GerentePassword2026!"
        )
        self.compras = User.objects.create_user(
            username="compras_po", email="compras_po@saborandino.com", password="ComprasPassword2026!",
            is_active=True, estado="aprobado", rol="responsable_compras",
        )
        self.acopiador = User.objects.create_user(
            username="acopiador_po", email="acopiador_po@saborandino.com", password="AcopiadorPassword2026!",
            is_active=True, estado="aprobado", rol="acopiador",
        )
        self.productor = Productor.objects.create(nombre_completo="Finca Prueba FIFO")
        self.campania = Campania.objects.create(
            nombre="Campaña PO", fecha_inicio=date(2026, 1, 1), fecha_fin=date(2026, 12, 31)
        )
        self.tipo = TipoMateriaPrima.objects.create(nombre="Comino PO")
        self.precio = PrecioReferencia.objects.create(
            tipo_producto=self.tipo, campania=self.campania, precio_por_kg=Decimal("1000.00"),
            vigente_desde=_momento(2026, 1, 1, 8, 0), fijado_por=self.gerente,
        )

    def comprobante(self, numero, fecha, netos):
        return ComprobanteAcopio.objects.create(
            numero=numero, productor=self.productor, tipo_producto=self.tipo, campania=self.campania,
            fecha=fecha, kilos_brutos=Decimal(netos) + 100, tara=Decimal("100"),
            precio_referencia=Decimal("1000.00"), usuario_responsable=self.acopiador,
        )

    def anticipo(self, numero, fecha, importe):
        return Anticipo.objects.create(
            numero=numero, productor=self.productor, fecha=fecha, importe=Decimal(importe),
            usuario_registro=self.compras,
        )

    def cliente(self, usuario):
        client = Client(SERVER_NAME="localhost")
        client.force_login(usuario)
        return client

    def liquidar(self, comprobante):
        self.cliente(self.gerente).get(reverse("acopio:liquidacion_generar", args=[comprobante.id]))
        return Liquidacion.objects.filter(comprobante=comprobante).first()

    def sincronizar(self, uuid_local, fecha_hora_pesaje, bruto="1100.00", fecha="2026-03-10"):
        return self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
                "fecha": fecha, "procedencia": "Cachi, Salta", "kilos_brutos": bruto, "tara": "100.00",
                "porcentaje_humedad": "10.0", "uuid_local": uuid_local, "fecha_hora_pesaje": fecha_hora_pesaje,
            },
            HTTP_X_SINCRONIZACION="1",
        )

    def test_q1_excedente_del_anticipo_pasa_al_siguiente_comprobante(self):
        ant = self.anticipo("ANT-PO-1", date(2026, 1, 20), "150000.00")
        comp1 = self.comprobante("REC-PO-1", date(2026, 2, 1), "100")  # $ 100.000
        comp2 = self.comprobante("REC-PO-2", date(2026, 2, 5), "100")  # $ 100.000

        liq1 = self.liquidar(comp1)
        self.assertEqual(liq1.total_anticipos, Decimal("100000.00"))
        self.assertEqual(liq1.saldo_neto, Decimal("0.00"))
        ant.refresh_from_db()
        self.assertFalse(ant.imputado)
        self.assertEqual(ant.saldo_pendiente, Decimal("50000.00"))

        liq2 = self.liquidar(comp2)
        self.assertEqual(liq2.total_anticipos, Decimal("50000.00"))
        self.assertEqual(liq2.saldo_neto, Decimal("50000.00"))
        ant.refresh_from_db()
        self.assertTrue(ant.imputado)
        self.assertEqual(ant.saldo_pendiente, Decimal("0.00"))

    def test_q1_un_comprobante_nuevo_no_toma_el_anticipo_del_mas_antiguo(self):
        self.anticipo("ANT-PO-2", date(2026, 1, 20), "80000.00")
        viejo = self.comprobante("REC-PO-VIEJO", date(2026, 2, 1), "100")
        nuevo = self.comprobante("REC-PO-NUEVO", date(2026, 2, 5), "100")

        self.assertEqual(self.liquidar(nuevo).total_anticipos, Decimal("0.00"))
        self.assertEqual(self.liquidar(viejo).total_anticipos, Decimal("80000.00"))

    def test_q1_rectificacion_que_baja_el_bruto_libera_el_excedente(self):
        ant = self.anticipo("ANT-PO-3", date(2026, 1, 20), "100000.00")
        comp1 = self.comprobante("REC-PO-R1", date(2026, 2, 1), "100")
        comp2 = self.comprobante("REC-PO-R2", date(2026, 2, 5), "100")
        self.assertEqual(self.liquidar(comp1).total_anticipos, Decimal("100000.00"))

        self.cliente(self.gerente).post(
            reverse("acopio:recepcion_rectificar", args=[comp1.id]),
            {"kilos_brutos": "160.00", "tara": "100.00", "porcentaje_humedad": "10.0",
             "observaciones": "", "motivo_rectificacion": "Kilos mal cargados"},
        )
        liq1 = Liquidacion.objects.get(comprobante=comp1)
        self.assertEqual(liq1.importe_bruto, Decimal("60000.00"))
        self.assertEqual(liq1.total_anticipos, Decimal("60000.00"))
        self.assertEqual(liq1.saldo_neto, Decimal("0.00"))
        ant.refresh_from_db()
        self.assertEqual(ant.saldo_pendiente, Decimal("40000.00"))
        self.assertEqual(self.liquidar(comp2).total_anticipos, Decimal("40000.00"))

    def test_q2_cambio_de_precio_crea_registro_y_conserva_el_historial(self):
        resp = self.cliente(self.gerente).post(
            reverse("acopio:precio_editar", args=[self.precio.id]),
            {"tipo_producto": self.tipo.id, "campania": self.campania.id, "precio_por_kg": "1500.00"},
        )
        self.assertEqual(resp.status_code, 302)
        self.precio.refresh_from_db()
        self.assertEqual(self.precio.precio_por_kg, Decimal("1000.00"))
        self.assertEqual(PrecioReferencia.vigente(self.tipo, self.campania).precio_por_kg, Decimal("1500.00"))

        lista = self.cliente(self.acopiador).get(reverse("acopio:precios_lista"))
        self.assertEqual([p.precio_por_kg for p in lista.context["precios"]], [Decimal("1500.00")])
        self.assertEqual([p.precio_por_kg for p in lista.context["historial"]], [Decimal("1000.00")])

    def test_sr1_recepcion_sincronizada_usa_el_precio_vigente_al_pesaje(self):
        PrecioReferencia.objects.create(
            tipo_producto=self.tipo, campania=self.campania, precio_por_kg=Decimal("1500.00"),
            vigente_desde=_momento(2026, 3, 10, 12, 0), fijado_por=self.gerente,
        )
        antes = self.sincronizar(str(uuid.uuid4()), "2026-03-10T09:00:00-03:00")
        despues = self.sincronizar(str(uuid.uuid4()), "2026-03-10T15:00:00-03:00", bruto="1200.00")
        self.assertEqual(antes.status_code, 201)
        self.assertEqual(despues.status_code, 201)
        self.assertEqual(
            ComprobanteAcopio.objects.get(numero=antes.json()["numero"]).precio_referencia, Decimal("1000.00")
        )
        comp = ComprobanteAcopio.objects.get(numero=despues.json()["numero"])
        self.assertEqual(comp.precio_referencia, Decimal("1500.00"))
        self.assertTrue(comp.origen_offline)

        # Fuera de la sincronización, la fecha y hora enviada por el navegador no elige el precio
        self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {"productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
             "fecha": "2026-03-11", "procedencia": "Cachi, Salta", "kilos_brutos": "1300.00", "tara": "100.00",
             "porcentaje_humedad": "10.0", "fecha_hora_pesaje": "2026-01-02T09:00:00-03:00"},
        )
        online = ComprobanteAcopio.objects.get(fecha=date(2026, 3, 11))
        self.assertEqual(online.precio_referencia, Decimal("1500.00"))
        self.assertFalse(online.origen_offline)

    def test_sin_precio_vigente_al_pesaje_se_rechaza_la_recepcion(self):
        resp = self.sincronizar(str(uuid.uuid4()), "2025-12-31T09:00:00-03:00")
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()["ok"])
        sin_precio = TipoMateriaPrima.objects.create(nombre="Sin precio PO")
        online = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {"productor": self.productor.id, "tipo_producto": sin_precio.id, "campania": self.campania.id,
             "fecha": "2026-03-10", "procedencia": "Cachi, Salta", "kilos_brutos": "1100.00", "tara": "100.00",
             "porcentaje_humedad": "10.0"},
        )
        self.assertEqual(online.status_code, 200)
        self.assertContains(online, "No hay un precio de referencia vigente")
        self.assertEqual(ComprobanteAcopio.objects.count(), 0)

    def test_q4_carga_en_linea_igual_a_una_sincronizada_tambien_queda_para_revision(self):
        self.sincronizar(str(uuid.uuid4()), "2026-03-10T09:00:00-03:00")
        self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {"productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
             "fecha": "2026-03-10", "procedencia": "Cachi, Salta", "kilos_brutos": "1100.00", "tara": "100.00",
             "porcentaje_humedad": "10.0"},
        )
        self.assertEqual(ComprobanteAcopio.objects.filter(pendiente_revision=True).count(), 2)

    def test_q1_comprobante_en_revision_no_retiene_anticipos(self):
        self.anticipo("ANT-PO-4", date(2026, 1, 20), "80000.00")
        en_revision = self.comprobante("REC-PO-REV", date(2026, 2, 1), "100")
        en_revision.pendiente_revision = True
        en_revision.save()
        nuevo = self.comprobante("REC-PO-OK", date(2026, 2, 5), "100")
        self.assertEqual(self.liquidar(nuevo).total_anticipos, Decimal("80000.00"))

    def test_q4_uuid_repetido_no_duplica_y_carga_doble_queda_para_revision(self):
        u = str(uuid.uuid4())
        self.assertEqual(self.sincronizar(u, "2026-03-10T09:00:00-03:00").status_code, 201)
        repetido = self.sincronizar(u, "2026-03-10T09:00:00-03:00")
        self.assertEqual(repetido.status_code, 200)
        self.assertTrue(repetido.json()["ya_registrado"])
        self.assertEqual(ComprobanteAcopio.objects.count(), 1)

        doble = self.sincronizar(str(uuid.uuid4()), "2026-03-10T09:05:00-03:00")
        self.assertTrue(doble.json()["pendiente_revision"])
        self.assertEqual(ComprobanteAcopio.objects.filter(pendiente_revision=True).count(), 2)

        comp = ComprobanteAcopio.objects.get(numero=doble.json()["numero"])
        self.assertIsNone(self.liquidar(comp))

        self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_revisar", args=[comp.id]), {"nota": "Son dos entregas distintas"}
        )
        comp.refresh_from_db()
        self.assertFalse(comp.pendiente_revision)
        self.assertTrue(HistorialActividad.objects.filter(accion="RECEPCION_REVISAR").exists())
        self.assertIsNotNone(self.liquidar(comp))

        invalida = self.sincronizar(str(uuid.uuid4()), "2026-03-10T09:10:00-03:00", bruto="50.00")
        self.assertEqual(invalida.status_code, 400)
        self.assertFalse(invalida.json()["ok"])

    def test_q3_rectifica_el_responsable_y_el_gerente_si_ya_fue_liquidado(self):
        comp = self.comprobante("REC-PO-Q3", date(2026, 2, 1), "100")
        url = reverse("acopio:recepcion_rectificar", args=[comp.id])
        datos = {"kilos_brutos": "190.00", "tara": "100.00", "porcentaje_humedad": "10.0",
                 "observaciones": "", "motivo_rectificacion": "Tara de cajones errónea"}

        self.assertEqual(self.cliente(self.acopiador).get(url).status_code, 403)
        self.assertEqual(self.cliente(self.compras).post(url, datos).status_code, 302)
        comp.refresh_from_db()
        self.assertTrue(comp.rectificado)
        evento = HistorialActividad.objects.get(accion="RECEPCION_RECTIFICAR")
        self.assertIn("Tara de cajones errónea", evento.descripcion)
        self.assertEqual(evento.usuario, self.compras)

        self.liquidar(comp)
        self.assertEqual(self.cliente(self.compras).get(url).status_code, 403)
        self.assertEqual(self.cliente(self.gerente).get(url).status_code, 200)

    def test_permisos_por_rol_para_fijar_precios(self):
        socio = User.objects.create_user(
            username="socio_po", email="socio_po@saborandino.com", password="SocioPassword2026!",
            is_active=True, estado="aprobado", rol="socio_gerente",
        )
        self.assertEqual(self.cliente(socio).get(reverse("acopio:precio_crear")).status_code, 200)
        self.assertEqual(self.cliente(self.compras).get(reverse("acopio:precio_crear")).status_code, 403)

    def test_historial_para_socio_gerente_y_administracion(self):
        socio = User.objects.create_user(
            username="socio_hist", email="socio_hist@saborandino.com", password="SocioPassword2026!",
            is_active=True, estado="aprobado", rol="socio_gerente",
        )
        administracion = User.objects.create_user(
            username="admin_hist", email="admin_hist@saborandino.com", password="AdminPassword2026!",
            is_active=True, estado="aprobado", rol="administracion",
        )
        url = reverse("acopio:historial")
        self.assertEqual(self.cliente(socio).get(url).status_code, 200)
        self.assertEqual(self.cliente(administracion).get(url).status_code, 200)
        self.assertEqual(self.cliente(self.compras).get(url).status_code, 403)
        self.assertEqual(self.cliente(self.acopiador).get(url).status_code, 403)


class CorreccionesDevolucionFinalTests(TestCase):
    """Pruebas de las correcciones de la devolución final (CRUDs, permisos, fechas y offline)."""

    def setUp(self):
        self.gerente = User.objects.create_superuser(
            username="gerente_corr", email="gerente_corr@saborandino.com", password="GerentePassword2026!"
        )
        self.compras = User.objects.create_user(
            username="compras_corr", email="compras_corr@saborandino.com", password="ComprasPassword2026!",
            is_active=True, estado="aprobado", rol="responsable_compras",
        )
        self.acopiador = User.objects.create_user(
            username="acop_corr", email="acop_corr@saborandino.com", password="AcopiadorPassword2026!",
            is_active=True, estado="aprobado", rol="acopiador",
        )
        self.admin_user = User.objects.create_user(
            username="admin_corr", email="admin_corr@saborandino.com", password="AdminPassword2026!",
            is_active=True, estado="aprobado", rol="administracion",
        )
        self.productor = Productor.objects.create(
            nombre_completo="Finca Activa", cuit="20-30111222-3", localidad="Cachi, Salta", activo=True
        )
        self.productor_baja = Productor.objects.create(
            nombre_completo="Productor Inactivo", cuit="20-30999888-7", localidad="Molinos, Salta", activo=False
        )
        self.campania = Campania.objects.create(
            nombre="Campaña Activa 2026", fecha_inicio=date(2026, 1, 1), fecha_fin=date(2026, 12, 31), activa=True
        )
        self.campania_inactiva = Campania.objects.create(
            nombre="Campaña Cerrada 2025", fecha_inicio=date(2025, 1, 1), fecha_fin=date(2025, 6, 30), activa=False
        )
        self.tipo = TipoMateriaPrima.objects.create(nombre="Pimiento Test")
        self.precio_enero = PrecioReferencia.objects.create(
            tipo_producto=self.tipo, campania=self.campania, precio_por_kg=Decimal("2000.00"),
            vigente_desde=_momento(2026, 1, 1, 8, 0), fijado_por=self.gerente,
        )
        self.precio_abril = PrecioReferencia.objects.create(
            tipo_producto=self.tipo, campania=self.campania, precio_por_kg=Decimal("3000.00"),
            vigente_desde=_momento(2026, 4, 1, 8, 0), fijado_por=self.gerente,
        )

    def cliente(self, usuario):
        client = Client(SERVER_NAME="localhost")
        client.force_login(usuario)
        return client

    def test_hu07_formulario_recepcion_muestra_fecha_del_dia(self):
        resp = self.cliente(self.acopiador).get(reverse("acopio:recepcion_crear"))
        self.assertEqual(resp.status_code, 200)
        hoy_iso = timezone.localdate().isoformat()
        self.assertContains(resp, f'value="{hoy_iso}"')

    def test_productor_baja_campania_inactiva_y_cuit_unico(self):
        # Productor inactivo y campaña inactiva no aparecen ni se aceptan en recepciones ni anticipos
        resp_rec = self.cliente(self.acopiador).get(reverse("acopio:recepcion_crear"))
        self.assertNotContains(resp_rec, "Productor Inactivo")
        self.assertNotContains(resp_rec, "Campaña Cerrada 2025")

        bad_rec = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor_baja.id,
                "tipo_producto": self.tipo.id,
                "campania": self.campania.id,
                "fecha": "2026-03-10",
                "procedencia": "Cachi",
                "kilos_brutos": "1200.00",
                "tara": "200.00",
                "porcentaje_humedad": "10.0",
            },
        )
        self.assertEqual(bad_rec.status_code, 200)
        self.assertEqual(ComprobanteAcopio.objects.count(), 0)

        bad_camp = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id,
                "tipo_producto": self.tipo.id,
                "campania": self.campania_inactiva.id,
                "fecha": "2026-03-10",
                "procedencia": "Cachi",
                "kilos_brutos": "1200.00",
                "tara": "200.00",
                "porcentaje_humedad": "10.0",
            },
        )
        self.assertEqual(bad_camp.status_code, 200)
        self.assertEqual(ComprobanteAcopio.objects.count(), 0)

        resp_ant = self.cliente(self.compras).get(reverse("acopio:anticipo_crear"))
        self.assertNotContains(resp_ant, "Productor Inactivo")

        # CUIT duplicado rechazado
        dup = self.cliente(self.compras).post(
            reverse("acopio:productor_crear"),
            {"nombre_completo": "Otro Productor", "cuit": "20-30111222-3", "localidad": "Cachi", "activo": True},
        )
        self.assertEqual(dup.status_code, 200)
        self.assertIn("cuit", dup.context["form"].errors)
        self.assertFalse(Productor.objects.filter(nombre_completo="Otro Productor").exists())

    def test_fechas_futuras_rechazadas_y_precio_de_fecha_en_recepcion_anterior(self):
        maniana = (timezone.localdate() + timedelta(days=1)).isoformat()

        # Fecha futura en recepción online -> rechazada
        resp_fut_rec = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
                "fecha": maniana, "procedencia": "Cachi", "kilos_brutos": "1100.00", "tara": "100.00",
                "porcentaje_humedad": "10.0",
            },
        )
        self.assertEqual(resp_fut_rec.status_code, 200)
        self.assertIn("fecha", resp_fut_rec.context["form"].errors)

        # Fecha futura en anticipo -> rechazada
        resp_fut_ant = self.cliente(self.compras).post(
            reverse("acopio:anticipo_crear"),
            {"productor": self.productor.id, "fecha": maniana, "importe": "50000.00", "autorizado_por": "Roberto Zerpa"},
        )
        self.assertEqual(resp_fut_ant.status_code, 200)
        self.assertIn("fecha", resp_fut_ant.context["form"].errors)

        # Recepción online de un día anterior toma el precio vigente en esa fecha (2000, no 3000 de hoy)
        resp_pasado = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
                "fecha": "2026-03-15", "procedencia": "Cachi", "kilos_brutos": "1100.00", "tara": "100.00",
                "porcentaje_humedad": "10.0",
            },
        )
        self.assertEqual(resp_pasado.status_code, 302)
        comp = ComprobanteAcopio.objects.get(fecha=date(2026, 3, 15))
        self.assertEqual(comp.precio_referencia, Decimal("2000.00"))

    def test_permisos_hu08_anticipos_y_liquidaciones_por_perfil(self):
        comp = ComprobanteAcopio.objects.create(
            numero="REC-PERM-1", productor=self.productor, tipo_producto=self.tipo, campania=self.campania,
            fecha=date(2026, 3, 10), kilos_brutos=Decimal("1100.00"), tara=Decimal("100.00"),
            precio_referencia=Decimal("2000.00"), usuario_responsable=self.acopiador,
        )
        datos_ant = {
            "productor": self.productor.id, "fecha": "2026-03-01", "importe": "10000.00",
            "autorizado_por": "Roberto Zerpa (Socio Gerente)",
        }

        # Anticipos: solo Compras y Socio Gerente; Acopiador y Administración -> 403
        self.assertEqual(self.cliente(self.acopiador).get(reverse("acopio:anticipo_crear")).status_code, 403)
        self.assertEqual(self.cliente(self.acopiador).post(reverse("acopio:anticipo_crear"), datos_ant).status_code, 403)
        self.assertEqual(self.cliente(self.admin_user).get(reverse("acopio:anticipo_crear")).status_code, 403)
        self.assertEqual(self.cliente(self.compras).post(reverse("acopio:anticipo_crear"), datos_ant).status_code, 302)
        self.assertEqual(self.cliente(self.gerente).post(reverse("acopio:anticipo_crear"), datos_ant).status_code, 302)

        ant = Anticipo.objects.first()
        self.assertEqual(self.cliente(self.acopiador).get(reverse("acopio:anticipo_editar", args=[ant.id])).status_code, 403)
        self.assertEqual(self.cliente(self.admin_user).get(reverse("acopio:anticipo_anular", args=[ant.id])).status_code, 403)

        # Liquidaciones: solo Administración y Socio Gerente; Acopiador y Compras -> 403
        liq_url = reverse("acopio:liquidacion_generar", args=[comp.id])
        self.assertEqual(self.cliente(self.acopiador).get(liq_url).status_code, 403)
        self.assertEqual(self.cliente(self.compras).get(liq_url).status_code, 403)
        self.assertEqual(self.cliente(self.admin_user).get(liq_url).status_code, 302)
        self.assertTrue(Liquidacion.objects.filter(comprobante=comp).exists())

    def test_crud_anticipos_editar_anular_y_bloqueo_si_descontado(self):
        cli_compras = self.cliente(self.compras)
        cli_compras.post(
            reverse("acopio:anticipo_crear"),
            {"productor": self.productor.id, "fecha": "2026-03-01", "importe": "50000.00",
             "autorizado_por": "Responsable de Compras y Acopio"},
        )
        ant = Anticipo.objects.first()

        # Editar anticipo no descontado
        resp_edit = cli_compras.post(
            reverse("acopio:anticipo_editar", args=[ant.id]),
            {"productor": self.productor.id, "fecha": "2026-03-02", "importe": "75000.00",
             "autorizado_por": "Roberto Zerpa (Socio Gerente)", "observaciones": "Corregido"},
        )
        self.assertEqual(resp_edit.status_code, 302)
        ant.refresh_from_db()
        self.assertEqual(ant.importe, Decimal("75000.00"))
        self.assertTrue(HistorialActividad.objects.filter(accion="ANTICIPO_EDITAR").exists())

        # Anular otro anticipo no descontado y verificar exclusión de totales y FIFO
        cli_compras.post(
            reverse("acopio:anticipo_crear"),
            {"productor": self.productor.id, "fecha": "2026-03-03", "importe": "99999.00",
             "autorizado_por": "Responsable de Compras y Acopio"},
        )
        ant_anular = Anticipo.objects.order_by("-id").first()
        cli_compras.post(
            reverse("acopio:anticipo_anular", args=[ant_anular.id]),
            {"motivo_anulacion": "Duplicado por error"},
        )
        ant_anular.refresh_from_db()
        self.assertTrue(ant_anular.anulado)
        self.assertEqual(ant_anular.saldo_pendiente, Decimal("0.00"))
        self.assertTrue(HistorialActividad.objects.filter(accion="ANTICIPO_ANULAR").exists())

        resp_lista = cli_compras.get(reverse("acopio:anticipos_lista"))
        self.assertEqual(resp_lista.context["total_anticipos"], Decimal("75000.00"))

        # Liquidar comprobante: solo descuenta los 75.000 (no el anulado) y luego bloquea edición/anulación
        comp = ComprobanteAcopio.objects.create(
            numero="REC-ANT-BLK", productor=self.productor, tipo_producto=self.tipo, campania=self.campania,
            fecha=date(2026, 3, 10), kilos_brutos=Decimal("1100.00"), tara=Decimal("100.00"),
            precio_referencia=Decimal("2000.00"), usuario_responsable=self.acopiador,
        )
        self.cliente(self.admin_user).get(reverse("acopio:liquidacion_generar", args=[comp.id]))
        liq = Liquidacion.objects.get(comprobante=comp)
        self.assertEqual(liq.total_anticipos, Decimal("75000.00"))

        ant.refresh_from_db()
        self.assertFalse(ant.puede_editar_o_anular)
        cli_compras.post(
            reverse("acopio:anticipo_editar", args=[ant.id]),
            {"productor": self.productor.id, "fecha": "2026-03-02", "importe": "100.00",
             "autorizado_por": "Roberto Zerpa (Socio Gerente)"},
        )
        cli_compras.post(
            reverse("acopio:anticipo_anular", args=[ant.id]),
            {"motivo_anulacion": "Intento inválido"},
        )
        ant.refresh_from_db()
        self.assertEqual(ant.importe, Decimal("75000.00"))
        self.assertFalse(ant.anulado)

    def test_anular_recepcion_repetida_actualiza_totales_y_desbloquea_valida(self):
        # Dos recepciones idénticas (una offline) quedan marcadas para revisión
        self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
                "fecha": "2026-03-10", "procedencia": "Cachi", "kilos_brutos": "1100.00", "tara": "100.00",
                "porcentaje_humedad": "10.0", "uuid_local": str(uuid.uuid4()),
                "fecha_hora_pesaje": "2026-03-10T10:00:00-03:00",
            },
            HTTP_X_SINCRONIZACION="1",
        )
        self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_crear"),
            {
                "productor": self.productor.id, "tipo_producto": self.tipo.id, "campania": self.campania.id,
                "fecha": "2026-03-10", "procedencia": "Cachi", "kilos_brutos": "1100.00", "tara": "100.00",
                "porcentaje_humedad": "10.0",
            },
        )
        valida, repetida = list(ComprobanteAcopio.objects.order_by("id"))
        self.assertTrue(valida.pendiente_revision)
        self.assertTrue(repetida.pendiente_revision)

        # Administración no puede anular recepciones
        self.assertEqual(
            self.cliente(self.admin_user).get(reverse("acopio:recepcion_anular", args=[repetida.id])).status_code,
            403,
        )

        # El acopiador anula la repetida
        resp = self.cliente(self.acopiador).post(
            reverse("acopio:recepcion_anular", args=[repetida.id]),
            {"motivo_anulacion": "Carga repetida del mismo camión"},
        )
        self.assertEqual(resp.status_code, 302)
        repetida.refresh_from_db()
        valida.refresh_from_db()
        self.assertTrue(repetida.anulado)
        self.assertFalse(repetida.pendiente_revision)
        self.assertFalse(valida.pendiente_revision)

        # Totales de recepciones, home y reportes solo suman la válida (1000 kg)
        resp_lista = self.cliente(self.acopiador).get(reverse("acopio:recepciones_lista"))
        self.assertEqual(resp_lista.context["total_kilos"], Decimal("1000.00"))
        self.assertEqual(resp_lista.context["total_activos"], 1)

        resp_home = self.cliente(self.acopiador).get(reverse("inicio:home"))
        self.assertEqual(resp_home.context["kilos_acopiados"], Decimal("1000.00"))

        resp_rep = self.cliente(self.admin_user).get(reverse("acopio:reportes"))
        self.assertEqual(resp_rep.context["total_kilos"], Decimal("1000.00"))

        # La anulada no se puede liquidar y la válida sí
        self.cliente(self.admin_user).get(reverse("acopio:liquidacion_generar", args=[repetida.id]))
        self.assertFalse(Liquidacion.objects.filter(comprobante=repetida).exists())
        self.cliente(self.admin_user).get(reverse("acopio:liquidacion_generar", args=[valida.id]))
        self.assertTrue(Liquidacion.objects.filter(comprobante=valida).exists())

    def test_crud_campanias_y_materias_primas(self):
        # Acopiador y Administración no pueden crear/editar campañas o materias primas
        self.assertEqual(self.cliente(self.acopiador).get(reverse("acopio:campania_crear")).status_code, 403)
        self.assertEqual(self.cliente(self.admin_user).get(reverse("acopio:materia_crear")).status_code, 403)

        cli = self.cliente(self.compras)
        resp_c = cli.post(
            reverse("acopio:campania_crear"),
            {"nombre": "Campaña 2027", "fecha_inicio": "2027-01-10", "fecha_fin": "2027-06-30", "activa": True},
        )
        self.assertEqual(resp_c.status_code, 302)
        camp = Campania.objects.get(nombre="Campaña 2027")

        cli.post(
            reverse("acopio:campania_editar", args=[camp.id]),
            {"nombre": "Campaña 2027 Editada", "fecha_inicio": "2027-01-15", "fecha_fin": "2027-07-15", "activa": False},
        )
        camp.refresh_from_db()
        self.assertEqual(camp.nombre, "Campaña 2027 Editada")
        self.assertFalse(camp.activa)

        resp_m = cli.post(reverse("acopio:materia_crear"), {"nombre": "Azafrán Andino"})
        self.assertEqual(resp_m.status_code, 302)
        mat = TipoMateriaPrima.objects.get(nombre="Azafrán Andino")

        cli.post(reverse("acopio:materia_editar", args=[mat.id]), {"nombre": "Azafrán Calchaquí"})
        mat.refresh_from_db()
        self.assertEqual(mat.nombre, "Azafrán Calchaquí")
