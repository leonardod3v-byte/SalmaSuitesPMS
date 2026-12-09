import logging

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.http import HttpResponseNotFound, HttpResponseServerError, JsonResponse
from django.urls import include, path

logger = logging.getLogger(__name__)


def health_check(request):
    """Comprobación pública de salud: no expone detalles internos.

    Cualquier error de conexión/consulta se registra en el log del servidor y
    el cliente solo recibe un estado genérico.
    """
    try:
        User = get_user_model()
        User.objects.exists()
    except Exception:
        logger.exception('Health check: fallo al consultar la base de datos')
        return JsonResponse({'status': 'error'}, status=500)

    return JsonResponse({'status': 'ok'}, status=200)


def handler404(request, exception):
    """Errores de ruta sin incluir la excepción original en la respuesta."""
    if request.path.startswith('/api/'):
        return JsonResponse({'detail': 'Recurso no encontrado.'}, status=404)
    return HttpResponseNotFound('Recurso no encontrado.')


def handler500(request):
    """Error interno genérico; el detalle queda únicamente en los logs."""
    logger.error('Error no controlado en %s %s', request.method, request.path)
    if request.path.startswith('/api/'):
        return JsonResponse({'detail': 'Error interno del servidor.'}, status=500)
    return HttpResponseServerError('Error interno del servidor.')


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', health_check, name='health_check'),
    path('api/auth/', include('apps.usuarios.urls')),
    path('api/habitaciones/', include('apps.habitaciones.urls')),
    path('api/huespedes/', include('apps.huespedes.urls')),
    path('api/reservaciones/', include('apps.reservaciones.urls')),
    path('api/inventario/', include('apps.inventario.urls')),
    path('api/dashboard/', include('apps.dashboard.urls')),
    path('api/reportes/', include('apps.reportes.urls')),
    path('api/bitacora/', include('apps.bitacora.urls')),
    path('api/configuracion/', include('apps.configuracion.urls')),
    path('api/empresas/', include('apps.empresas.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

    # Debug toolbar
    try:
        import debug_toolbar
        urlpatterns = [path('__debug__/', include(debug_toolbar.urls))] + urlpatterns
    except ImportError:
        pass
