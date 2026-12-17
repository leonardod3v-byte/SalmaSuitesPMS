from django.db import IntegrityError, transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from .caja import adquirir_lock_caja, calcular_totales_pagos, normalizar_fecha
from .models import ActividadLog, CierreCaja

def registrar_actividad(tipo, descripcion, usuario, id_referencia=''):
    ActividadLog.objects.create(
        tipo=tipo,
        descripcion=descripcion,
        id_usuario=usuario,
        id_referencia=id_referencia
    )

def listar_actividades(limit=20):
    return ActividadLog.objects.select_related('id_usuario').order_by('-fecha_hora')[:limit]

@transaction.atomic
def realizar_cierre_caja(fecha, usuario):
    """
    Calcula los totales de pagos del día y crea un registro de cierre.

    El cálculo y la creación viven dentro de la misma transacción y después
    del advisory lock por fecha, de modo que un pago concurrente no puede
    quedar fuera de los totales ni colarse en una caja ya cerrada (NH-2).
    """
    fecha = normalizar_fecha(fecha)

    if fecha > timezone.localdate():
        raise ValidationError('No se puede cerrar la caja de una fecha futura.')

    adquirir_lock_caja(fecha)

    if CierreCaja.objects.filter(fecha=fecha).exists():
        raise ValidationError('El cierre de caja para esta fecha ya fue realizado.')

    totales = calcular_totales_pagos(fecha)
    total_efectivo = totales['total_efectivo']
    total_tarjeta = totales['total_tarjeta']
    total_pago_movil = totales['total_pago_movil']
    total_general = totales['total_general']

    try:
        cierre = CierreCaja.objects.create(
            fecha=fecha,
            total_efectivo=total_efectivo,
            total_tarjeta=total_tarjeta,
            total_pago_movil=total_pago_movil,
            total_general=total_general,
            id_usuario=usuario
        )
    except IntegrityError:
        # Otra transacción ganó el cierre entre el EXISTS y el INSERT.
        raise ValidationError('El cierre de caja para esta fecha ya fue realizado.')

    registrar_actividad('Cierre de caja', f'Cierre de caja del {fecha}', usuario, f'Cierre-{cierre.id}')
    return cierre

@transaction.atomic
def reabrir_cierre_caja(fecha, usuario, motivo):
    """Reabre la caja de una fecha eliminando su cierre vigente (NH-2).

    El motivo es obligatorio y la operación se serializa con el mismo lock
    transaccional que usan pagos y cierres. Se conserva la auditoría en
    ``ActividadLog`` con los totales que tenía el cierre revertido.
    """
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('El motivo de reapertura es obligatorio.')

    fecha = normalizar_fecha(fecha)
    adquirir_lock_caja(fecha)

    try:
        cierre = CierreCaja.objects.select_for_update().get(fecha=fecha)
    except CierreCaja.DoesNotExist:
        raise ValidationError('No hay un cierre de caja para la fecha indicada.')

    cierre_id = cierre.id
    totales_revertidos = {
        'total_efectivo': cierre.total_efectivo,
        'total_tarjeta': cierre.total_tarjeta,
        'total_pago_movil': cierre.total_pago_movil,
        'total_general': cierre.total_general,
    }
    cierre.delete()

    registrar_actividad(
        'Reapertura de caja',
        (
            f'Reapertura de caja del {fecha}: {motivo}. '
            f'Cierre revertido (Efectivo ${totales_revertidos["total_efectivo"]}, '
            f'Tarjeta ${totales_revertidos["total_tarjeta"]}, '
            f'Pago Móvil ${totales_revertidos["total_pago_movil"]}, '
            f'Total ${totales_revertidos["total_general"]}).'
        ),
        usuario,
        f'Cierre-{cierre_id}',
    )
    return {
        'fecha': fecha,
        'cierre_id': cierre_id,
        'motivo': motivo,
        'reabierto': True,
        'totales_revertidos': totales_revertidos,
    }


def listar_cierres():
    return CierreCaja.objects.select_related('id_usuario').order_by('-fecha')
