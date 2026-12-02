from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from usuarios.pruebas import Escenario

from usuarios.models import Agencia, Rol, Usuario, UsuarioAgencia
from paquetes.models import Itinerario
from buses.models import Asiento, Bus, Bus_Conductor, ParadaCumplida, TipoBus
from buses.views import hoy_colombia

# Fechas futuras relativas a hoy: la programación rechaza el pasado (HU-W-21).
DIA_1 = (hoy_colombia() + timedelta(days=30)).isoformat()
DIA_2 = (hoy_colombia() + timedelta(days=31)).isoformat()
DIA_3 = (hoy_colombia() + timedelta(days=33)).isoformat()


class BusConductorFase1Test(TestCase):
    def setUp(self):
        self.e = Escenario()
        self.c = Escenario.cliente_http(self.e.admin_a)

    def test_listar_ya_no_da_500(self):
        self.assertEqual(self.c.get("/api/bus-conductor/").status_code, 200)

    def test_asignar_y_consultar_por_conductor(self):
        r = self.c.post("/api/bus-conductor/", {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cond_a.id}, format="json")
        self.assertEqual(r.status_code, 201)
        lista = self.c.get(f"/api/bus-conductor/?conductor_id={self.e.cond_a.id}").json()
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["placa"], "AAA111")
        self.assertEqual(self.c.get(f"/api/bus-conductor/?conductor_id={self.e.cliente.id}").json(), [])

    def test_no_duplica(self):
        datos = {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cond_a.id}
        self.assertEqual(self.c.post("/api/bus-conductor/", datos, format="json").status_code, 201)
        self.assertEqual(self.c.post("/api/bus-conductor/", datos, format="json").status_code, 200)
        self.assertEqual(Bus_Conductor.objects.count(), 1)

    def test_valida_agencia_rol_y_existencia(self):
        s = Escenario.cliente_http(self.e.super)
        otra = s.post("/api/bus-conductor/", {"bus_id": self.e.bus_b.id, "conductor_id": self.e.cond_a.id}, format="json")
        self.assertEqual(otra.status_code, 400)
        no_conductor = s.post("/api/bus-conductor/", {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cliente.id}, format="json")
        self.assertEqual(no_conductor.status_code, 400)
        self.assertEqual(s.post("/api/bus-conductor/", {"bus_id": 999, "conductor_id": self.e.cond_a.id}, format="json").status_code, 404)
        self.assertEqual(s.get("/api/bus-conductor/?conductor_id=abc").status_code, 400)

    def test_detalle_404(self):
        self.assertEqual(self.c.get("/api/bus-conductor/999/").status_code, 404)
        self.assertEqual(self.c.delete("/api/bus-conductor/999/").status_code, 404)
        self.assertEqual(self.c.get("/api/bus/999/").status_code, 404)
        self.assertEqual(self.c.get("/api/reserva/999/").status_code, 404)

    def test_abordar_inexistente_404(self):
        from buses.models import Viaje
        viaje = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a, fecha=hoy_colombia(), hora="06:30")
        r = self.c.post(f"/api/paquete/{self.e.paq_a.id}/abordar/", {"reserva_id": 999999, "viaje_id": viaje.id},
                        format="json")
        self.assertEqual(r.status_code, 404)


class BusTipoBusCrudTest(TestCase):
    def setUp(self):
        self.e = Escenario()
        self.c = Escenario.cliente_http(self.e.admin_a)
        self.tipo_extra = TipoBus.objects.create(
            nombre="Microbus", agencia=self.e.ag_a, capacidad=12, descripcion=""
        )

    def test_bus_puede_tener_varios_tipos_y_crud_de_relacion(self):
        relacion = self.c.post(
            "/api/bus-tipo-bus/",
            {"bus_id": self.e.bus_a.id, "tipo_bus_id": self.tipo_extra.id},
            format="json",
        )
        self.assertEqual(relacion.status_code, 201)
        relacion_id = relacion.json()["id"]

        bus = self.c.get(f"/api/bus/{self.e.bus_a.id}/").json()
        self.assertEqual(set(bus["tipo_bus_ids"]), {self.e.tipo_a.id, self.tipo_extra.id})
        self.assertEqual(len(bus["tipos_bus"]), 2)

        self.assertEqual(self.c.get(f"/api/bus-tipo-bus/{relacion_id}/").status_code, 200)
        self.assertEqual(
            self.c.put(
                f"/api/bus-tipo-bus/{relacion_id}/",
                {"bus_id": self.e.bus_a2.id, "tipo_bus_id": self.tipo_extra.id},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(self.c.delete(f"/api/bus-tipo-bus/{relacion_id}/").status_code, 200)
        # Los buses del escenario ya traen su tipo: se comprueba que ESTA relación ya no existe.
        self.assertEqual(self.c.get(f"/api/bus-tipo-bus/{relacion_id}/").status_code, 404)

    def test_bus_acepta_el_campo_legacy_tipo_bus_id(self):
        respuesta = self.c.post(
            "/api/bus/",
            {
                "placa": "AAA333",
                "agencia_id": self.e.ag_a.id,
                "tipo_bus_id": self.tipo_extra.id,
                "marca": "m",
                "modelo": "m",
                "estado": "activo",
                "fecha_registro": "2026-11-02",
            },
            format="json",
        )
        self.assertEqual(respuesta.status_code, 200)
        bus = Bus.objects.get(placa="AAA333")
        self.assertEqual(list(bus.tipos_bus.values_list("id", flat=True)), [self.tipo_extra.id])


class MigracionDuplicadosTest(TransactionTestCase):
    """La migración 0004 borra filas repetidas antes de crear la restricción única."""
    def tearDown(self):
        # Deja la base con TODAS las migraciones: las pruebas que vienen después necesitan las tablas nuevas.
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())


    def test_migracion_quita_duplicados(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate([("buses", "0003_remove_bus_conductor_alter_asiento_id_alter_bus_id_and_more")])
        viejas = ejecutor.loader.project_state(
            [("buses", "0003_remove_bus_conductor_alter_asiento_id_alter_bus_id_and_more")]).apps
        BC = viejas.get_model("buses", "Bus_Conductor")
        # El esquema anterior exige tipo_bus: no se pueden usar los modelos actuales de Escenario.
        agencia = Agencia.objects.create(nombre="Migración", nit="M1", direccion="d", telefono="1", correo="m@rt.co")
        rol, _ = Rol.objects.get_or_create(id=3, defaults={"rol": "conductor"})
        u = Usuario.objects.create(nombre_completo="Conductor", rol=rol, tipo_documento="CC",
                                   numero_documento="900001", correo="migracion@rt.co", telefono="1", contrasena="prueba")
        tipo = viejas.get_model("buses", "TipoBus").objects.create(
            nombre="T", capacidad=10, descripcion="", agencia_id=agencia.id)
        bus = viejas.get_model("buses", "Bus").objects.create(
            placa="MIG001", marca="m", modelo="m", estado="activo", fecha_registro=timezone.now(),
            agencia_id=agencia.id, tipo_bus=tipo)
        for _ in range(3):
            BC.objects.create(bus_id=bus.id, conductor_id=u.id)
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        ejecutor.migrate([("buses", "0004_bus_conductor_unico")])
        nuevas = ejecutor.loader.project_state([("buses", "0004_bus_conductor_unico")]).apps
        self.assertEqual(nuevas.get_model("buses", "Bus_Conductor").objects.count(), 1)


from buses.models import Viaje


class ViajesPorBusTest(TestCase):
    """Fase 3: el conductor hereda los viajes del bus que tiene asignado."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def programar(self, bus, fecha=DIA_1, hora="06:30", paquete=None):
        r = self.admin.post("/api/viaje/", {"paquete_id": (paquete or self.e.paq_a).id, "bus_id": bus.id,
                                            "fecha": fecha, "hora": hora}, format="json")
        return r

    def test_sin_bus_no_ve_viajes(self):
        self.assertEqual(self.programar(self.e.bus_a).status_code, 201)
        c = Escenario.cliente_http(self.e.cond_a)
        self.assertEqual(c.get("/api/viaje/").json(), [])

    def test_solo_ve_los_de_su_bus(self):
        v1 = self.programar(self.e.bus_a).json()
        self.programar(self.e.bus_a2, hora="08:00")
        self.admin.post("/api/bus-conductor/", {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cond_a.id}, format="json")
        c = Escenario.cliente_http(self.e.cond_a)
        lista = c.get("/api/viaje/").json()
        self.assertEqual([v["id"] for v in lista], [v1["id"]])
        self.assertEqual(lista[0]["placa"], "AAA111")
        self.assertEqual(lista[0]["estado"], "PROGRAMADO")
        otro = Viaje.objects.exclude(id=v1["id"]).first()
        self.assertEqual(c.get(f"/api/viaje/{otro.id}/").status_code, 404)

    def test_cambiar_de_bus_reemplaza_sin_duplicar(self):
        self.programar(self.e.bus_a)
        v2 = self.programar(self.e.bus_a2, hora="08:00").json()
        for bus in (self.e.bus_a, self.e.bus_a2, self.e.bus_a2):
            self.admin.post("/api/bus-conductor/", {"bus_id": bus.id, "conductor_id": self.e.cond_a.id}, format="json")
        self.assertEqual(list(Bus_Conductor.objects.filter(conductor=self.e.cond_a).values_list("bus_id", flat=True)),
                         [self.e.bus_a2.id])
        c = Escenario.cliente_http(self.e.cond_a)
        self.assertEqual([v["id"] for v in c.get("/api/viaje/").json()], [v2["id"]])

    def test_no_cambia_de_bus_con_viaje_en_curso(self):
        v = self.programar(self.e.bus_a).json()
        self.admin.post("/api/bus-conductor/", {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cond_a.id}, format="json")
        Viaje.objects.filter(id=v["id"]).update(estado="EN_CURSO", conductor=self.e.cond_a)
        r = self.admin.post("/api/bus-conductor/", {"bus_id": self.e.bus_a2.id, "conductor_id": self.e.cond_a.id}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(Bus_Conductor.objects.filter(conductor=self.e.cond_a, bus=self.e.bus_a).exists())

    def test_validaciones_de_programacion(self):
        self.assertEqual(self.programar(self.e.bus_b).status_code, 400)          # bus de otra agencia
        self.assertEqual(self.programar(self.e.bus_a, fecha="2026-13-40").status_code, 400)
        self.assertEqual(self.programar(self.e.bus_a).status_code, 201)
        self.assertEqual(self.programar(self.e.bus_a).status_code, 409)          # misma hora, mismo bus
        b = Escenario.cliente_http(self.e.admin_b)
        r = b.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a.id,
                                   "fecha": DIA_2, "hora": "06:30"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(b.get("/api/viaje/").json(), [])
        cond = Escenario.cliente_http(self.e.cond_a)
        self.assertEqual(cond.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a.id,
                                                   "fecha": DIA_3, "hora": "06:30"}, format="json").status_code, 403)

    def test_fecha_u_hora_invalida_no_programa_el_viaje(self):
        ayer = (hoy_colombia() - timedelta(days=1)).isoformat()
        for fecha, hora in ((ayer, "06:30"), (DIA_1, "25:99"), (DIA_1, "mañana"), ("2026-02-30", "06:30"), (DIA_1, "")):
            r = self.programar(self.e.bus_a, fecha=fecha, hora=hora)
            self.assertEqual(r.status_code, 400, (fecha, hora))
        self.assertEqual(Viaje.objects.count(), 0)

    def test_programar_guarda_fecha_y_hora_del_paquete_de_su_agencia(self):
        r = self.programar(self.e.bus_a, fecha=DIA_1, hora="07:15")
        self.assertEqual(r.status_code, 201)
        guardado = Viaje.objects.get()
        self.assertEqual((guardado.paquete_id, guardado.bus.agencia_id), (self.e.paq_a.id, self.e.ag_a.id))
        self.assertEqual((r.json()["fecha"], r.json()["hora"]), (DIA_1, "07:15"))

    def test_editar_un_viaje_ya_pasado_sin_cambiar_fecha_no_falla(self):
        viaje = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a,
                                     fecha=hoy_colombia() - timedelta(days=2), hora="06:30")
        r = self.admin.put(f"/api/viaje/{viaje.id}/", {"bus_id": self.e.bus_a2.id}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.admin.put(f"/api/viaje/{viaje.id}/", {"fecha": (hoy_colombia() - timedelta(days=1)).isoformat()},
                           format="json")
        self.assertEqual(r.status_code, 400)

    def test_bus_con_viajes_no_se_borra(self):
        self.programar(self.e.bus_a)
        self.assertEqual(self.admin.delete(f"/api/bus/{self.e.bus_a.id}/").status_code, 409)


class EstadosViajeTest(TestCase):
    """Fase 4: iniciar y finalizar se guardan en la BD y validan transiciones."""

    def setUp(self):
        self.e = Escenario()
        admin = Escenario.cliente_http(self.e.admin_a)
        self.v = admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a.id,
                                            "fecha": DIA_1, "hora": "06:30"}, format="json").json()
        self.v2 = admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a.id,
                                             "fecha": DIA_2, "hora": "06:30"}, format="json").json()
        self.otro = admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a2.id,
                                               "fecha": DIA_1, "hora": "06:30"}, format="json").json()
        admin.post("/api/bus-conductor/", {"bus_id": self.e.bus_a.id, "conductor_id": self.e.cond_a.id}, format="json")
        self.c = Escenario.cliente_http(self.e.cond_a)

    def test_ciclo_persistente(self):
        r = self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["estado"], "EN_CURSO")
        # "cerrar la app y volver": una consulta nueva trae el estado guardado
        self.assertEqual(Escenario.cliente_http(self.e.cond_a).get(f"/api/viaje/{self.v['id']}/").json()["estado"], "EN_CURSO")
        self.assertEqual(Viaje.objects.get(id=self.v["id"]).conductor_id, self.e.cond_a.id)
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/finalizar/").json()["estado"], "COMPLETADO")
        self.assertIsNotNone(Viaje.objects.get(id=self.v["id"]).finalizado_en)

    def test_transiciones_invalidas_y_repetidas(self):
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/finalizar/").status_code, 409)  # aún programado
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/iniciar/").status_code, 200)
        repetido = self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        self.assertEqual(repetido.status_code, 409)
        self.assertEqual(repetido.json()["viaje"]["estado"], "EN_CURSO")
        self.assertEqual(self.c.post(f"/api/viaje/{self.v2['id']}/iniciar/").status_code, 409)  # otro en curso
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/finalizar/").status_code, 200)
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/finalizar/").status_code, 409)
        self.assertEqual(self.c.post(f"/api/viaje/{self.v['id']}/iniciar/").status_code, 409)

    def test_no_inicia_viajes_de_otro_bus_ni_otra_agencia(self):
        self.assertEqual(self.c.post(f"/api/viaje/{self.otro['id']}/iniciar/").status_code, 403)
        b = Escenario.cliente_http(self.e.cond_b)
        self.assertEqual(b.post(f"/api/viaje/{self.v['id']}/iniciar/").status_code, 403)
        self.assertEqual(Viaje.objects.get(id=self.v["id"]).estado, "PROGRAMADO")

    def test_parada_actual_para_retomar_tras_cerrar_la_app(self):
        primera = Itinerario.objects.create(titulo="Plaza", paquete=self.e.paq_a, dia="1", descripcion="d",
                                            hora="07:00", lugar="Centro")
        segunda = Itinerario.objects.create(titulo="Mirador", paquete=self.e.paq_a, dia="1", descripcion="d",
                                            hora="09:00", lugar="Alto")
        url = f"/api/viaje/{self.v['id']}/"
        self.assertIsNone(self.c.get(url).json()["parada_actual"])  # programado
        self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        self.assertIsNone(self.c.get(url).json()["parada_actual"])  # en curso, aún sin llegar
        self.c.post(f"/api/viaje/{self.v['id']}/paradas/{primera.id}/cumplir/")
        # "La app se cerró": una sesión nueva consulta los viajes y sabe en qué parada iba.
        nueva = Escenario.cliente_http(self.e.cond_a)
        en_lista = {v["id"]: v for v in nueva.get("/api/viaje/").json()}[self.v["id"]]
        self.assertEqual(en_lista["parada_actual"]["id"], primera.id)
        self.assertEqual(en_lista["parada_actual"]["nombre"], "Plaza")
        self.c.post(f"/api/viaje/{self.v['id']}/paradas/{segunda.id}/cumplir/")
        self.assertEqual(nueva.get(url).json()["parada_actual"]["nombre"], "Mirador")
        # Repetir una parada ya marcada no cambia la actual (get_or_create no la mueve).
        self.c.post(f"/api/viaje/{self.v['id']}/paradas/{primera.id}/cumplir/")
        self.assertEqual(nueva.get(url).json()["parada_actual"]["nombre"], "Mirador")
        self.c.post(f"/api/viaje/{self.v['id']}/finalizar/")
        self.assertIsNone(nueva.get(url).json()["parada_actual"])
        # Aislamiento: un conductor de otra agencia no ve el viaje ni su parada.
        self.assertEqual(Escenario.cliente_http(self.e.cond_b).get(url).status_code, 404)

    def test_marcar_parada_solo_estando_cerca(self):
        # Plaza de Silvia (Cauca) aprox. 2.6111, -76.3800
        plaza = Itinerario.objects.create(titulo="Plaza", paquete=self.e.paq_a, dia="1", descripcion="d",
                                          hora="07:00", lugar="Silvia", lat="2.611100", lng="-76.380000")
        sin_punto = Itinerario.objects.create(titulo="Mirador", paquete=self.e.paq_a, dia="1", descripcion="d",
                                              hora="09:00", lugar="Alto")
        self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        url = f"/api/viaje/{self.v['id']}/paradas/{plaza.id}/cumplir/"
        sin_gps = self.c.post(url, {}, format="json")
        self.assertEqual((sin_gps.status_code, sin_gps.json()["motivo"]), (400, "sin_ubicacion"))
        lejos = self.c.post(url, {"lat": 2.6200, "lng": -76.3800}, format="json")  # ~1 km al norte
        self.assertEqual((lejos.status_code, lejos.json()["motivo"]), (409, "lejos"))
        self.assertGreater(lejos.json()["distancia_m"], 900)
        self.assertEqual(lejos.json()["radio_m"], 200)
        self.assertFalse(ParadaCumplida.objects.filter(itinerario=plaza).exists())
        cerca = self.c.post(url, {"lat": 2.6120, "lng": -76.3800}, format="json")  # ~100 m
        self.assertEqual(cerca.status_code, 200)
        self.assertTrue(next(p for p in cerca.json() if p["id"] == plaza.id)["cumplida"])
        self.assertEqual(next(p for p in cerca.json() if p["id"] == plaza.id)["lat"], 2.6111)
        # Ya cumplida: repetir no vuelve a exigir la ubicación (idempotente).
        self.assertEqual(self.c.post(url, {}, format="json").status_code, 200)
        # Parada sin coordenadas: no se puede verificar y se permite.
        r = self.c.post(f"/api/viaje/{self.v['id']}/paradas/{sin_punto.id}/cumplir/", {}, format="json")
        self.assertEqual(r.status_code, 200)

    @override_settings(PARADA_RADIO_METROS=50)
    def test_el_radio_se_configura(self):
        plaza = Itinerario.objects.create(titulo="Plaza", paquete=self.e.paq_a, dia="1", descripcion="d",
                                          hora="07:00", lugar="Silvia", lat="2.611100", lng="-76.380000")
        self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        r = self.c.post(f"/api/viaje/{self.v['id']}/paradas/{plaza.id}/cumplir/",
                        {"lat": 2.6120, "lng": -76.3800}, format="json")  # ~100 m > 50 m
        self.assertEqual((r.status_code, r.json()["radio_m"]), (409, 50))

    def test_editar_solo_programado(self):
        admin = Escenario.cliente_http(self.e.admin_a)
        self.c.post(f"/api/viaje/{self.v['id']}/iniciar/")
        self.assertEqual(admin.put(f"/api/viaje/{self.v['id']}/", {"hora": "09:00"}, format="json").status_code, 409)
        self.assertEqual(admin.delete(f"/api/viaje/{self.v['id']}/").status_code, 409)


import threading

from django.db import connections
from django.test import TransactionTestCase


class InicioSimultaneoTest(TransactionTestCase):
    """Dos teléfonos (o dos toques) inician el mismo viaje a la vez: solo uno lo logra."""

    def test_un_solo_inicio(self):
        e = Escenario()
        admin = Escenario.cliente_http(e.admin_a)
        v = admin.post("/api/viaje/", {"paquete_id": e.paq_a.id, "bus_id": e.bus_a.id,
                                       "fecha": DIA_1, "hora": "06:30"}, format="json").json()
        segundo = e.usuario("cond.a2@rt.co", 3, e.ag_a)
        Bus_Conductor.objects.create(bus=e.bus_a, conductor=e.cond_a)
        Bus_Conductor.objects.create(bus=e.bus_a, conductor=segundo)
        clientes = [Escenario.cliente_http(e.cond_a), Escenario.cliente_http(segundo)]
        codigos, barrera = [], threading.Barrier(2)

        def iniciar(c):
            barrera.wait()
            codigos.append(c.post(f"/api/viaje/{v['id']}/iniciar/").status_code)
            connections.close_all()

        hilos = [threading.Thread(target=iniciar, args=(c,)) for c in clientes]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(sorted(codigos), [200, 409])
        self.assertEqual(Viaje.objects.get(id=v["id"]).estado, "EN_CURSO")


class SillasEnElFormularioDelBusTest(TestCase):
    """POST y PUT /bus/ guardan las sillas de una vez, sin pasar por otra pantalla."""

    def setUp(self):
        self.e = Escenario()
        self.c = Escenario.cliente_http(self.e.admin_a)
        self.tipo = TipoBus.objects.create(nombre="Sillas", agencia=self.e.ag_a, capacidad=5)

    def crear(self, **extra):
        datos = {"placa": "SIL123", "tipo_bus_id": self.tipo.id, "marca": "M", "modelo": "2026",
                 "estado": "activo", "fecha_registro": "2026-11-06"}
        return self.c.post("/api/bus/", {**datos, **extra}, format="json")

    def test_crear_bus_guarda_las_sillas(self):
        r = self.crear(sillas=12)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Asiento.objects.filter(tipo_bus=self.tipo).count(), 12)
        self.tipo.refresh_from_db()
        self.assertEqual(self.tipo.capacidad, 12)

    def test_sin_sillas_sigue_funcionando(self):
        self.assertEqual(self.crear().status_code, 200)
        self.assertEqual(Asiento.objects.filter(tipo_bus=self.tipo).count(), 0)

    def test_sillas_invalidas_no_crean_el_bus(self):
        for malo in (0, 101, "x"):
            self.assertEqual(self.crear(sillas=malo).status_code, 400, malo)
        self.assertFalse(Bus.objects.filter(placa="SIL123").exists())

    def test_editar_bus_cambia_las_sillas(self):
        bus_id = self.crear(sillas=12).json()["id"]
        r = self.c.put(f"/api/bus/{bus_id}/", {"sillas": 8}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Asiento.objects.filter(tipo_bus=self.tipo).count(), 8)


class AsientosBusTest(TestCase):
    """POST /bus/<id>/asientos/ genera las sillas del tipo de bus (plantilla compartida por tipo)."""

    def setUp(self):
        self.e = Escenario()
        self.c = Escenario.cliente_http(self.e.admin_a)

    def numeros(self, tipo):
        from buses.models import Asiento
        return sorted(Asiento.objects.filter(tipo_bus=tipo).values_list("numero_asiento", flat=True))

    def test_genera_sillas_y_actualiza_capacidad(self):
        r = self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 12}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["cantidad"], 12)
        self.assertEqual(self.numeros(self.e.tipo_a), list(range(1, 13)))
        self.e.tipo_a.refresh_from_db()
        self.assertEqual(self.e.tipo_a.capacidad, 12)
        consulta = self.c.get(f"/api/bus/{self.e.bus_a.id}/asientos/").json()
        self.assertEqual(consulta["cantidad"], 12)
        self.assertEqual(consulta["buses_mismo_tipo"], 2)

    def test_reducir_borra_las_sobrantes_y_no_duplica(self):
        self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 10}, format="json")
        self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 10}, format="json")
        self.assertEqual(self.numeros(self.e.tipo_a), list(range(1, 11)))
        r = self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 4}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.numeros(self.e.tipo_a), [1, 2, 3, 4])

    def test_no_borra_sillas_reservadas(self):
        from buses.models import Asiento
        from reservas.models import AsientoReserva, Reserva
        self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 10}, format="json")
        reserva = Reserva.objects.create(fecha_reserva=timezone.now(), usuario=self.e.cliente, paquete=self.e.paq_a)
        AsientoReserva.objects.create(reserva=reserva, asiento=Asiento.objects.get(tipo_bus=self.e.tipo_a, numero_asiento=9))
        r = self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 5}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.numeros(self.e.tipo_a)), 10)

    def test_valida_cantidad(self):
        for malo in (0, -1, 101, "abc", None):
            r = self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": malo}, format="json")
            self.assertEqual(r.status_code, 400, malo)

    def test_aislamiento_por_agencia(self):
        r = self.c.post(f"/api/bus/{self.e.bus_b.id}/asientos/", {"cantidad": 5}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.numeros(self.e.tipo_b), [])
        conductor = Escenario.cliente_http(self.e.cond_a)
        self.assertEqual(conductor.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 5}, format="json").status_code, 403)
        anonimo = APIClient().post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 5}, format="json")
        self.assertIn(anonimo.status_code, (401, 403))
        self.assertEqual(self.c.post("/api/bus/999/asientos/", {"cantidad": 5}, format="json").status_code, 404)

    def test_la_app_ve_las_sillas_de_la_salida(self):
        from buses.models import Viaje
        self.c.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 8}, format="json")
        viaje = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a, fecha=timezone.localdate(), hora="08:00")
        sillas = APIClient().get(f"/api/asiento/?viaje_id={viaje.id}").json()
        self.assertEqual(len(sillas), 8)
        self.assertFalse(any(s["ocupado"] for s in sillas))


class UnViajePorDiaTest(TestCase):
    """Sub-paso 1B: un bus hace un solo viaje por día; el paquete sí se repite en días distintos."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def programar(self, bus, fecha=DIA_1, hora="06:30"):
        return self.admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": bus.id,
                                               "fecha": fecha, "hora": hora}, format="json")

    def test_mismo_bus_mismo_dia_otra_hora_da_409(self):
        primero = self.programar(self.e.bus_a).json()
        r = self.programar(self.e.bus_a, hora="15:00")
        self.assertEqual(r.status_code, 409)
        self.assertIn("un viaje por día", r.json()["message"])
        self.assertEqual(r.json()["viaje"]["id"], primero["id"])

    def test_mismo_paquete_otro_dia_u_otro_bus_si(self):
        self.assertEqual(self.programar(self.e.bus_a).status_code, 201)
        self.assertEqual(self.programar(self.e.bus_a, fecha=DIA_2).status_code, 201)
        self.assertEqual(self.programar(self.e.bus_a2).status_code, 201)

    def test_editar_excluye_el_propio_viaje(self):
        v1 = self.programar(self.e.bus_a).json()
        v2 = self.programar(self.e.bus_a, fecha=DIA_2).json()
        # cambiar solo la hora no choca consigo mismo
        self.assertEqual(self.admin.put(f"/api/viaje/{v1['id']}/", {"hora": "09:00"}, format="json").status_code, 200)
        # mover v2 al día de v1 con el mismo bus: 409
        self.assertEqual(self.admin.put(f"/api/viaje/{v2['id']}/", {"fecha": DIA_1}, format="json").status_code, 409)
        # con otro bus sí puede ir ese día
        r = self.admin.put(f"/api/viaje/{v2['id']}/", {"fecha": DIA_1, "bus_id": self.e.bus_a2.id}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_la_base_tambien_lo_impide(self):
        from django.db import IntegrityError, transaction
        Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a, fecha=DIA_1, hora="06:30")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a, fecha=DIA_1, hora="18:00")


class BusAgenciaEstadoTest(TestCase):
    """Sub-paso 1C: la agencia del bus sale de la sesión del admin y el estado es uno de los válidos."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def datos(self, **extra):
        d = {"placa": "NUE123", "tipo_bus_id": self.e.tipo_a.id, "marca": "m", "modelo": "m",
             "fecha_registro": "2026-10-28"}
        d.update(extra)
        return d

    def test_admin_crea_sin_agencia_y_se_ignora_la_del_body(self):
        r = self.admin.post("/api/bus/", self.datos(), format="json")
        self.assertEqual(r.status_code, 200)
        bus = Bus.objects.get(id=r.json()["id"])
        self.assertEqual((bus.agencia_id, bus.estado), (self.e.ag_a.id, "activo"))
        # aunque mande otra agencia, el bus queda en la suya
        r = self.admin.post("/api/bus/", self.datos(placa="OTR999", agencia_id=self.e.ag_b.id), format="json")
        self.assertEqual(Bus.objects.get(id=r.json()["id"]).agencia_id, self.e.ag_a.id)

    def test_superadmin_indica_la_agencia(self):
        s = Escenario.cliente_http(self.e.super)
        self.assertEqual(s.post("/api/bus/", self.datos(), format="json").status_code, 400)
        r = s.post("/api/bus/", self.datos(agencia_id=self.e.ag_a.id), format="json")
        self.assertEqual(r.status_code, 200)

    def test_estado_valido(self):
        self.assertEqual(self.admin.post("/api/bus/", self.datos(estado="dañado"), format="json").status_code, 400)
        r = self.admin.post("/api/bus/", self.datos(estado="Mantenimiento"), format="json")
        self.assertEqual(Bus.objects.get(id=r.json()["id"]).estado, "mantenimiento")
        url = f"/api/bus/{self.e.bus_a.id}/"
        self.assertEqual(self.admin.put(url, {"estado": "roto"}, format="json").status_code, 400)
        self.assertEqual(self.admin.put(url, {"estado": "inactivo"}, format="json").status_code, 200)
        self.e.bus_a.refresh_from_db()
        self.assertEqual((self.e.bus_a.estado, self.e.bus_a.placa), ("inactivo", "AAA111"))

    def test_admin_no_edita_ni_mueve_buses_ajenos(self):
        b = Escenario.cliente_http(self.e.admin_b)
        self.assertEqual(b.put(f"/api/bus/{self.e.bus_a.id}/", {"estado": "inactivo"}, format="json").status_code, 403)
        self.admin.put(f"/api/bus/{self.e.bus_a.id}/", {"agencia_id": self.e.ag_b.id}, format="json")
        self.e.bus_a.refresh_from_db()
        self.assertEqual(self.e.bus_a.agencia_id, self.e.ag_a.id)

    def test_bus_no_activo_no_se_programa(self):
        Bus.objects.filter(id=self.e.bus_a.id).update(estado="mantenimiento")
        r = self.admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a.id,
                                            "fecha": DIA_1, "hora": "06:30"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("mantenimiento", r.json()["message"])
        v = self.admin.post("/api/viaje/", {"paquete_id": self.e.paq_a.id, "bus_id": self.e.bus_a2.id,
                                            "fecha": DIA_1, "hora": "06:30"}, format="json").json()
        # tampoco se puede cambiar un viaje a un bus en mantenimiento
        self.assertEqual(self.admin.put(f"/api/viaje/{v['id']}/", {"bus_id": self.e.bus_a.id}, format="json").status_code, 400)


class BusMultitenantTest(TestCase):
    """Lectura de buses aislada por agencia y sin pasar a mantenimiento un bus con viajes pendientes."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def test_cada_agencia_ve_solo_sus_buses(self):
        placas = {b["placa"] for b in self.admin.get("/api/bus/").json()}
        self.assertEqual(placas, {"AAA111", "AAA222"})
        self.assertEqual(len(Escenario.cliente_http(self.e.super).get("/api/bus/").json()), 3)
        conductor = Escenario.cliente_http(self.e.cond_a)
        self.assertEqual(conductor.get("/api/bus/").json(), [])
        Bus_Conductor.objects.create(bus=self.e.bus_a, conductor=self.e.cond_a)
        # Ni un bus sin asignar ni una asociación incoherente a otra agencia se filtran al conductor.
        Bus_Conductor.objects.create(bus=self.e.bus_b, conductor=self.e.cond_a)
        self.assertEqual({b["placa"] for b in conductor.get("/api/bus/").json()}, {"AAA111"})
        self.assertEqual(Escenario.cliente_http(self.e.cliente).get("/api/bus/").json(), [])
        self.assertEqual(Escenario.cliente_http().get("/api/bus/").json(), [])
        self.assertEqual(self.admin.get(f"/api/bus/{self.e.bus_b.id}/").status_code, 404)
        self.assertEqual(self.admin.get(f"/api/bus/{self.e.bus_a.id}/").status_code, 200)
        self.assertEqual(self.admin.get("/api/bus/placa/BBB111/").json(), {"mensaje": "Bus no encontrado"})
        self.assertEqual(self.admin.get("/api/bus/placa/AAA111/").json()["id"], self.e.bus_a.id)

    def test_no_pasa_a_mantenimiento_con_viajes_pendientes(self):
        url = f"/api/bus/{self.e.bus_a.id}/"
        pasado = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a,
                                      fecha=hoy_colombia() - timedelta(days=3), hora="06:30")
        futuro = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a, fecha=DIA_1, hora="06:30")
        r = self.admin.put(url, {"estado": "mantenimiento"}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual([v["id"] for v in r.json()["viajes"]], [futuro.id])  # el viaje pasado no cuenta
        # se reasigna el viaje a otro bus y ya se puede
        self.assertEqual(self.admin.put(f"/api/viaje/{futuro.id}/", {"bus_id": self.e.bus_a2.id},
                                        format="json").status_code, 200)
        self.assertEqual(self.admin.put(url, {"estado": "mantenimiento"}, format="json").status_code, 200)
        self.assertTrue(Viaje.objects.filter(id=pasado.id).exists())


class TipoBusAgenciaTest(TestCase):
    """/tipobus/: agencia desde la sesión, datos validados, id en la respuesta y lista por agencia."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def test_admin_crea_sin_agencia_201_con_id(self):
        r = self.admin.post("/api/tipobus/", {"nombre": "Buseta", "capacidad": 20}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        tipo = TipoBus.objects.get(id=r.json()["id"])
        self.assertEqual((tipo.agencia_id, tipo.capacidad, tipo.descripcion), (self.e.ag_a.id, 20, ""))

    def test_datos_invalidos_400(self):
        for datos in ({"capacidad": 20}, {"nombre": "X", "capacidad": 0}, {"nombre": "X", "capacidad": "abc"}):
            self.assertEqual(self.admin.post("/api/tipobus/", datos, format="json").status_code, 400, datos)

    def test_lista_del_admin_solo_su_agencia_y_anonimo_todas(self):
        ids_admin = {t["id"] for t in self.admin.get("/api/tipobus/").json()}
        self.assertEqual(ids_admin, {self.e.tipo_a.id})
        ids_anonimo = {t["id"] for t in APIClient().get("/api/tipobus/").json()}
        self.assertTrue({self.e.tipo_a.id, self.e.tipo_b.id} <= ids_anonimo)
        self.assertEqual(self.admin.get(f"/api/tipobus/{self.e.tipo_b.id}/").status_code, 404)

    def test_put_parcial_conserva_y_no_cambia_de_agencia(self):
        r = self.admin.put(f"/api/tipobus/{self.e.tipo_a.id}/", {"capacidad": 30}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.e.tipo_a.refresh_from_db()
        self.assertEqual((self.e.tipo_a.nombre, self.e.tipo_a.capacidad), ("T", 30))
        r = self.admin.put(f"/api/tipobus/{self.e.tipo_a.id}/", {"agencia_id": self.e.ag_b.id}, format="json")
        self.assertEqual(r.status_code, 403)
        sup = Escenario.cliente_http(self.e.super)
        r = sup.put(f"/api/tipobus/{self.e.tipo_a.id}/", {"agencia_id": self.e.ag_b.id}, format="json")
        self.assertEqual(r.status_code, 409)  # bus_a ya usa ese tipo


class ViajePaqueteActivoTest(TestCase):
    """Solo un paquete 'activo' se programa en un viaje."""

    def test_paquete_inactivo_400(self):
        e = Escenario()
        e.paq_a.estado = "inactivo"
        e.paq_a.save()
        admin = Escenario.cliente_http(e.admin_a)
        manana = (hoy_colombia() + timedelta(days=1)).isoformat()
        datos = {"paquete_id": e.paq_a.id, "bus_id": e.bus_a.id, "fecha": manana, "hora": "06:30"}
        r = admin.post("/api/viaje/", datos, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("activo", r.json()["message"])
        e.paq_a.estado = "activo"
        e.paq_a.save()
        self.assertEqual(admin.post("/api/viaje/", datos, format="json").status_code, 201)


class ConductorVariasAgenciasTest(TestCase):
    """Un conductor tiene un bus por agencia: asignarle otro en una agencia no toca las demás."""

    def setUp(self):
        self.e = Escenario()
        UsuarioAgencia.objects.create(usuario=self.e.cond_a, agencia=self.e.ag_b)
        self.admin_a = Escenario.cliente_http(self.e.admin_a)
        self.admin_b = Escenario.cliente_http(self.e.admin_b)

    def asignar(self, cliente, bus):
        return cliente.post("/api/bus-conductor/", {"bus_id": bus.id, "conductor_id": self.e.cond_a.id}, format="json")

    def test_conserva_el_bus_de_cada_agencia(self):
        self.assertEqual(self.asignar(self.admin_a, self.e.bus_a).status_code, 201)
        r = self.asignar(self.admin_b, self.e.bus_b)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["reemplazadas"], 0)
        buses = set(Bus_Conductor.objects.filter(conductor=self.e.cond_a).values_list("bus_id", flat=True))
        self.assertEqual(buses, {self.e.bus_a.id, self.e.bus_b.id})

    def test_cada_admin_ve_solo_el_bus_de_su_agencia(self):
        self.asignar(self.admin_a, self.e.bus_a)
        self.asignar(self.admin_b, self.e.bus_b)
        for cliente, bus in ((self.admin_a, self.e.bus_a), (self.admin_b, self.e.bus_b)):
            fila = [u for u in cliente.get("/api/usuario/?rol_id=3").json() if u["id"] == self.e.cond_a.id][0]
            self.assertEqual(fila["placa"], bus.placa)


class PlacaBusTest(TestCase):
    """La placa no se repite y no puede quedar vacía."""

    def setUp(self):
        self.e = Escenario()
        self.admin = Escenario.cliente_http(self.e.admin_a)

    def crear(self, placa):
        return self.admin.post("/api/bus/", {"placa": placa, "tipo_bus_id": self.e.tipo_a.id, "marca": "m",
                                             "modelo": "m", "fecha_registro": "2026-01-01"}, format="json")

    def test_placa_repetida_o_vacia(self):
        self.assertEqual(self.crear(self.e.bus_a.placa.lower()).status_code, 400)
        self.assertEqual(self.crear(self.e.bus_b.placa).status_code, 400)
        self.assertEqual(self.crear("").status_code, 400)
        self.assertEqual(self.crear("NUE999").status_code, 200)

    def test_editar_placa(self):
        ruta = f"/api/bus/{self.e.bus_a.id}/"
        self.assertEqual(self.admin.put(ruta, {"placa": self.e.bus_a2.placa}, format="json").status_code, 400)
        self.assertEqual(self.admin.put(ruta, {"placa": self.e.bus_a.placa}, format="json").status_code, 200)


class AislamientoSillasTest(TestCase):
    """Las sillas de otra agencia no se ven; el mapa sigue abierto para clientes y visitantes."""

    def setUp(self):
        self.e = Escenario()
        self.silla = Asiento.objects.create(tipo_bus=self.e.tipo_a, numero_asiento=90)
        self.viaje = Viaje.objects.create(paquete=self.e.paq_a, bus=self.e.bus_a,
                                          fecha=timezone.localdate() + timedelta(days=5), hora="06:00")
        self.rutas = (f"/api/asiento/{self.silla.id}/", f"/api/asiento/?tipo_bus_id={self.e.tipo_a.id}",
                      f"/api/asiento/?viaje_id={self.viaje.id}")

    def test_otra_agencia_recibe_404(self):
        for usuario in (self.e.admin_b, self.e.cond_b):
            cliente = Escenario.cliente_http(usuario)
            for ruta in self.rutas:
                self.assertEqual(cliente.get(ruta).status_code, 404, ruta)
            self.assertEqual(cliente.get("/api/asiento/numero/90/").json(), [])

    def test_su_agencia_y_el_catalogo_si_ven(self):
        for usuario in (self.e.admin_a, self.e.cliente, self.e.super, None):
            cliente = Escenario.cliente_http(usuario) if usuario else Escenario.cliente_http()
            for ruta in self.rutas:
                self.assertEqual(cliente.get(ruta).status_code, 200, ruta)


def mapa_de(filas, columnas, pasillo):
    asientos = []
    numero = 1
    for fila in range(1, filas + 1):
        for columna in range(1, columnas + 1):
            asientos.append({
                "numero": numero,
                "fila": fila,
                "columna": columna,
                "lado": "izquierda" if columna <= pasillo else "derecha",
            })
            numero += 1
    return {
        "filas": filas,
        "columnas": columnas,
        "pasillo_despues_de_columna": pasillo,
        "asientos": asientos,
    }


class MapaFotografiadoTest(TestCase):
    """El conductor guarda la cuadrícula en SU bus. Un tipo compartido no se modifica."""

    def setUp(self):
        self.e = Escenario()
        self.conductor = Escenario.cliente_http(self.e.cond_a)

    def test_crear_bus_y_guardar_el_mapa_en_ese_bus(self):
        from buses.models import AsientoBus
        antes = Asiento.objects.filter(tipo_bus=self.e.tipo_a).count()
        creado = self.conductor.post("/api/bus/", {
            "placa": "FOTO01", "marca": "Chevrolet", "modelo": "2020", "estado": "activo", "sillas": 4,
        }, format="json")
        self.assertEqual(creado.status_code, 200, creado.content)
        bus_id = creado.json()["id"]
        mapa = self.conductor.post(f"/api/bus/{bus_id}/asientos/", mapa_de(2, 2, 1), format="json")
        self.assertEqual(mapa.status_code, 200, mapa.content)
        cuerpo = mapa.json()
        self.assertEqual(cuerpo["filas"], 2)
        self.assertEqual(cuerpo["columnas"], 2)
        self.assertEqual(cuerpo["pasillo_despues_de_columna"], 1)
        self.assertEqual(cuerpo["total"], 4)
        self.assertEqual(len(cuerpo["asientos"]), 4)
        self.assertTrue(all(silla["estado"] == "libre" for silla in cuerpo["asientos"]))
        self.assertEqual(Asiento.objects.filter(tipo_bus=self.e.tipo_a).count(), antes)
        tipo = TipoBus.objects.get(nombre="Distribución FOTO01")
        self.assertEqual(tipo.buses.count(), 1)
        self.assertEqual(Asiento.objects.filter(tipo_bus=tipo).count(), 4)
        self.assertEqual(AsientoBus.objects.filter(bus_id=bus_id).count(), 4)
        self.assertTrue(Bus_Conductor.objects.filter(bus_id=bus_id, conductor=self.e.cond_a).exists())
        consulta = self.conductor.get(f"/api/bus/{bus_id}/asientos/")
        self.assertEqual(consulta.json()["total"], 4)

    def test_el_mapa_de_un_tipo_compartido_no_cambia_la_plantilla(self):
        from buses.models import AsientoBus
        antes = list(Asiento.objects.filter(tipo_bus=self.e.tipo_a).values_list("numero_asiento", flat=True))
        r = self.conductor.post(f"/api/bus/{self.e.bus_a.id}/asientos/", mapa_de(1, 2, 1), format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(Asiento.objects.filter(tipo_bus=self.e.tipo_a).values_list("numero_asiento", flat=True)), antes)
        self.assertEqual(AsientoBus.objects.filter(bus=self.e.bus_a).count(), 2)
        self.assertEqual(self.e.tipo_a.buses.count(), 2)

    def test_la_cantidad_sigue_siendo_solo_del_administrador(self):
        r = self.conductor.post(f"/api/bus/{self.e.bus_a.id}/asientos/", {"cantidad": 5}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_otro_conductor_no_guarda_el_mapa(self):
        otro = Escenario.cliente_http(self.e.cond_b)
        r = otro.post(f"/api/bus/{self.e.bus_a.id}/asientos/", mapa_de(1, 2, 1), format="json")
        self.assertEqual(r.status_code, 403)
