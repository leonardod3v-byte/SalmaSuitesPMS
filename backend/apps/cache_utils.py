"""Claves y utilidades de caché para catálogos y dashboard.

Versión local/demo: usa el backend ``CACHES`` de Django (LocMemCache) ya
configurado en ``config/settings.py``. No requiere Redis ni servicios externos.

Nota: LocMemCache es por proceso. Sirve para desarrollo y despliegues de un
solo worker; con varios workers cada uno mantiene su propia copia hasta que
expira el TTL.
"""

from django.core.cache import cache

from apps.habitaciones.models import Habitacion

TTL_CATALOGOS = 300
TTL_DASHBOARD = 45

KEY_OCUPACIONES = 'catalogo:ocupaciones'
KEY_HABITACIONES = 'catalogo:habitaciones:{estado}'
KEY_HABITACIONES_DISPONIBLES = 'catalogo:habitaciones:disponibles'

KEY_DASHBOARD_KPIS = 'dashboard:kpis:{fecha}'
KEY_DASHBOARD_OCUPACION_SEMANAL = 'dashboard:ocupacion_semanal:{semana}'


def invalidar_catalogo_ocupaciones():
    cache.delete(KEY_OCUPACIONES)


def invalidar_catalogo_habitaciones():
    """Invalida el listado completo, el filtrado por estado y el de disponibles."""
    cache.delete(KEY_HABITACIONES.format(estado='todas'))
    cache.delete(KEY_HABITACIONES_DISPONIBLES)
    for estado, _ in Habitacion.ESTADO:
        cache.delete(KEY_HABITACIONES.format(estado=estado))
