"""Reglas de dominio compartidas para la caja diaria.

Este módulo no depende de ``apps.reservaciones`` para evitar importaciones
circulares: sólo conoce el modelo ``CierreCaja``. El registro de pagos y el
cierre de caja lo usan como punto único de validación (NH-2).
"""

from datetime import date, datetime
from decimal import Decimal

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
    """Indica si la jornada indicada tiene un cierre de caja vigente.

    La reapertura elimina el registro de cierre dentro de una transacción con
    lock; desde ese momento la jornada vuelve a considerarse abierta y la
    validación de pagos es consistente sin banderas intermedias.
    """
    return CierreCaja.objects.filter(fecha=normalizar_fecha(fecha)).exists()


def calcular_totales_pagos(fecha=None) -> dict:
    """Totales del día por método de pago en **una sola consulta**.

    Se usa agregación condicional (``Sum(..., filter=Q(...))``) en lugar de
    tres ``aggregate()`` separados por método. Los valores devueltos son
    ``Decimal`` con dos decimales y ``total_general`` mantiene la suma exacta
    usada históricamente por el cierre de caja y su PDF.

    La importación de ``Pago`` es diferida para no crear un ciclo de imports:
    ``apps.reservaciones`` importa este módulo.
    """
    from django.db.models import Q, Sum

    from apps.reservaciones.models import Pago

    fecha = normalizar_fecha(fecha)
    totales = Pago.objects.filter(fecha_hora__date=fecha).aggregate(
        total_efectivo=Sum('monto', filter=Q(metodo_pago='Efectivo')),
        total_tarjeta=Sum('monto', filter=Q(metodo_pago='Tarjeta')),
        total_pago_movil=Sum('monto', filter=Q(metodo_pago='PagoMovil')),
    )

    cero = Decimal('0.00')
    total_efectivo = totales['total_efectivo'] or cero
    total_tarjeta = totales['total_tarjeta'] or cero
    total_pago_movil = totales['total_pago_movil'] or cero

    return {
        'total_efectivo': total_efectivo,
        'total_tarjeta': total_tarjeta,
        'total_pago_movil': total_pago_movil,
        'total_general': total_efectivo + total_tarjeta + total_pago_movil,
    }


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
