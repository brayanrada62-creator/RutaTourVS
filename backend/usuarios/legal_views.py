from rest_framework.exceptions import NotAuthenticated, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .legal import documento_actual, guardar_aceptacion, validar_aceptacion
from .models import AceptacionLegal
from .permisos import SesionVigente, usuario_de


class DocumentosLegalesView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(documento_actual(), headers={"Cache-Control": "no-store"})


class AceptacionLegalView(APIView):
    permission_classes = [IsAuthenticated, SesionVigente]

    def _usuario(self, request):
        usuario = usuario_de(request)
        if usuario is None:
            raise NotAuthenticated("Inicia sesión con una cuenta válida.")
        return usuario

    def get(self, request):
        usuario = self._usuario(request)
        doc = documento_actual()
        registro = AceptacionLegal.objects.filter(usuario=usuario, version=doc["version"],
                                                  huella=doc["huella"], acepta_terminos=True,
                                                  autoriza_datos=True).first()
        return Response({"version": doc["version"], "huella": doc["huella"], "publicado": doc["publicado"],
                         "aceptado": registro is not None,
                         "aceptado_en": registro.aceptado_en if registro else None},
                        headers={"Cache-Control": "no-store"})

    def post(self, request):
        usuario = self._usuario(request)
        doc = validar_aceptacion(request.data)
        if doc is None:
            raise ValidationError({"message": "El documento está en revisión; no admite aceptación."})
        registro = guardar_aceptacion(usuario, doc)
        return Response({"version": registro.version, "huella": registro.huella, "publicado": True,
                         "aceptado": True, "aceptado_en": registro.aceptado_en})
