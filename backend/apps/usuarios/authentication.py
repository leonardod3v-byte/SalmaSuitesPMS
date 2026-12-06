from django.conf import settings
from rest_framework.authentication import TokenAuthentication


class CookieTokenAuthentication(TokenAuthentication):
    """Autentica con el token guardado en una cookie HttpOnly.

    La cookie es la vía principal del navegador; el header ``Authorization``
    sigue disponible para clientes/scripts. El CSRF de las peticiones con
    cookie se valida en ``apps.usuarios.middleware.CookieAuthCSRFMiddleware``.
    """

    def authenticate(self, request):
        token_key = request.COOKIES.get(settings.AUTH_TOKEN_COOKIE_NAME)
        if token_key:
            try:
                return self.authenticate_credentials(token_key)
            except Exception:
                # Cookie inválida/expirada: se intenta el header y, si no hay,
                # DRF responderá 401.
                pass
        return super().authenticate(request)
