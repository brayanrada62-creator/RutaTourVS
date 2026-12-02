from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .legal import documento_actual
from .models import AceptacionLegal, Rol, Usuario


@override_settings(LEGAL_PUBLICADO=True, VERIFICAR_CORREO=False)
class ExposicionLegalTest(TestCase):
    def setUp(self):
        Rol.objects.create(id=4, rol='cliente')
        self.api = APIClient()

    def documentos(self):
        respuesta = self.api.get('/api/legal/documentos/')
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.data['publicado'])
        self.assertTrue(respuesta.data['demostracion'])
        self.assertTrue(respuesta.data['version'].startswith('exposicion-'))
        return respuesta.data

    def consentimiento(self, doc):
        return {'version': doc['version'], 'huella': doc['huella'], 'acepta_terminos': True, 'autoriza_datos': True}

    def test_documento_exposicion_completo_y_sin_pendientes(self):
        doc = self.documentos()
        self.assertTrue(all(doc['responsable'].values()))
        for tipo in ('terminos', 'privacidad'):
            self.assertTrue(doc[tipo])
            for seccion in doc[tipo]:
                self.assertNotIn('PENDIENTE', seccion['contenido'])
                self.assertNotIn('BORRADOR', seccion['contenido'])

    def test_registro_y_nuevo_inicio_de_sesion_conservan_la_aceptacion(self):
        doc = self.documentos()
        datos = {'nombre_completo': 'Visitante Exposicion', 'numero_documento': '123456789',
                 'correo': 'exposicion@example.com', 'telefono': '3001234567', 'contrasena': 'ClaveExpo123',
                 'aceptacion_legal': self.consentimiento(doc)}
        respuesta = self.api.post('/api/usuario/', datos, format='json')
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        nueva = APIClient()
        sesion = nueva.post('/api/login/', {'correo': datos['correo'], 'contrasena': datos['contrasena']}, format='json')
        self.assertEqual(sesion.status_code, 200, sesion.data)
        nueva.credentials(HTTP_AUTHORIZATION='Bearer ' + sesion.data['access'])
        estado = nueva.get('/api/legal/aceptacion/')
        self.assertEqual(estado.status_code, 200)
        self.assertTrue(estado.data['aceptado'])
        self.assertEqual(estado.data['huella'], doc['huella'])
        self.assertTrue(AceptacionLegal.objects.get().documento['demostracion'])

    def test_cuenta_existente_acepta_y_otra_sesion_lo_reconoce(self):
        doc = self.documentos()
        correo, clave = 'existente@example.com', 'ClaveExpo123'
        Usuario.objects.create(nombre_completo='Usuario anterior', rol_id=4, tipo_documento='CC',
            numero_documento='123456789', correo=correo, telefono='3001234567', contrasena=make_password(clave))
        User.objects.create_user(username=correo, email=correo, password=clave)
        for intento in range(2):
            sesion = self.api.post('/api/login/', {'correo': correo, 'contrasena': clave}, format='json')
            self.assertEqual(sesion.status_code, 200)
            self.api.credentials(HTTP_AUTHORIZATION='Bearer ' + sesion.data['access'])
            estado = self.api.get('/api/legal/aceptacion/')
            self.assertEqual(estado.data['aceptado'], intento > 0)
            respuesta = self.api.post('/api/legal/aceptacion/', self.consentimiento(doc), format='json')
            self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(AceptacionLegal.objects.count(), 1)
