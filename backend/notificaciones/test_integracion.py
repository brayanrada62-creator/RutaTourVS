"""Regresiones de dispositivos compartidos, migración y transporte WebSocket."""
import importlib
import importlib.util
import unittest
from datetime import timedelta
from unittest import mock

from django.db import connection, models
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from usuarios.models import Dispositivo
from usuarios.pruebas import Escenario
from notificaciones.models import Tipo
from notificaciones.servicio import notificar


class DispositivosCompartidosTest(TestCase):
    def setUp(self):
        self.e = Escenario()
        self.cliente = Escenario.cliente_http(self.e.cliente)

    def test_registro_antiguo_alimenta_chat_y_avisos_y_alias_borra_ambos(self):
        from usuarios.notificaciones import enviar_push
        for ruta in ('/api/dispositivo/', '/api/dispositivos/fcm/'):
            with self.subTest(ruta=ruta):
                self.assertEqual(self.cliente.post(ruta, {'token': 'telefono'}, format='json').status_code, 200)
                with mock.patch('notificaciones.fcm.enviar_push', return_value=[]) as envio:
                    notificar(self.e.cliente, Tipo.PAGO_APROBADO, 'Pago', 'Aprobado')
                    self.assertEqual(envio.call_args.args[0], ['telefono'])
                respuesta = mock.Mock(responses=[mock.Mock(success=True)])
                with mock.patch('usuarios.notificaciones._firebase', return_value=object()), \
                     mock.patch('firebase_admin.messaging.send_each_for_multicast', return_value=respuesta) as chat:
                    self.assertEqual(enviar_push([self.e.cliente.id], 'Chat', 'Hola'), 1)
                    self.assertEqual(chat.call_args.args[0].tokens, ['telefono'])
                self.cliente.delete('/api/dispositivos/fcm/', {'token': 'telefono'}, format='json')
                self.assertFalse(Dispositivo.objects.filter(token='telefono').exists())

    def test_las_dos_rutas_resuelven_la_misma_vista(self):
        from django.urls import resolve
        self.assertIs(resolve('/api/dispositivo/').func.view_class,
                      resolve('/api/dispositivos/fcm/').func.view_class)

    @override_settings(FIREBASE_CREDENTIALS_FILE='/credencial.json', FIREBASE_CREDENTIALS='')
    def test_chat_y_avisos_comparten_la_instancia_configurada_por_archivo(self):
        from notificaciones import fcm
        from usuarios.notificaciones import _firebase
        with mock.patch.object(fcm, '_app', None), \
             mock.patch('firebase_admin.credentials.Certificate') as certificado, \
             mock.patch('firebase_admin.initialize_app', return_value=object()) as iniciar:
            app = fcm._iniciar()
            self.assertIs(_firebase(), app)
            certificado.assert_called_once_with('/credencial.json')
            iniciar.assert_called_once()

    @override_settings(FIREBASE_CREDENTIALS_FILE='', FIREBASE_CREDENTIALS='{"project_id":"prueba"}')
    def test_avisos_aceptan_la_variable_json_que_ya_usaba_chat(self):
        from notificaciones import fcm
        with mock.patch.object(fcm, '_app', None), \
             mock.patch('firebase_admin.credentials.Certificate') as certificado, \
             mock.patch('firebase_admin.initialize_app', return_value=object()):
            self.assertIsNotNone(fcm._iniciar())
            certificado.assert_called_once_with({'project_id': 'prueba'})


class MigracionDispositivosTest(TransactionTestCase):
    """Ejecuta la copia real sobre tablas SQLite, sin migrar la base remota."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from django.test.utils import isolate_apps
        cls.aislamiento = isolate_apps()
        cls.aislamiento.enable()

        class DispositivoAnterior(models.Model):
            usuario_id = models.BigIntegerField()
            token = models.CharField(max_length=255, unique=True)
            plataforma = models.CharField(max_length=20)
            fecha_actualizacion = models.DateTimeField(auto_now=True)

            class Meta:
                app_label = 'notificaciones'
                db_table = 'prueba_dispositivos_anteriores'

        cls.anterior = DispositivoAnterior
        with connection.schema_editor() as editor:
            editor.create_model(cls.anterior)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            editor.delete_model(cls.anterior)
        cls.aislamiento.disable()
        super().tearDownClass()

    def test_copia_faltantes_conserva_dueno_mas_reciente_y_permite_reversa(self):
        e = Escenario()
        ahora = timezone.now()
        antes = ahora - timedelta(days=1)
        for token in ('reciente_comun', 'reciente_anterior'):
            Dispositivo.objects.create(usuario=e.cliente, token=token)
        Dispositivo.objects.filter(token='reciente_comun').update(actualizado=ahora)
        Dispositivo.objects.filter(token='reciente_anterior').update(actualizado=antes)
        self.anterior.objects.create(usuario_id=e.otro_cliente.id, token='reciente_comun',
                                     plataforma='android', fecha_actualizacion=antes)
        self.anterior.objects.create(usuario_id=e.otro_cliente.id, token='reciente_anterior',
                                     plataforma='android', fecha_actualizacion=ahora)
        self.anterior.objects.create(usuario_id=e.cliente.id, token='faltante',
                                     plataforma='android', fecha_actualizacion=antes)
        self.anterior.objects.filter(token__in=('reciente_comun', 'faltante')).update(fecha_actualizacion=antes)
        self.anterior.objects.filter(token='reciente_anterior').update(fecha_actualizacion=ahora)
        apps = mock.Mock()
        apps.get_model.side_effect = lambda app, name: Dispositivo if app == 'usuarios' else self.anterior
        migracion = importlib.import_module('notificaciones.migrations.0004_unificar_dispositivos')
        editor = mock.Mock(connection=connection)
        migracion.unificar(apps, editor)
        migracion.unificar(apps, editor)  # Repetir no cambia propietarios ni crea duplicados.
        self.assertEqual(Dispositivo.objects.count(), 3)
        self.assertEqual(Dispositivo.objects.get(token='reciente_comun').usuario_id, e.cliente.id)
        self.assertEqual(Dispositivo.objects.get(token='reciente_anterior').usuario_id, e.otro_cliente.id)
        self.assertEqual(Dispositivo.objects.get(token='faltante').actualizado, antes)
        self.anterior.objects.all().delete()
        migracion.restaurar(apps, editor)
        self.assertEqual(self.anterior.objects.count(), 3)
        self.assertEqual(self.anterior.objects.get(token='reciente_comun').usuario_id, e.cliente.id)


@unittest.skipUnless(importlib.util.find_spec('daphne'), 'Instalar requirements-dev.txt para las pruebas ASGI')
class TransporteAsgiTest(SimpleTestCase):
    def test_origen_permitido_recibe_y_origen_ajeno_no_se_conecta(self):
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from channels.testing import WebsocketCommunicator
        from config.asgi import application
        from notificaciones.ws import grupo_de

        async def escenario():
            headers = [(b'origin', b'http://localhost:4200')]
            canal = WebsocketCommunicator(application, '/ws/alertas/?token=prueba', headers=headers)
            ajeno = WebsocketCommunicator(application, '/ws/alertas/?token=prueba',
                                          headers=[(b'origin', b'https://otro-sitio.invalid')])
            self.assertFalse((await ajeno.connect())[0])
            self.assertTrue((await canal.connect())[0])
            await get_channel_layer().group_send(grupo_de(7), {'type': 'alerta', 'carga': {'id': 9}})
            self.assertEqual(await canal.receive_json_from(), {'id': 9})
            await canal.disconnect()
            await ajeno.disconnect()

        with mock.patch('notificaciones.consumers.admin_del_token', return_value=mock.Mock(id=7)):
            async_to_sync(escenario)()

    @override_settings(CHANNEL_LAYERS={})
    def test_sin_capa_de_canales_rechaza_socket_para_usar_sondeo(self):
        from asgiref.sync import async_to_sync
        from channels.routing import URLRouter
        from channels.testing import WebsocketCommunicator
        from notificaciones.routing import websocket_urlpatterns

        async def escenario():
            canal = WebsocketCommunicator(URLRouter(websocket_urlpatterns), '/ws/alertas/?token=prueba')
            conectado, codigo = await canal.connect()
            self.assertFalse(conectado)
            self.assertEqual(codigo, 1013)
            await canal.disconnect()

        with mock.patch('notificaciones.consumers.admin_del_token', return_value=mock.Mock(id=7)):
            async_to_sync(escenario)()


class PermisosSocketTest(TestCase):
    def test_socket_reconoce_admin_y_super_y_rechaza_cliente(self):
        from notificaciones.consumers import admin_del_token
        escenario = Escenario()
        for usuario in (escenario.admin_a, escenario.super, escenario.cliente):
            api = Escenario.cliente_http(usuario)
            token = api._credentials['HTTP_AUTHORIZATION'].removeprefix('Bearer ')
            resultado = admin_del_token(token)
            if usuario.rol_id in (1, 2):
                self.assertEqual(resultado.id, usuario.id)
            else:
                self.assertIsNone(resultado)
