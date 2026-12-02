from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView
from .legal_views import DocumentosLegalesView, AceptacionLegalView
from .views import (
    LoginView, DispositivoView, VerificarCorreoView, VerificarCorreoConfirmarView,
    LoginGoogleView,
    LogoutView,
    UsuarioPerfilView,
    PasswordResetView,
    PasswordResetConfirmarView,
    UsuarioView, UsuarioIdView, UsuarioDocumentoView, RolView,
    UsuarioAgenciaView, UsuarioAgenciaIdView,
    DashboardResumenView, ResumenAgenciasView, ReporteView,
    AgenciaView, AgenciaIdView, AgenciaNitView, AgenciaDireccionView,
)

urlpatterns = [
    path('legal/documentos/', DocumentosLegalesView.as_view(), name='documentos-legales'),
    path('legal/aceptacion/', AceptacionLegalView.as_view(), name='aceptacion-legal'),
    # Login
    path('login/', LoginView.as_view(), name='login'),
    path('dispositivo/', DispositivoView.as_view(), name='dispositivo'),
    path('verificar-correo/', VerificarCorreoView.as_view(), name='verificar-correo'),
    path('verificar-correo/confirmar/', VerificarCorreoConfirmarView.as_view(), name='verificar-correo-confirmar'),
    path('login/google/', LoginGoogleView.as_view(), name='login-google'),
    path('logout/', LogoutView.as_view(), name='logout'),
    # Renovar la sesión: POST {"refresh": "..."} devuelve {"access": "...", "refresh": "..."}
    path('token/refresh/', TokenRefreshView.as_view(), name='token-refresh'),
    path('password/reset/', PasswordResetView.as_view(), name='password-reset'),
    path('password/reset/confirmar/', PasswordResetConfirmarView.as_view(), name='password-reset-confirmar'),
    path('recuperar-contrasena/', PasswordResetView.as_view(), name='recuperar-contrasena'),
    path('recuperar-contrasena/confirmar/', PasswordResetConfirmarView.as_view(), name='recuperar-contrasena-confirmar'),

    # Usuario
    path('usuario/', UsuarioView.as_view(), name='usuario'),
    path('usuario/<int:id>/', UsuarioIdView.as_view(), name='usuario-id'),
    path('usuario/perfil/', UsuarioPerfilView.as_view(), name='usuario-perfil'),
    path('usuarios/documento/<str:numero_documento>/', UsuarioDocumentoView.as_view(), name='usuario-documento'),
    path('usuario-agencia/', UsuarioAgenciaView.as_view(), name='usuario-agencia'),
    path('usuario-agencia/<int:id>/', UsuarioAgenciaIdView.as_view(), name='usuario-agencia-id'),

    # Rol
    path('rol/', RolView.as_view(), name='rol'),

    # Dashboard
    path('dashboard/resumen/', DashboardResumenView.as_view(), name='dashboard-resumen'),
    path('dashboard/agencias/', ResumenAgenciasView.as_view(), name='dashboard-agencias'),
    path('dashboard/reporte/', ReporteView.as_view(), name='dashboard-reporte'),

    # Agencia
    path('agencia/', AgenciaView.as_view(), name='agencia'),
    path('agencia/<int:id>/', AgenciaIdView.as_view(), name='agencia-id'),
    path('agencia/nit/<str:nit>/', AgenciaNitView.as_view(), name='agencia-nit'),
    path('agencia/direccion/<str:direccion>/', AgenciaDireccionView.as_view(), name='agencia-direccion'),
]