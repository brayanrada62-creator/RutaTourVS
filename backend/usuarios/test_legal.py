import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .legal import documento_actual
from .models import AceptacionLegal, Rol, Usuario


class LegalTest(TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / "legal.json"
        self.doc = {"version": "prueba-1", "actualizado": "2026-12-02",
                    "responsable": {"nombre": "Entidad de prueba", "nit": "123", "direccion": "Calle prueba", "correo": "prueba@example.com"},
                    "terminos": [{"titulo": "Condiciones", "contenido": "Texto de prueba aprobado."}],
                    "privacidad": [{"titulo": "Privacidad", "contenido": "Finalidades de prueba aprobadas."}]}
        self.escribir()
        self.enterContext(override_settings(LEGAL_PUBLICADO=True, LEGAL_DOCUMENTO=self.ruta, VERIFICAR_CORREO=False))
        Rol.objects.create(id=4, rol="cliente")
        self.usuario = Usuario.objects.create(nombre_completo="Cliente Uno", rol_id=4, tipo_documento="CC",
            numero_documento="12345678", correo="uno@example.com", telefono="3001234567", contrasena="no-utilizada")
        self.auth = User.objects.create_user(username=self.usuario.correo, email=self.usuario.correo)
        self.api = APIClient()
        self.api.force_authenticate(self.auth)
        self.anonimo = APIClient()

    def escribir(self):
        self.ruta.write_text(json.dumps(self.doc), encoding="utf-8")

    def datos(self):
        doc = documento_actual()
        return {"version": doc["version"], "huella": doc["huella"], "acepta_terminos": True, "autoriza_datos": True}

    def test_documentos_publicos_no_requieren_token(self):
        self.anonimo.credentials(HTTP_AUTHORIZATION="Bearer no-valido")
        respuesta = self.anonimo.get("/api/legal/documentos/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.data["publicado"])
        self.assertEqual(len(respuesta.data["huella"]), 64)

    def test_aceptar_requiere_cuenta(self):
        self.assertEqual(self.anonimo.post("/api/legal/aceptacion/", self.datos(), format="json").status_code, 401)
        self.assertFalse(AceptacionLegal.objects.exists())

    def test_no_se_acepta_solo_por_leer_o_marcar_una_casilla(self):
        for datos in ({}, {**self.datos(), "autoriza_datos": False}, {**self.datos(), "acepta_terminos": "true"}):
            self.assertEqual(self.api.post("/api/legal/aceptacion/", datos, format="json").status_code, 400)
        self.assertFalse(AceptacionLegal.objects.exists())

    def test_version_o_huella_antigua_no_se_guardan(self):
        for cambios in ({"version": "otra"}, {"huella": "0" * 64}):
            r = self.api.post("/api/legal/aceptacion/", {**self.datos(), **cambios}, format="json")
            self.assertEqual(r.status_code, 409)
        self.assertFalse(AceptacionLegal.objects.exists())

    def test_aceptacion_idempotente_es_de_la_cuenta_autenticada(self):
        datos = {**self.datos(), "usuario_id": 98765, "aceptado_en": "2000-01-01"}
        primera = self.api.post("/api/legal/aceptacion/", datos, format="json")
        self.assertEqual(primera.status_code, 200)
        segunda = self.api.post("/api/legal/aceptacion/", datos, format="json")
        self.assertEqual(segunda.data["aceptado_en"], primera.data["aceptado_en"])
        self.assertEqual(AceptacionLegal.objects.count(), 1)
        registro = AceptacionLegal.objects.get()
        self.assertEqual(registro.usuario_id, self.usuario.id)
        self.assertEqual(registro.documento["terminos"], self.doc["terminos"])
        self.assertTrue(self.api.get("/api/legal/aceptacion/").data["aceptado"])
        otra_auth = User.objects.create_user(username="otra@example.com", email="otra@example.com")
        Usuario.objects.create(nombre_completo="Otra", rol_id=4, tipo_documento="CC", numero_documento="88888888",
                               correo="otra@example.com", telefono="3001234567", contrasena="no-utilizada")
        self.api.force_authenticate(otra_auth)
        self.assertFalse(self.api.get("/api/legal/aceptacion/").data["aceptado"])

    def test_version_nueva_pide_aceptacion_y_conserva_evidencia_anterior(self):
        self.api.post("/api/legal/aceptacion/", self.datos(), format="json")
        self.doc["version"] = "prueba-2"
        self.escribir()
        self.assertFalse(self.api.get("/api/legal/aceptacion/").data["aceptado"])
        self.assertEqual(self.api.post("/api/legal/aceptacion/", self.datos(), format="json").status_code, 200)
        self.assertEqual(AceptacionLegal.objects.count(), 2)

    def test_no_se_puede_modificar_el_texto_de_una_version_aceptada(self):
        self.api.post("/api/legal/aceptacion/", self.datos(), format="json")
        self.doc["terminos"][0]["contenido"] = "Otro texto"
        self.escribir()
        with self.assertRaises(ImproperlyConfigured):
            documento_actual()

    @override_settings(LEGAL_PUBLICADO=False)
    def test_borrador_consultable_pero_no_aceptable(self):
        self.assertFalse(self.anonimo.get("/api/legal/documentos/").data["publicado"])
        self.assertEqual(self.api.post("/api/legal/aceptacion/", self.datos(), format="json").status_code, 400)
        self.assertFalse(AceptacionLegal.objects.exists())

    def test_no_se_publican_borradores_o_datos_incompletos(self):
        self.doc["responsable"]["correo"] = ""
        self.escribir()
        with self.assertRaises(ImproperlyConfigured):
            documento_actual()

    def registro(self, aceptacion=None):
        datos = {"nombre_completo": "Laura Martínez", "numero_documento": "77777777", "correo": "nueva@example.com",
                 "telefono": "3001234567", "contrasena": "Clave123456", "tipo_documento": "CC", "rol_id": 4}
        if aceptacion is not None:
            datos["aceptacion_legal"] = aceptacion
        return self.anonimo.post("/api/usuario/", datos, format="json")

    def test_registro_sin_aceptacion_no_crea_cuenta(self):
        self.assertEqual(self.registro().status_code, 400)
        self.assertFalse(Usuario.objects.filter(correo="nueva@example.com").exists())

    def test_registro_con_aceptacion_la_guarda_junto_con_la_cuenta(self):
        respuesta = self.registro(self.datos())
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        nueva = Usuario.objects.get(correo="nueva@example.com")
        self.assertTrue(AceptacionLegal.objects.filter(usuario=nueva).exists())

    def test_registro_con_version_vencida_no_crea_cuenta(self):
        self.assertEqual(self.registro({**self.datos(), "version": "vencida"}).status_code, 409)
        self.assertFalse(Usuario.objects.filter(correo="nueva@example.com").exists())
