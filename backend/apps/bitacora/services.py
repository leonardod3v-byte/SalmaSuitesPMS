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

def listar_cierres():
    return CierreCaja.objects.select_related('id_usuario').order_by('-fecha')
