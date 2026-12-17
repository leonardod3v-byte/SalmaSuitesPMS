import os
import secrets
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(nombre: str, default: bool = False) -> bool:
    """Lee una variable de entorno booleana de forma tolerante."""
    valor = os.environ.get(nombre)
    if valor is None:
        return default
    return valor.strip().lower() in ('1', 'true', 'yes', 'on')


env_path = BASE_DIR / '.env'
if env_path.exists():
    with open(env_path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key, value)

# --- SEGURIDAD BASE (P0-2) ---
# Producción por defecto: DEBUG solo se activa explícitamente.
DEBUG = env_bool('DEBUG', False)

SECRET_KEY = os.environ.get('SECRET_KEY', '').strip()
if not SECRET_KEY:
    if DEBUG:
        # Clave efímera solo para desarrollo: las sesiones se invalidan al reiniciar.
        SECRET_KEY = secrets.token_urlsafe(50)
    else:
        raise ImproperlyConfigured(
            'SECRET_KEY es obligatoria cuando DEBUG=False. '
            'Defínela en el entorno (nunca en el repositorio).'
        )

# Además de exigirla, se rechazan los valores de ejemplo que suelen copiarse
# desde .env.example: en producción serían una clave de firma pública.
SECRET_KEY_PLACEHOLDERS = {
    'tu-clave-secreta-aqui-minimo-50-caracteres',
    'changeme',
    'change-me',
    'django-insecure-change-me',
}
if not DEBUG and SECRET_KEY.strip().lower() in SECRET_KEY_PLACEHOLDERS:
    raise ImproperlyConfigured(
        'SECRET_KEY parece un valor de ejemplo. Genera una clave única y privada '
        'para producción.'
    )

# Sin comodines: siempre una lista explícita de hosts.
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get('ALLOWED_HOSTS', '').split(',')
    if host.strip()
]
if not ALLOWED_HOSTS:
    if DEBUG:
        ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
    else:
        raise ImproperlyConfigured(
            'ALLOWED_HOSTS debe estar definida explícitamente cuando DEBUG=False '
            '(por ejemplo: "salmasuites.onrender.com").'
        )

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Necesario para ExclusionConstraint (solapamiento de reservas, P0-4).
    'django.contrib.postgres',

    'rest_framework',
    'rest_framework.authtoken',
    'corsheaders',
    'anymail',

    'apps.usuarios',
    'apps.huespedes',
    'apps.habitaciones',
    'apps.reservaciones',
    'apps.inventario',
    'apps.dashboard',
    'apps.reportes',
    'apps.bitacora',
    'apps.configuracion',
    'apps.empresas',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.gzip.GZipMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    # CSRF explícito para peticiones autenticadas por cookie (P0-1).
    # Las vistas DRF son csrf_exempt, así que la validación vive en este middleware.
    'apps.usuarios.middleware.CookieAuthCSRFMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# --- BASE DE DATOS (P0-3) ---
# En producción DATABASE_URL es obligatoria: nunca caer a SQLite en silencio.
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
if DATABASE_URL:
    # Un SQLite en producción vive en disco efímero: se perderían los datos
    # en el siguiente despliegue, así que se rechaza explícitamente (P0-3).
    if not DEBUG and DATABASE_URL.lower().startswith(('sqlite:', 'sqlite3:')):
        raise ImproperlyConfigured(
            'DATABASE_URL no puede apuntar a SQLite cuando DEBUG=False. '
            'Usa PostgreSQL/Supabase para conservar los datos.'
        )
    DATABASES = {
        'default': dj_database_url.parse(DATABASE_URL, conn_max_age=600),
    }
elif DEBUG:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR.parent / 'database' / 'db.sqlite3',
        }
    }
else:
    raise ImproperlyConfigured(
        'DATABASE_URL es obligatoria cuando DEBUG=False. '
        'No se usa SQLite como respaldo en producción.'
    )

AUTH_USER_MODEL = 'usuarios.User'

LANGUAGE_CODE = 'es-ve'
TIME_ZONE = 'America/Caracas'
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = False

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
# El slash inicial es obligatorio: sin él, obj.imagen.url devuelve
# "media/..." y el frontend concatena mal la URL (P2-5).
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'apps.usuarios.authentication.CookieTokenAuthentication',
        'rest_framework.authentication.TokenAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'EXCEPTION_HANDLER': 'rest_framework.views.exception_handler',
}

# --- CONFIGURACIÓN DE CORS Y CSRF ---
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = os.environ.get(
    'CORS_ORIGINS',
    'https://salma-suites-pms.vercel.app,http://localhost:5173,http://localhost:4173,http://127.0.0.1:5173,http://127.0.0.1:4173'
).split(',')
CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
    # P0-6: clave de idempotencia para el POST de pagos.
    'idempotency-key',
]

CSRF_TRUSTED_ORIGINS = os.environ.get(
    'CSRF_ORIGINS',
    'https://salma-suites-pms.vercel.app,http://localhost:5173,http://localhost:4173,http://127.0.0.1:5173,http://127.0.0.1:4173'
).split(',')

# --- Cookies de autenticación y CSRF ---
# Producción (Vercel + Render) es cross-site: SameSite=None + Secure.
# En desarrollo (localhost con puertos distintos) SameSite=Lax y sin Secure
# permite usar la cookie sobre HTTP. Todo es configurable por entorno.
AUTH_COOKIE_SECURE = env_bool('AUTH_COOKIE_SECURE', not DEBUG)
AUTH_COOKIE_SAMESITE = os.environ.get(
    'AUTH_COOKIE_SAMESITE',
    'Lax' if DEBUG else 'None',
).strip() or ('Lax' if DEBUG else 'None')

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = AUTH_COOKIE_SAMESITE
SESSION_COOKIE_SECURE = AUTH_COOKIE_SECURE
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = AUTH_COOKIE_SAMESITE
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE

AUTH_TOKEN_COOKIE_NAME = 'auth_token'
AUTH_TOKEN_COOKIE_MAX_AGE = 60 * 60 * 24 * 7

# Reset de contraseña (P0-9): códigos/tokens en BD, no en LocMemCache.
PASSWORD_RESET_CODE_TTL_MINUTES = int(os.environ.get('PASSWORD_RESET_CODE_TTL_MINUTES', '15'))
PASSWORD_RESET_TOKEN_TTL_MINUTES = int(os.environ.get('PASSWORD_RESET_TOKEN_TTL_MINUTES', '10'))
PASSWORD_RESET_MAX_ATTEMPTS = int(os.environ.get('PASSWORD_RESET_MAX_ATTEMPTS', '5'))
# Ventana anti-abuso para solicitudes de código.
PASSWORD_RESET_REQUEST_WINDOW_MINUTES = int(
    os.environ.get('PASSWORD_RESET_REQUEST_WINDOW_MINUTES', '15')
)
PASSWORD_RESET_MAX_REQUESTS_PER_WINDOW = int(
    os.environ.get('PASSWORD_RESET_MAX_REQUESTS_PER_WINDOW', '5')
)
PASSWORD_RESET_MAX_TOKENS_PER_REQUEST = int(
    os.environ.get('PASSWORD_RESET_MAX_TOKENS_PER_REQUEST', '5')
)

EMAIL_BACKEND = "anymail.backends.mailjet.EmailBackend"
ANYMAIL = {
    "MAILJET_API_KEY": os.environ.get("MAILJET_API_KEY", ""),
    "MAILJET_SECRET_KEY": os.environ.get("MAILJET_SECRET_KEY", ""),
}
DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "SalmaSuitesPMS - Hotel Salma Suites VIP C.A <leonardonoa803@gmail.com>"
)
EMAIL_TIMEOUT = 10

REDIS_URL = os.environ.get('REDIS_URL', '').strip()
if REDIS_URL:
    # Producción / multi-worker: caché compartida entre procesos.
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
            'TIMEOUT': 300,
        }
    }
else:
    # Fallback funcional para desarrollo sin Redis (por proceso).
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'salmasuite-cache',
            'TIMEOUT': 300,
            'OPTIONS': {'MAX_ENTRIES': 5000},
        }
    }
