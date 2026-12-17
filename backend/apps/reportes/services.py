from datetime import date, timedelta
from decimal import Decimal
from django.db.models import Sum, Q
from django.db.models.functions import TruncDate
from apps.reservaciones.models import Pago, Reservacion
from apps.bitacora.models import CierreCaja

def obtener_detalle_diario(fecha: date):
    # Una sola consulta: se recorren los pagos una vez y se acumulan los
    # totales en Python en lugar de reagregar sobre el queryset.
    pagos = (
        Pago.objects.filter(fecha_hora__date=fecha)
        .select_related('id_reservacion__id_huesped_titular')
        .order_by('fecha_hora')
    )

    total_efectivo = Decimal('0.00')
    total_tarjeta = Decimal('0.00')
    total_pago_movil = Decimal('0.00')

    detalle = []
    for pago in pagos:
        if pago.metodo_pago == 'Efectivo':
            total_efectivo += pago.monto
        elif pago.metodo_pago == 'Tarjeta':
            total_tarjeta += pago.monto
        elif pago.metodo_pago == 'PagoMovil':
            total_pago_movil += pago.monto

        detalle.append({
            'hora': pago.fecha_hora.time(),
            'reserva_id': pago.id_reservacion_id,
            'huesped': str(pago.id_reservacion.id_huesped_titular),
            'metodo_pago': pago.metodo_pago,
            'numero_referencia': pago.numero_referencia or '',
            'monto': pago.monto,
        })

    total_general = total_efectivo + total_tarjeta + total_pago_movil

    cerrado = CierreCaja.objects.filter(fecha=fecha).exists()

    return {
        'total_general': total_general,
        'total_efectivo': total_efectivo,
        'total_tarjeta': total_tarjeta,
        'total_pago_movil': total_pago_movil,
        'cantidad_transacciones': len(detalle),
        'cerrado': cerrado,
        'detalle': detalle,
    }


def obtener_ingresos_por_periodo(inicio: date, fin: date, metodo=None):
    """
    Retorna lista de { fecha, total, efectivo, tarjeta, pago_movil } agrupado por día.

    Se resuelve en una sola consulta agregada (TruncDate + Sum con filtros)
    y los días sin pagos se rellenan en Python.
    """
    qs = Pago.objects.filter(fecha_hora__date__gte=inicio, fecha_hora__date__lte=fin)
    if metodo:
        qs = qs.filter(metodo_pago=metodo)

    por_dia = {
        fila['dia']: fila
        for fila in (
            qs.annotate(dia=TruncDate('fecha_hora'))
            .values('dia')
            .annotate(
                efectivo=Sum('monto', filter=Q(metodo_pago='Efectivo')),
                tarjeta=Sum('monto', filter=Q(metodo_pago='Tarjeta')),
                pago_movil=Sum('monto', filter=Q(metodo_pago='PagoMovil')),
            )
        )
    }

    resultados = []
    dias = (fin - inicio).days
    for i in range(dias + 1):
        dia = inicio + timedelta(days=i)
        fila = por_dia.get(dia, {})
        total_efectivo = fila.get('efectivo') or Decimal('0.00')
        total_tarjeta = fila.get('tarjeta') or Decimal('0.00')
        total_pago_movil = fila.get('pago_movil') or Decimal('0.00')
        total = total_efectivo + total_tarjeta + total_pago_movil

        resultados.append({
            'fecha': dia,
            'total': total,
            'efectivo': total_efectivo,
            'tarjeta': total_tarjeta,
            'pago_movil': total_pago_movil,
        })
    return resultados


def obtener_estado_cuenta_empresas(solo_con_saldo=True, id_empresa=None):
    """Agrupa reservas y saldos pendientes por empresa (1.2.6).

    Una sola consulta con ``select_related``; la agregación se hace en Python
    para evitar N+1. Las reservas cuya empresa fue eliminada (``SET_NULL``) se
    agrupan por el snapshot nombre/RIF guardado en la reserva, y las que nunca
    tuvieron empresa quedan bajo ``Sin empresa``.
    """
    qs = (
        Reservacion.objects
        .select_related('id_empresa', 'id_huesped_titular')
        .order_by('fecha_entrada', 'id')
    )
    if solo_con_saldo:
        qs = qs.filter(saldo_pendiente__gt=0)
    if id_empresa is not None:
        qs = qs.filter(id_empresa_id=id_empresa)

    grupos = {}
    totales = {
        'cantidad_reservas': 0,
        'monto_total_final': Decimal('0.00'),
        'monto_pagado': Decimal('0.00'),
        'saldo_pendiente': Decimal('0.00'),
    }

    for reserva in qs:
        empresa = reserva.id_empresa
        if empresa is not None:
            clave = ('empresa', empresa.id)
            id_empresa_grupo = empresa.id
            nombre = empresa.nombre
            rif = empresa.rif or ''
        else:
            nombre_snapshot = reserva.empresa_nombre_snapshot or ''
            rif_snapshot = reserva.empresa_rif_snapshot or ''
            if nombre_snapshot or rif_snapshot:
                clave = ('snapshot', nombre_snapshot, rif_snapshot)
                nombre = nombre_snapshot or '(Empresa eliminada)'
                rif = rif_snapshot
            else:
                clave = ('sin_empresa',)
                nombre = 'Sin empresa'
                rif = ''
            id_empresa_grupo = None

        grupo = grupos.get(clave)
        if grupo is None:
            grupo = {
                'id_empresa': id_empresa_grupo,
                'nombre': nombre,
                'rif': rif,
                'cantidad_reservas': 0,
                'monto_total_final': Decimal('0.00'),
                'monto_pagado': Decimal('0.00'),
                'saldo_pendiente': Decimal('0.00'),
                'reservas': [],
            }
            grupos[clave] = grupo

        total_final = reserva.monto_total_final or Decimal('0.00')
        pagado = reserva.monto_pagado or Decimal('0.00')
        saldo = reserva.saldo_pendiente or Decimal('0.00')
        titular = reserva.id_huesped_titular
        nombre_huesped = (
            f'{titular.nombres} {titular.apellidos}'.strip()
            if titular is not None else ''
        )

        grupo['cantidad_reservas'] += 1
        grupo['monto_total_final'] += total_final
        grupo['monto_pagado'] += pagado
        grupo['saldo_pendiente'] += saldo
        grupo['reservas'].append({
            'id': reserva.id,
            'estado': reserva.estado,
            'modalidad_pago': reserva.modalidad_pago,
            'fecha_entrada': reserva.fecha_entrada,
            'fecha_salida': reserva.fecha_salida,
            'huesped': nombre_huesped,
            'monto_total_final': total_final,
            'monto_pagado': pagado,
            'saldo_pendiente': saldo,
        })

        totales['cantidad_reservas'] += 1
        totales['monto_total_final'] += total_final
        totales['monto_pagado'] += pagado
        totales['saldo_pendiente'] += saldo

    empresas = sorted(
        grupos.values(),
        key=lambda g: (g['id_empresa'] is None, (g['nombre'] or '').lower()),
    )
    return {
        'totales': totales,
        'empresas': empresas,
    }
