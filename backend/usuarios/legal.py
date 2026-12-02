"""Documentos versionados y aceptación explícita; nunca se registra la aceptación de un borrador."""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import APIException, ValidationError

from .models import AceptacionLegal


class DocumentoActualizado(APIException):
    status_code = 409
    default_detail = "Los documentos cambiaron. Vuelve a leer la versión actual."


def documento_actual():
    ruta = getattr(settings, "LEGAL_DOCUMENTO", Path(__file__).with_name("legal_documento.json"))
    documento = json.loads(Path(ruta).read_text(encoding="utf-8"))
    publicado = getattr(settings, "LEGAL_PUBLICADO", False) is True
    huella = hashlib.sha256(json.dumps(documento, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()
    if publicado:
        responsable = documento.get("responsable", {})
        completo = all(isinstance(responsable.get(campo), str) and responsable[campo].strip()
                       for campo in ("nombre", "nit", "direccion", "correo"))
        if "borrador" in documento["version"].lower() or not completo:
            raise ImproperlyConfigured("Completa y aprueba el documento legal antes de publicarlo.")
        if any("PENDIENTE" in seccion["contenido"] or "BORRADOR" in seccion["contenido"]
               for tipo in ("terminos", "privacidad") for seccion in documento[tipo]):
            raise ImproperlyConfigured("El documento legal todavía contiene apartados sin aprobar.")
        if AceptacionLegal.objects.filter(version=documento["version"]).exclude(huella=huella).exists():
            raise ImproperlyConfigured("El contenido de una versión aceptada es inmutable. Publica otra versión.")
    return {**documento, "publicado": publicado, "huella": huella}


def validar_aceptacion(datos, documento=None):
    documento = documento or documento_actual()
    if not documento["publicado"]:
        return None
    if not isinstance(datos, dict) or datos.get("acepta_terminos") is not True or datos.get("autoriza_datos") is not True:
        raise ValidationError({"message": "Debes aceptar los términos y autorizar el tratamiento de datos.",
                               "motivo": "aceptacion_legal_requerida"})
    if datos.get("version") != documento["version"] or datos.get("huella") != documento["huella"]:
        raise DocumentoActualizado()
    return documento


def guardar_aceptacion(usuario, documento):
    if documento is None:
        return None
    registro, _ = AceptacionLegal.objects.get_or_create(
        usuario=usuario, version=documento["version"],
        defaults={"huella": documento["huella"], "documento": documento,
                  "acepta_terminos": True, "autoriza_datos": True})
    if registro.huella != documento["huella"]:
        raise DocumentoActualizado()
    return registro
