from django.contrib.admin.models import LogEntry
from django.contrib.auth.tokens import default_token_generator
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from .models import Usuario


@override_settings(
    SECURE_SSL_REDIRECT=False,
    STORAGES={
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        }
    },
)
class CuentasTests(TestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_superuser(
            "admin", "admin@example.test", "Temporal-segura-298!"
        )
        self.usuario = Usuario.objects.create_user(
            "alumna", "alumna@example.test", "Temporal-segura-298!"
        )

    def test_registro_ignora_privilegios_y_espera_aprobacion(self):
        data = {
            "username": "nuevo",
            "email": "nuevo@example.test",
            "password1": "Otra-segura-782!",
            "password2": "Otra-segura-782!",
            "is_superuser": "true",
            "is_active": "true",
            "estado": "aprobado",
        }
        response = self.client.post(reverse("cuentas:registro"), data)
        self.assertRedirects(response, reverse("cuentas:pendiente"))
        nuevo = Usuario.objects.get(username="nuevo")
        self.assertFalse(nuevo.is_active)
        self.assertFalse(nuevo.is_staff)
        self.assertFalse(nuevo.is_superuser)
        self.assertEqual(nuevo.estado, "pendiente")
        self.assertNotEqual(nuevo.password, data["password1"])
        self.assertTrue(nuevo.check_password(data["password1"]))

    def test_pendiente_no_ingresa(self):
        response = self.client.post(
            reverse("cuentas:login"),
            {"username": "alumna", "password": "Temporal-segura-298!"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_aprueba_y_queda_evidencia(self):
        self.client.force_login(self.admin)
        self.client.post(
            reverse("cuentas:resolver", args=[self.usuario.pk]), {"accion": "aprobar"}
        )
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.is_active)
        self.assertEqual(self.usuario.estado, "aprobado")
        self.assertEqual(LogEntry.objects.filter(user=self.admin).count(), 1)
        self.client.logout()
        response = self.client.post(
            reverse("cuentas:login"),
            {"username": "ALUMNA", "password": "Temporal-segura-298!"},
        )
        self.assertRedirects(response, reverse("inicio:home"))

    def test_rechazo_e_idempotencia(self):
        self.client.force_login(self.admin)
        url = reverse("cuentas:resolver", args=[self.usuario.pk])
        self.client.post(url, {"accion": "rechazar"})
        self.client.post(url, {"accion": "aprobar"})
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.estado, "rechazado")
        self.assertFalse(self.usuario.is_active)
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_responsable_de_compras_da_de_alta_acopiadores(self):
        """Q5: el Responsable de Compras y Acopio da de alta las cuentas de acopiador."""
        compras = Usuario.objects.create_user(
            "compras", "compras@example.test", "Temporal-segura-298!",
            is_active=True, estado="aprobado", rol="responsable_compras",
        )
        self.client.force_login(compras)
        self.assertEqual(self.client.get(reverse("cuentas:solicitudes")).status_code, 200)
        self.client.post(reverse("cuentas:resolver", args=[self.usuario.pk]), {"accion": "aprobar"})
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.is_active)
        self.assertEqual(self.usuario.rol, "acopiador")

    def test_operador_no_puede_aprobar_ni_ver_solicitudes(self):
        self.usuario.estado = "aprobado"
        self.usuario.is_active = True
        self.usuario.save()
        self.client.force_login(self.usuario)
        self.assertEqual(
            self.client.get(reverse("cuentas:solicitudes")).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                reverse("cuentas:resolver", args=[self.admin.pk]),
                {"accion": "rechazar"},
            ).status_code,
            403,
        )

    def test_resolver_y_logout_requieren_post(self):
        self.client.force_login(self.admin)
        self.assertEqual(
            self.client.get(
                reverse("cuentas:resolver", args=[self.usuario.pk])
            ).status_code,
            405,
        )
        self.assertEqual(self.client.get(reverse("cuentas:logout")).status_code, 405)

    def test_accion_desconocida_no_modifica_cuenta(self):
        self.client.force_login(self.admin)
        self.assertEqual(
            self.client.post(
                reverse("cuentas:resolver", args=[self.usuario.pk]),
                {"accion": "inventada"},
            ).status_code,
            403,
        )
        self.usuario.refresh_from_db()
        self.assertFalse(self.usuario.is_active)

    def test_csrf_en_aprobacion(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(
            client.post(
                reverse("cuentas:resolver", args=[self.usuario.pk]),
                {"accion": "aprobar"},
            ).status_code,
            403,
        )

    def test_email_duplicado_sin_distinguir_mayusculas(self):
        data = {
            "username": "otra",
            "email": "ALUMNA@example.test",
            "password1": "Otra-segura-782!",
            "password2": "Otra-segura-782!",
        }
        self.assertContains(
            self.client.post(reverse("cuentas:registro"), data),
            "Ese correo ya está registrado",
        )
        self.assertFalse(Usuario.objects.filter(username="otra").exists())

    def test_base_impide_activar_sin_aprobar(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Usuario.objects.filter(pk=self.usuario.pk).update(is_active=True)

    def test_deshabilitar_invalida_acceso_de_sesion(self):
        self.client.force_login(self.admin)
        Usuario.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("inicio:home")).status_code, 302)

    @override_settings(DEBUG=False)
    def test_recuperacion_no_muestra_el_enlace_fuera_de_desarrollo(self):
        response = self.client.post(
            reverse("cuentas:reestablecer"), {"email": "admin"}, follow=True
        )
        self.assertContains(response, "Revisá tu correo")
        self.assertNotContains(response, "/cuentas/reestablecer/confirmar/")
        self.assertNotIn("demo_reset_link", self.client.session)

    @override_settings(DEBUG=True)
    def test_recuperacion_en_desarrollo_solo_para_cuentas_activas(self):
        self.client.post(reverse("cuentas:reestablecer"), {"email": "alumna"})
        self.assertNotIn("demo_reset_link", self.client.session)
        self.client.post(reverse("cuentas:reestablecer"), {"email": "admin"})
        self.assertIn("demo_reset_link", self.client.session)

    def test_recuperacion_no_reactiva_cuentas_rechazadas(self):
        Usuario.objects.filter(pk=self.usuario.pk).update(estado="rechazado")
        self.usuario.refresh_from_db()
        url = reverse(
            "cuentas:reestablecer_confirmar",
            args=[
                urlsafe_base64_encode(force_bytes(self.usuario.pk)),
                default_token_generator.make_token(self.usuario),
            ],
        )
        self.client.post(
            url, {"password1": "Otra-segura-782!", "password2": "Otra-segura-782!"}
        )
        self.usuario.refresh_from_db()
        self.assertFalse(self.usuario.is_active)
        self.assertEqual(self.usuario.estado, "rechazado")
        self.assertFalse(self.usuario.check_password("Otra-segura-782!"))

    def test_no_redireccion_abierta(self):
        response = self.client.post(
            reverse("cuentas:login"),
            {
                "username": "admin",
                "password": "Temporal-segura-298!",
                "next": "https://otro.example/",
            },
        )
        self.assertRedirects(response, reverse("inicio:home"))

    def test_bloqueo_tras_cinco_intentos(self):
        for intento in range(5):
            response = self.client.post(
                reverse("cuentas:login"),
                {"username": "admin", "password": "incorrecta"},
                HTTP_USER_AGENT=f"navegador-{intento}",
                REMOTE_ADDR=f"192.0.2.{intento+1}",
            )
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Demasiados intentos", status_code=429)
        response = self.client.post(
            reverse("cuentas:login"),
            {"username": "admin", "password": "Temporal-segura-298!"},
        )
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_superusuario_creado_normaliza_identidad(self):
        user = Usuario.objects.create_superuser(
            "ADMIN2", "ADMIN2@example.test", "Temporal-segura-298!"
        )
        self.assertTrue(user.is_active)
        self.assertEqual(user.username, "admin2")

    @override_settings(SITE_NAME="Organización de ejemplo")
    def test_nombre_organizacion_en_login(self):
        self.assertContains(
            self.client.get(reverse("cuentas:login")), "Organización de ejemplo"
        )

    def test_admin_incluye_campo_rol_y_gerente_asigna_perfil_en_solicitudes(self):
        from django.contrib import admin as django_admin
        from .admin import UsuarioAdmin

        self.assertIn("rol", UsuarioAdmin.list_display)
        self.assertIn("rol", UsuarioAdmin.list_filter)
        self.assertTrue(any("rol" in opts["fields"] for _, opts in UsuarioAdmin.fieldsets))
        self.assertIn(Usuario, django_admin.site._registry)

        self.client.force_login(self.admin)
        self.client.post(
            reverse("cuentas:resolver", args=[self.usuario.pk]),
            {"accion": "aprobar", "rol": "administracion"},
        )
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.is_active)
        self.assertEqual(self.usuario.rol, "administracion")
