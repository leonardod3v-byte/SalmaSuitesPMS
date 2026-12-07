from datetime import date, timedelta
from decimal import Decimal
from django.db.models import Sum, Q
from django.db.models.functions import TruncDate
from apps.reservaciones.models import Pago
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
