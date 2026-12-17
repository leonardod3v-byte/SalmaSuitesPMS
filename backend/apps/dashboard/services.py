from django.core.cache import cache
from datetime import date, timedelta
from decimal import Decimal
from django.db.models import Sum, Count, Q
from django.utils import timezone

from apps.cache_utils import (
    KEY_DASHBOARD_KPIS,
    KEY_DASHBOARD_OCUPACION_SEMANAL,
    KEY_DASHBOARD_PROXIMOS_CHECKOUTS,
    TTL_DASHBOARD,
)
from apps.habitaciones.models import Habitacion
from apps.reservaciones.models import Reservacion
from apps.reservaciones.models import Pago
from apps.huespedes.models import Huesped
from apps.inventario.services import productos_bajos


def _resumen_habitaciones():
    """Totales de habitaciones en una sola consulta agregada."""
    return Habitacion.objects.aggregate(
        total=Count('id'),
        mantenimiento_obra=Count('id', filter=Q(estado__in=['Mantenimiento', 'Obra'])),
        ocupadas=Count('id', filter=Q(estado='Ocupada')),
    )


def _calcular_kpis(hoy: date):
    resumen = _resumen_habitaciones()
    total_habitaciones = resumen['total'] or 0
    en_mantenimiento_obra = resumen['mantenimiento_obra'] or 0
    disponibles = total_habitaciones - en_mantenimiento_obra
    ocupadas = resumen['ocupadas'] or 0
    ocupacion_pct = round((ocupadas / disponibles) * 100, 1) if disponibles > 0 else 0

    # Check-in hoy
    checkins_hoy = Reservacion.objects.filter(fecha_checkin_real__date=hoy, estado='EnCurso').count()

    # Flujo de caja hoy: un solo aggregate con sumas filtradas por método.
    flujo = Pago.objects.filter(fecha_hora__date=hoy).aggregate(
        efectivo=Sum('monto', filter=Q(metodo_pago='Efectivo')),
        tarjeta=Sum('monto', filter=Q(metodo_pago='Tarjeta')),
        pago_movil=Sum('monto', filter=Q(metodo_pago='PagoMovil')),
    )
    total_efectivo = flujo['efectivo'] or Decimal('0.00')
    total_tarjeta = flujo['tarjeta'] or Decimal('0.00')
    total_pago_movil = flujo['pago_movil'] or Decimal('0.00')
    flujo_total = total_efectivo + total_tarjeta + total_pago_movil

    # Titulares y acompañantes alojados en una sola consulta (distinct).
    total_vip = Huesped.objects.filter(
        Q(reservaciones_titular__estado='EnCurso')
        | Q(
            reservacionhuespedes__id_reservacion__estado='EnCurso',
            reservacionhuespedes__rol='Acompañante',
        ),
        categoria='VIP',
    ).distinct().count()

    try:
        productos_bajos_count = productos_bajos()
    except Exception:
        productos_bajos_count = 0

    return {
        'ocupacion': {
            'porcentaje': ocupacion_pct,
            'ocupadas': ocupadas,
            'disponibles': disponibles,
            'total': total_habitaciones,
            'mantenimiento_obra': en_mantenimiento_obra,
        },
        'checkins_hoy': checkins_hoy,
        'flujo_caja': {
            'total': str(flujo_total),
            'efectivo': str(total_efectivo),
            'tarjeta': str(total_tarjeta),
            'pago_movil': str(total_pago_movil),
        },
        'vip_alojados': total_vip,
        'productos_bajos': productos_bajos_count,
    }


def obtener_kpis():
    hoy = timezone.localdate()
    cache_key = KEY_DASHBOARD_KPIS.format(fecha=hoy.isoformat())
    data = cache.get(cache_key)
    if data is None:
        data = _calcular_kpis(hoy)
        cache.set(cache_key, data, TTL_DASHBOARD)
    return data


def _calcular_ocupacion_semanal(hoy: date, lunes: date, domingo: date):
    resumen = _resumen_habitaciones()
    total_habitaciones = resumen['total'] or 0
    en_mantenimiento_obra = resumen['mantenimiento_obra'] or 0
    disponibles_base = total_habitaciones - en_mantenimiento_obra

    # Una sola consulta para todo el rango: se calcula la ocupación de cada
    # día en Python en lugar de lanzar 7 consultas con joins.
    reservas = list(
        Reservacion.objects.filter(
            fecha_entrada__lte=domingo,
            fecha_salida__gte=lunes + timedelta(days=1),
        ).values_list('id_habitacion_id', 'fecha_entrada', 'fecha_salida', 'estado')
    )

    resultados = []
    for i in range(7):
        dia = lunes + timedelta(days=i)
        estados_validos = (
            {'EnCurso', 'Finalizada', 'Confirmada'} if dia <= hoy else {'Confirmada'}
        )
        ocupadas = len({
            habitacion_id
            for habitacion_id, entrada, salida, estado in reservas
            if estado in estados_validos
            and entrada <= dia
            and salida >= dia + timedelta(days=1)
        })

        pct = round((ocupadas / disponibles_base) * 100, 1) if disponibles_base > 0 else 0
        resultados.append({
            'dia': dia.strftime('%A'),
            'fecha': dia.isoformat(),
            'ocupadas': ocupadas,
            'disponibles': disponibles_base,
            'porcentaje': pct,
        })

    promedio = round(sum(r['porcentaje'] for r in resultados) / 7, 1)
    return {'semana': lunes.isoformat(), 'dias': resultados, 'promedio': promedio}


def obtener_ocupacion_semanal():
    hoy = timezone.localdate()
    lunes = hoy - timedelta(days=hoy.weekday())
    domingo = lunes + timedelta(days=6)

    cache_key = KEY_DASHBOARD_OCUPACION_SEMANAL.format(semana=lunes.isoformat())
    data = cache.get(cache_key)
    if data is None:
        data = _calcular_ocupacion_semanal(hoy, lunes, domingo)
        cache.set(cache_key, data, TTL_DASHBOARD)
    return data


def proximos_checkouts():
    hoy = timezone.localdate()
    cache_key = KEY_DASHBOARD_PROXIMOS_CHECKOUTS.format(fecha=hoy.isoformat())
    data = cache.get(cache_key)
    if data is not None:
        return data

    reservas = Reservacion.objects.filter(
        estado='EnCurso',
        fecha_salida=hoy
    ).select_related('id_huesped_titular', 'id_habitacion')
    data = []
    for r in reservas:
        data.append({
            'id': r.id,
            'huesped': str(r.id_huesped_titular),
            'habitacion': r.id_habitacion.numero,
            'fecha_salida': str(r.fecha_salida),
        })
    resultado = {'total': len(data), 'reservas': data}
    cache.set(cache_key, resultado, TTL_DASHBOARD)
    return resultado
