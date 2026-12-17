"""Claves y utilidades de caché para catálogos y dashboard.

El backend se configura en ``config/settings.py``: Redis si existe
``REDIS_URL`` (necesario para despliegues con varios workers) o
``LocMemCache`` como fallback funcional en desarrollo.

Nota: LocMemCache es por proceso. Sirve para desarrollo y despliegues de un
solo worker; con varios workers cada uno mantiene su propia copia hasta que
expira el TTL.
"""

from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from apps.habitaciones.models import Habitacion

TTL_CATALOGOS = 300
TTL_DASHBOARD = 45

KEY_OCUPACIONES = 'catalogo:ocupaciones'
KEY_HABITACIONES = 'catalogo:habitaciones:{estado}'
KEY_HABITACIONES_DISPONIBLES = 'catalogo:habitaciones:disponibles'

KEY_DASHBOARD_KPIS = 'dashboard:kpis:{fecha}'
KEY_DASHBOARD_OCUPACION_SEMANAL = 'dashboard:ocupacion_semanal:{semana}'
KEY_DASHBOARD_PROXIMOS_CHECKOUTS = 'dashboard:proximos_checkouts:{fecha}'


def invalidar_catalogo_ocupaciones():
    cache.delete(KEY_OCUPACIONES)


def invalidar_catalogo_habitaciones():
    """Invalida el listado completo, el filtrado por estado y el de disponibles."""
    cache.delete(KEY_HABITACIONES.format(estado='todas'))
    cache.delete(KEY_HABITACIONES_DISPONIBLES)
    for estado, _ in Habitacion.ESTADO:
        cache.delete(KEY_HABITACIONES.format(estado=estado))


def invalidar_dashboard(fecha=None):
    """Invalida KPIs y ocupación semanal del día/semana indicados.

    Si no se recibe fecha se usa la fecha local actual. Las mutaciones de
    reservas, pagos, consumos y habitaciones llaman a esta función para que
    el dashboard no muestre datos obsoletos hasta que expire el TTL.
    """
    fecha = fecha or timezone.localdate()
    lunes = fecha - timedelta(days=fecha.weekday())
    cache.delete(KEY_DASHBOARD_KPIS.format(fecha=fecha.isoformat()))
    cache.delete(
        KEY_DASHBOARD_OCUPACION_SEMANAL.format(semana=lunes.isoformat())
    )
    cache.delete(
        KEY_DASHBOARD_PROXIMOS_CHECKOUTS.format(fecha=fecha.isoformat())
    )
