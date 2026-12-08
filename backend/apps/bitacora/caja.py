"""Reglas de dominio compartidas para la caja diaria.

Este módulo no depende de ``apps.reservaciones`` para evitar importaciones
circulares: sólo conoce el modelo ``CierreCaja``. El registro de pagos y el
cierre de caja lo usan como punto único de validación (NH-2).
"""

from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from .models import CierreCaja


def normalizar_fecha(fecha=None) -> date:
    """Devuelve una ``date`` a partir de ``None``, ``date``, ``datetime`` o ISO."""
    if fecha is None:
        return timezone.localdate()
    if isinstance(fecha, datetime):
        if timezone.is_aware(fecha):
            return timezone.localtime(fecha).date()
        return fecha.date()
    if isinstance(fecha, date):
        return fecha
    try:
        return date.fromisoformat(str(fecha))
    except (TypeError, ValueError):
        raise ValidationError('Formato de fecha inválido. Use YYYY-MM-DD.')


def caja_cerrada(fecha=None) -> bool:
    """Indica si ya existe un cierre de caja para la fecha indicada."""
    return CierreCaja.objects.filter(fecha=normalizar_fecha(fecha)).exists()


def validar_caja_abierta(fecha=None):
    """Lanza ``ValidationError`` si la jornada ya fue cerrada.

    Se usa tanto al registrar un pago como al modificarlo o eliminarlo, de
    modo que la regla vive en la capa de modelos/servicios y no sólo en la
    vista.
    """
    fecha = normalizar_fecha(fecha)
    if CierreCaja.objects.filter(fecha=fecha).exists():
        raise ValidationError(
            f'La caja del {fecha.strftime("%d/%m/%Y")} ya está cerrada. '
            'No se pueden registrar, modificar ni eliminar pagos de esa jornada.'
        )


def adquirir_lock_caja(fecha=None):
    """Serializa pagos y cierres de la misma fecha dentro de la transacción.

    En PostgreSQL se usa un advisory lock transaccional con una clave estable
    por fecha. En otras bases (por ejemplo SQLite en desarrollo/tests) es un
    no-op; allí la unicidad de ``CierreCaja.fecha`` sigue protegiendo el caso
    de dos cierres concurrentes.
    """
    if connection.vendor != 'postgresql':
        return

    fecha = normalizar_fecha(fecha)
    clave = f'caja:{fecha.isoformat()}'
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', [clave])
