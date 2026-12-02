"""Envío del push con Firebase Cloud Messaging (solo el aviso; el historial vive en la base de datos).

Chat y avisos comparten credenciales: FIREBASE_CREDENTIALS_FILE (ruta al JSON) o
FIREBASE_CREDENTIALS (JSON como texto). El archivo tiene prioridad.
Sin eso no hace nada: la notificación igual queda guardada y se ve en el centro de notificaciones.
"""
import logging
import json
import threading

from django.conf import settings

logger = logging.getLogger(__name__)
_app = None
_candado = threading.Lock()


def _iniciar():
    global _app
    if _app is not None:
        return _app
    ruta = getattr(settings, "FIREBASE_CREDENTIALS_FILE", "")
    contenido = getattr(settings, "FIREBASE_CREDENTIALS", "")
    if not ruta and not contenido:
        return None
    import firebase_admin
    from firebase_admin import credentials
    with _candado:
        if _app is None:
            certificado = ruta if ruta else json.loads(contenido)
            _app = firebase_admin.initialize_app(credentials.Certificate(certificado), name="rutatour")
    return _app


def enviar_push(tokens, titulo, mensaje, datos):
    """Manda el push a cada token. Devuelve los tokens que FCM rechazó por inválidos (hay que borrarlos).
    Nunca lanza: un fallo de FCM no debe romper la operación de negocio que originó el aviso."""
    if not tokens:
        return []
    try:
        app = _iniciar()
        if app is None:
            return []
        from firebase_admin import messaging
        # Solo "data" (todo texto): así MensajesPush.onMessageReceived corre también con la app cerrada.
        carga = {k: str(v) for k, v in datos.items()}
        carga.update({"titulo": titulo, "cuerpo": mensaje})
        invalidos = []
        for token in tokens:
            try:
                messaging.send(
                    messaging.Message(token=token, data=carga, android=messaging.AndroidConfig(priority="high")),
                    app=app,
                )
            except (messaging.UnregisteredError, messaging.SenderIdMismatchError):
                invalidos.append(token)
            except Exception:  # noqa: BLE001 - red, cuota, etc.
                logger.exception("No se pudo enviar el push FCM")
        return invalidos
    except Exception:  # noqa: BLE001
        logger.exception("FCM no está disponible")
        return []
