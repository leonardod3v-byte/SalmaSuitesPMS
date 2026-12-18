"""Protección CSRF para autenticación basada en cookie.

DRF marca todas las ``@api_view`` como ``csrf_exempt``, por lo que el
``CsrfViewMiddleware`` de Django no valida esas peticiones. Mientras la API
acepte el token de autenticación en una cookie ``HttpOnly``, cualquier sitio
podría disparar POST/PATCH/DELETE con las credenciales del usuario (P0-1).

Este middleware aplica defensa en profundidad sobre las rutas de la API:

* sólo actúa cuando el request trae la cookie ``auth_token``;
* exige el patrón *double submit*: cookie ``csrftoken`` == header
  ``X-CSRFToken``;
* valida ``Origin``/``Referer`` contra ``CSRF_TRUSTED_ORIGINS``;
* excluye login y recuperación de contraseña (no hay sesión que proteger).

Las peticiones que usan ``Authorization: Token ...`` sin cookie no necesitan
CSRF, porque un sitio externo no puede fijar ese header.
"""

from urllib.parse import urlparse

from django.conf import settings
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare

SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS', 'TRACE'})
CSRF_EXEMPT_PREFIXES = (
    '/api/auth/login/',
    '/api/auth/password-reset/',
    '/api/health/',
    '/api/auth/register/',
)


class CookieAuthCSRFMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._requires_csrf(request):
            if not self._origin_allowed(request):
                return JsonResponse(
                    {'detail': 'Origen de la petición no permitido.'},
                    status=403,
                )

            cookie_token = request.COOKIES.get(settings.CSRF_COOKIE_NAME, '')
            header_token = request.META.get('HTTP_X_CSRFTOKEN', '')
            if not cookie_token or not header_token or not constant_time_compare(
                cookie_token, header_token
            ):
                return JsonResponse(
                    {'detail': 'CSRF token ausente o inválido.'},
                    status=403,
                )

        return self.get_response(request)

    def _requires_csrf(self, request) -> bool:
        if request.method in SAFE_METHODS:
            return False
        # Si la petición trae header Authorization: Token válido, no requiere CSRF.
        # El token en header no puede ser fijado por un sitio externo (no es cookie).
        auth_header = request.META.get('HTTP_AUTHORIZATION', '')
        if auth_header.startswith('Token '):
            return False
        if not request.COOKIES.get(settings.AUTH_TOKEN_COOKIE_NAME):
            return False
        path = request.path_info
        if not path.startswith('/api/'):
            # El admin de Django usa su propio CSRF de formulario/sesión.
            return False
        return not any(path.startswith(prefix) for prefix in CSRF_EXEMPT_PREFIXES)

    def _origin_allowed(self, request) -> bool:
        trusted = {
            origin.rstrip('/')
            for origin in getattr(settings, 'CSRF_TRUSTED_ORIGINS', [])
            if origin
        }
        if not trusted:
            return True

        origin = request.META.get('HTTP_ORIGIN')
        if origin:
            return origin.rstrip('/') in trusted

        referer = request.META.get('HTTP_REFERER')
        if referer:
            parsed = urlparse(referer)
            if not parsed.scheme or not parsed.netloc:
                return False
            return f'{parsed.scheme}://{parsed.netloc}' in trusted

        # Sin Origin/Referer (clientes servidor-a-servidor o tests): se acepta
        # si el double-submit CSRF ya fue validado.
        return True
