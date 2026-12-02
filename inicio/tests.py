from datetime import date
from decimal import Decimal
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from acopio.models import Anticipo, Campania, ComprobanteAcopio, PrecioReferencia, Productor, TipoMateriaPrima


class DatosDemostracionTests(TestCase):
    def cantidades(self):
        return {
            modelo._meta.db_table: modelo.objects.count()
            for app in ("acopio", "cuentas", "catalogo")
            for modelo in apps.get_app_config(app).get_models()
        }

    def test_cada_tabla_tiene_al_menos_diez_registros_y_no_se_duplica(self):
        call_command("crear_datos_iniciales", stdout=StringIO())
        primera = self.cantidades()
        for tabla, cantidad in primera.items():
            self.assertGreaterEqual(cantidad, 10, tabla)

        call_command("crear_datos_iniciales", stdout=StringIO())
        self.assertEqual(self.cantidades(), primera)

    def test_el_anticipo_grande_se_reparte_por_fifo_entre_dos_comprobantes(self):
        call_command("crear_datos_iniciales", stdout=StringIO())
        anticipo = Anticipo.objects.get(importe=Decimal("6200000.00"))
        self.assertEqual(
            sorted(i.importe for i in anticipo.imputaciones.all()),
            [Decimal("443000.00"), Decimal("5757000.00")],
        )
        self.assertTrue(anticipo.imputado)

    def test_funciona_sobre_una_base_ya_usada(self):
        """Número ya tomado fuera de orden, precio cargado después del inicio de campaña y correo repetido."""
        usuario = get_user_model().objects.create_user(
            "otro.nombre", "rzerpa@saborandino.com", "Temporal-segura-298!", is_active=True, estado="aprobado"
        )
        campania = Campania.objects.create(
            nombre="Campaña Pimiento y Especias 2026", fecha_inicio=date(2026, 1, 15), fecha_fin=date(2026, 6, 30)
        )
        peperina = TipoMateriaPrima.objects.create(nombre="Peperina")
        PrecioReferencia.objects.create(
            tipo_producto=peperina, campania=campania, precio_por_kg=Decimal("4500.00"),
            vigente_desde=timezone.now(), fijado_por=usuario,
        )
        ComprobanteAcopio.objects.create(
            numero="REC-2026-002", productor=Productor.objects.create(nombre_completo="Productor manual"),
            tipo_producto=peperina, campania=campania, fecha=date(2026, 11, 20), kilos_brutos=Decimal("500"),
            tara=Decimal("100"), precio_referencia=Decimal("4500.00"), usuario_responsable=usuario,
        )

        call_command("crear_datos_iniciales", stdout=StringIO())

        for tabla, cantidad in self.cantidades().items():
            self.assertGreaterEqual(cantidad, 10, tabla)
        primero = PrecioReferencia.objects.filter(tipo_producto=peperina).order_by("vigente_desde").first()
        self.assertEqual(timezone.localtime(primero.vigente_desde).date(), date(2026, 1, 15))
