from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from apps.bitacora.caja import adquirir_lock_caja, normalizar_fecha, validar_caja_abierta
from apps.bitacora.services import registrar_actividad
from apps.habitaciones.models import Habitacion
from apps.habitaciones.services import cambiar_estado as cambiar_estado_habitacion
from apps.huespedes.models import Huesped

from .models import Consumo, Pago, Reservacion, ReservacionHuespedes


def to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _to_decimal_validado(value, nombre_campo: str) -> Decimal:
    """Convierte a Decimal y transforma entradas inválidas en 400, no en 500."""
    try:
        return to_decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f'{nombre_campo} debe ser un número válido.')


IDEMPOTENCY_KEY_MAX_LENGTH = 64


def _normalizar_idempotency_key(idempotency_key):
    """Normaliza la clave del cliente. Vacía equivale a no usar idempotencia."""
    if idempotency_key is None:
        return None
    clave = str(idempotency_key).strip()
    if not clave:
        return None
    if len(clave) > IDEMPOTENCY_KEY_MAX_LENGTH:
        raise ValidationError(
            f'Idempotency-Key no puede superar {IDEMPOTENCY_KEY_MAX_LENGTH} caracteres.'
        )
    return clave


def _buscar_pago_idempotente(reservacion_id, idempotency_key):
    if not idempotency_key:
        return None
    return Pago.objects.filter(
        id_reservacion_id=reservacion_id,
        idempotency_key=idempotency_key,
    ).first()


def _buscar_reservacion_idempotente(idempotency_key):
    if not idempotency_key:
        return None
    return (
        Reservacion.objects
        .select_related('id_empresa', 'id_habitacion', 'id_huesped_titular__ocupacion')
        .filter(idempotency_key=idempotency_key)
        .first()
    )


def _fecha_iso(valor):
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    return str(valor)


def _hash_payload_reservacion(
    id_huesped_titular,
    id_habitacion,
    id_empresa,
    fecha_entrada,
    fecha_salida,
    modalidad_pago,
    requiere_factura,
    acompanantes,
    metodo_pago_inicial,
    numero_referencia_inicial,
    monto_abonado,
):
    """Hash canónico del alta para validar reintentos con la misma clave."""
    if id_empresa in ('', None):
        empresa_val = None
    else:
        try:
            empresa_val = int(id_empresa)
        except (TypeError, ValueError):
            empresa_val = str(id_empresa)

    try:
        acompanantes_val = sorted({int(a) for a in (acompanantes or [])})
    except (TypeError, ValueError):
        acompanantes_val = sorted(str(a) for a in (acompanantes or []))

    payload = {
        'titular': str(id_huesped_titular),
        'habitacion': str(id_habitacion),
        'empresa': empresa_val,
        'fecha_entrada': _fecha_iso(fecha_entrada),
        'fecha_salida': _fecha_iso(fecha_salida),
        'modalidad_pago': modalidad_pago,
        'requiere_factura': bool(requiere_factura),
        'acompanantes': acompanantes_val,
        'metodo_pago_inicial': metodo_pago_inicial or None,
        'numero_referencia_inicial': numero_referencia_inicial or '',
        'monto_abonado': str(monto_abonado.quantize(Decimal('0.01'))),
    }
    bruto = json.dumps(payload, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(bruto.encode('utf-8')).hexdigest()


def _replay_reservacion(reserva, payload_hash):
    if reserva.idempotency_payload_hash != payload_hash:
        raise ValidationError(
            'La clave de idempotencia ya fue utilizada con una reservación diferente.'
        )
    reserva.idempotent_replay = True
    return reserva


def _replay_pago(pago, monto, metodo_pago, numero_referencia):
    """Valida que el reintento sea idéntico y marca el pago como replay.

    Un reintento con la misma clave pero distinto payload es un error del
    cliente: no debe devolverse el pago anterior como si fuera el mismo.
    """
    if (
        pago.monto != monto
        or pago.metodo_pago != metodo_pago
        or (pago.numero_referencia or '') != (numero_referencia or '')
    ):
        raise ValidationError(
            'La clave de idempotencia ya fue utilizada con un pago diferente.'
        )
    pago.idempotent_replay = True
    return pago


def _fecha_local(valor=None):
    """Convierte ``date``/``datetime`` a la fecha local del hotel."""
    if valor is None:
        return timezone.localdate()
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            return timezone.localtime(valor).date()
        return valor.date()
    return valor


def _noches_disfrutadas(reserva, ahora=None) -> int:
    """Noches efectivamente usadas desde el check-in, acotadas a la reserva.

    Para una reserva ``Confirmada`` no hay check-in y devuelve 0: la estancia
    completa es reembolsable. En ``EnCurso`` se cobran las noches transcurridas
    desde la fecha real de check-in, sin superar ``numero_noches``.
    """
    if not reserva.fecha_checkin_real:
        return 0

    inicio = _fecha_local(reserva.fecha_checkin_real)
    hoy = _fecha_local(ahora)
    noches = max(0, (hoy - inicio).days)
    return min(noches, reserva.numero_noches or 0)


def calcular_resumen_cancelacion(reserva, ahora=None) -> dict:
    """Calcula cargos, reembolso y saldo de una cancelación sin mutar nada.

    Regla P0-8 (conservadora y explícita):

    - Se cobran los **consumos ya servidos** (no son reembolsables).
    - En ``EnCurso`` también se cobran las **noches disfrutadas** desde el
      check-in real (la noche en curso se cuenta al día siguiente).
    - ``reembolso = max(0, pagado - cargos)``.
    - ``saldo = max(0, cargos - pagado)``.

    El reembolso es un dato de la reserva, no un movimiento de caja: no crea
    ni altera ``Pago`` y por tanto no descuadra ``calcular_totales_pagos``
    (NH-2). Si el hotel decide devolver el dinero, esa salida debe registrarse
    por el canal de caja correspondiente.
    """
    noches = _noches_disfrutadas(reserva, ahora)

    precio = reserva.precio_noche_aplicado or Decimal('0.00')
    if precio <= 0:
        precio = reserva.id_habitacion.precio_por_noche

    cargo_habitacion = (precio * noches).quantize(Decimal('0.01'))
    total_consumos = (reserva.monto_total_consumos or Decimal('0.00')).quantize(
        Decimal('0.01')
    )
    cargos_efectivos = cargo_habitacion + total_consumos
    monto_pagado = (reserva.monto_pagado or Decimal('0.00')).quantize(Decimal('0.01'))

    monto_reembolso = max(Decimal('0.00'), monto_pagado - cargos_efectivos)
    saldo_pendiente = max(Decimal('0.00'), cargos_efectivos - monto_pagado)

    return {
        'noches_disfrutadas': noches,
        'cargo_habitacion': cargo_habitacion,
        'total_consumos': total_consumos,
        'cargos_efectivos': cargos_efectivos,
        'monto_pagado': monto_pagado,
        'monto_reembolso': monto_reembolso,
        'saldo_pendiente': saldo_pendiente,
    }


def _bloquear_habitacion(habitacion_id) -> Habitacion:
    """Relee la habitación bajo lock; base de la exclusión de solapamientos."""
    try:
        return Habitacion.objects.select_for_update().get(pk=habitacion_id)
    except Habitacion.DoesNotExist:
        raise ValidationError('Habitación no encontrada.')


def registrar_pago(
    reservacion,
    monto,
    metodo_pago,
    numero_referencia='',
    usuario=None,
    fecha=None,
    idempotency_key=None,
):
    """Crea un pago validando que la jornada no esté cerrada (NH-2).

    ``reservacion`` puede ser una instancia o un id. El advisory lock por
    fecha se toma dentro de la transacción para serializar este pago con un
    cierre de caja concurrente.

    Si llega ``idempotency_key``, un reintento idéntico devuelve el pago ya
    existente (P0-6) sin crear otro ni volver a tocar la caja. La comprobación
    ocurre bajo el lock de caja, de modo que dos reintentos concurrentes no
    pueden crear dos pagos.
    """
    monto = to_decimal(monto)
    if monto <= Decimal('0.00'):
        raise ValidationError('El monto debe ser mayor a 0.')

    fecha = normalizar_fecha(fecha)
    reservacion_id = getattr(reservacion, 'pk', reservacion)
    idempotency_key = _normalizar_idempotency_key(idempotency_key)

    with transaction.atomic():
        adquirir_lock_caja(fecha)

        existente = _buscar_pago_idempotente(reservacion_id, idempotency_key)
        if existente is not None:
            return _replay_pago(existente, monto, metodo_pago, numero_referencia)

        validar_caja_abierta(fecha)
        try:
            # Savepoint: un choque contra la restricción única de idempotencia
            # no debe romper la transacción externa; se resuelve releyendo.
            with transaction.atomic():
                return Pago.objects.create(
                    id_reservacion_id=reservacion_id,
                    monto=monto,
                    metodo_pago=metodo_pago,
                    numero_referencia=numero_referencia,
                    id_usuario=usuario,
                    idempotency_key=idempotency_key,
                )
        except IntegrityError:
            existente = _buscar_pago_idempotente(reservacion_id, idempotency_key)
            if existente is None:
                raise
            return _replay_pago(existente, monto, metodo_pago, numero_referencia)


def _calcular_totales(reservacion, calcular_consumos=False):
    reservacion.numero_noches = (reservacion.fecha_salida - reservacion.fecha_entrada).days

    # Usar precio snapshot (congelado al crear la reserva) en lugar de precio actual
    precio_a_usar = (
        reservacion.precio_noche_aplicado
        if reservacion.precio_noche_aplicado > 0
        else reservacion.id_habitacion.precio_por_noche
    )

    reservacion.total_habitacion = reservacion.numero_noches * precio_a_usar

    if calcular_consumos and reservacion.pk:
        reservacion.monto_total_consumos = (
            reservacion.consumos.aggregate(s=models.Sum('total'))['s'] or Decimal('0.00')
        )
    else:
        reservacion.monto_total_consumos = Decimal('0.00')

    reservacion.monto_total_final = reservacion.total_habitacion + reservacion.monto_total_consumos
    saldo = reservacion.monto_total_final - reservacion.monto_pagado
    reservacion.saldo_pendiente = max(Decimal('0.00'), saldo)


def _validar_solapamiento(habitacion_id, fecha_entrada, fecha_salida, excluir_reserva=None):
    """Valida solapamiento de fechas.

    La habitación se bloquea con ``select_for_update`` en
    ``crear_reservacion``: todas las altas de la misma habitación pasan por
    ese lock, por lo que la consulta de solapamiento no necesita bloquear
    además las reservas (evita un posible deadlock con check-in/check-out,
    que bloquean reserva → habitación).
    """
    qs = Reservacion.objects.filter(
        id_habitacion_id=habitacion_id,
        estado__in=['Confirmada', 'EnCurso'],
        fecha_entrada__lt=fecha_salida,
        fecha_salida__gt=fecha_entrada,
    )
    if excluir_reserva:
        qs = qs.exclude(pk=excluir_reserva.pk)
    return not qs.exists()


def _validar_limite_credito(huesped, nuevo_total):
    """Valida el crédito del huésped incluyendo reservas activas y por cobrar.

    Política: ``limite_credito is None`` significa "sin límite configurado";
    ``0`` significa que no se autoriza crédito nuevo. Se suman las reservas a
    crédito no canceladas (Confirmada, EnCurso y Finalizada con saldo).
    """
    if huesped.limite_credito is None:
        return

    pendiente = (
        Reservacion.objects.filter(
            id_huesped_titular=huesped,
            modalidad_pago='Crédito',
            estado__in=['Confirmada', 'EnCurso', 'Finalizada'],
            saldo_pendiente__gt=0,
        ).aggregate(total=models.Sum('saldo_pendiente'))['total']
        or Decimal('0.00')
    )
    if pendiente + nuevo_total > huesped.limite_credito:
        raise ValidationError('Supera el límite de crédito autorizado.')


@transaction.atomic
def crear_reservacion(
    id_huesped_titular,
    id_habitacion,
    id_empresa,
    fecha_entrada,
    fecha_salida,
    modalidad_pago,
    requiere_factura=False,
    acompanantes=None,
    metodo_pago_inicial=None,
    numero_referencia_inicial='',
    monto_abonado=Decimal('0.00'),
    usuario=None,
    idempotency_key=None,
):
    monto_abonado = _to_decimal_validado(monto_abonado or 0, 'El monto abonado')
    if monto_abonado < 0:
        raise ValidationError('El monto abonado no puede ser negativo.')

    if modalidad_pago in ('Contado', 'Abono') and not metodo_pago_inicial:
        raise ValidationError('Debe indicar el método de pago inicial.')
    if modalidad_pago == 'Crédito':
        monto_abonado = Decimal('0.00')
        metodo_pago_inicial = None
    elif modalidad_pago == 'Contado':
        # En contado el pago es por el total; el abono no aplica.
        monto_abonado = Decimal('0.00')

    idempotency_key = _normalizar_idempotency_key(idempotency_key)
    payload_hash = _hash_payload_reservacion(
        id_huesped_titular=id_huesped_titular,
        id_habitacion=id_habitacion,
        id_empresa=id_empresa,
        fecha_entrada=fecha_entrada,
        fecha_salida=fecha_salida,
        modalidad_pago=modalidad_pago,
        requiere_factura=requiere_factura,
        acompanantes=acompanantes,
        metodo_pago_inicial=metodo_pago_inicial,
        numero_referencia_inicial=numero_referencia_inicial,
        monto_abonado=monto_abonado,
    )
    existente = _buscar_reservacion_idempotente(idempotency_key)
    if existente is not None:
        return _replay_reservacion(existente, payload_hash)

    try:
        titular = Huesped.objects.select_related('ocupacion').get(pk=id_huesped_titular)
    except Huesped.DoesNotExist:
        raise ValidationError('Huésped titular no encontrado.')
    from apps.huespedes.services import validar_disponibilidad_huesped

    if not validar_disponibilidad_huesped(titular.id):
        raise ValidationError('El huésped ya posee una estancia activa.')

    # Normalizar y deduplicar acompañantes (la tabla intermedia tiene
    # unique_together y un duplicado provocaría un 500).
    acompanantes_normalizados = []
    for acomp_id in acompanantes or []:
        try:
            acomp_id = int(acomp_id)
        except (TypeError, ValueError):
            raise ValidationError('Los acompañantes deben enviarse por id.')
        if acomp_id == titular.id:
            raise ValidationError('Un acompañante no puede ser el titular.')
        if acomp_id not in acompanantes_normalizados:
            acompanantes_normalizados.append(acomp_id)

    for acomp_id in acompanantes_normalizados:
        if not validar_disponibilidad_huesped(acomp_id):
            raise ValidationError(
                f'El acompañante con id {acomp_id} ya posee una estancia activa.'
            )

    total_personas = 1 + len(acompanantes_normalizados)

    # Bloqueo pesimista sobre la habitación: serializa las altas concurrentes
    # de la misma habitación y evita el overbooking (P0-4).
    habitacion = _bloquear_habitacion(id_habitacion)
    # P1-7: la disponibilidad futura depende del solapamiento de fechas, no
    # del estado operativo actual (una habitación ocupada hoy puede reservarse
    # para la próxima semana).
    if habitacion.capacidad_maxima < total_personas:
        raise ValidationError('La habitación no tiene capacidad suficiente.')

    # Validar fechas
    if fecha_entrada >= fecha_salida:
        raise ValidationError('La fecha de salida debe ser posterior a la de entrada.')

    # Validar solapamiento bajo lock (revalidar con select_for_update)
    if not _validar_solapamiento(habitacion.id, fecha_entrada, fecha_salida):
        raise ValidationError('La habitación ya está reservada en esas fechas.')

    # Validar modalidad de pago
    if modalidad_pago == 'Crédito' and not titular.credito_autorizado:
        raise ValidationError('El huésped no tiene crédito autorizado.')

    empresa = None
    precio_snapshot = habitacion.precio_por_noche
    es_tarifa_empresa = False
    empresa_nombre_snapshot = ''
    empresa_rif_snapshot = ''

    # Normalizar '' -> None (P1-13); un formulario vacío no debe reventar.
    if id_empresa in ('', None):
        id_empresa = None
    if id_empresa is not None:
        from apps.empresas.models import Empresa

        try:
            empresa = Empresa.objects.get(pk=id_empresa, activo=True)
        except Empresa.DoesNotExist:
            raise ValidationError('La empresa seleccionada no existe o no está activa.')

        empresa_nombre_snapshot = empresa.nombre
        empresa_rif_snapshot = empresa.rif or ''

        if habitacion.precio_empresa is not None and habitacion.precio_empresa > 0:
            precio_snapshot = habitacion.precio_empresa
            es_tarifa_empresa = True

    # Crear reserva con snapshot de precio
    reserva = Reservacion(
        id_huesped_titular=titular,
        id_habitacion=habitacion,
        id_empresa=empresa,
        fecha_entrada=fecha_entrada,
        fecha_salida=fecha_salida,
        modalidad_pago=modalidad_pago,
        requiere_factura=requiere_factura,
        estado='Confirmada',
        precio_noche_aplicado=precio_snapshot,
        es_tarifa_empresa=es_tarifa_empresa,
        empresa_nombre_snapshot=empresa_nombre_snapshot,
        empresa_rif_snapshot=empresa_rif_snapshot,
        idempotency_key=idempotency_key,
        idempotency_payload_hash=payload_hash if idempotency_key else '',
    )

    _calcular_totales(reserva, calcular_consumos=False)
    if idempotency_key:
        try:
            with transaction.atomic():
                reserva.save()
        except IntegrityError:
            # Dos reintentos concurrentes con la misma clave: la restricción
            # única decide cuál insertó; el perdedor devuelve la reserva ganadora.
            existente = _buscar_reservacion_idempotente(idempotency_key)
            if existente is not None:
                return _replay_reservacion(existente, payload_hash)
            raise
    else:
        reserva.save()

    # Insertar titular en tabla intermedia
    ReservacionHuespedes.objects.create(
        id_reservacion=reserva,
        id_huesped=titular,
        rol='Titular',
    )
    # Insertar acompañantes (ya deduplicados). Una sola lectura para todos
    # (antes se hacía un get() por acompañante) y se reutilizan las instancias.
    acompanantes_obj = {
        h.pk: h
        for h in Huesped.objects.filter(pk__in=acompanantes_normalizados)
    }
    for acomp_id in acompanantes_normalizados:
        acomp = acompanantes_obj.get(acomp_id)
        if acomp is None:
            # Mismo resultado que el get() anterior si el id no existe.
            raise Huesped.DoesNotExist(
                f'Huesped matching query does not exist (pk={acomp_id}).'
            )
        ReservacionHuespedes.objects.create(
            id_reservacion=reserva,
            id_huesped=acomp,
            rol='Acompañante',
        )

    # P1-3: el abono nunca puede superar el total de la reserva.
    if modalidad_pago == 'Abono' and monto_abonado > reserva.total_habitacion:
        raise ValidationError(
            'El monto abonado no puede superar el total de la reservación.'
        )

    # Manejar pago inicial
    if modalidad_pago == 'Contado':
        if reserva.total_habitacion > 0:
            registrar_pago(
                reserva,
                reserva.total_habitacion,
                metodo_pago_inicial,
                numero_referencia_inicial,
                usuario,
                idempotency_key=idempotency_key,
            )
        reserva.monto_pagado = reserva.total_habitacion
        reserva.saldo_pendiente = Decimal('0.00')
        reserva.metodo_pago_inicial = metodo_pago_inicial
        reserva.numero_referencia_inicial = numero_referencia_inicial
    elif modalidad_pago == 'Abono':
        if monto_abonado > 0:
            registrar_pago(
                reserva,
                monto_abonado,
                metodo_pago_inicial,
                numero_referencia_inicial,
                usuario,
                idempotency_key=idempotency_key,
            )
            reserva.monto_pagado = monto_abonado
        else:
            reserva.monto_pagado = Decimal('0.00')
        reserva.saldo_pendiente = max(
            Decimal('0.00'), reserva.total_habitacion - reserva.monto_pagado
        )
        reserva.metodo_pago_inicial = metodo_pago_inicial
        reserva.numero_referencia_inicial = numero_referencia_inicial
    elif modalidad_pago == 'Crédito':
        _validar_limite_credito(titular, reserva.total_habitacion)
        reserva.monto_pagado = Decimal('0.00')
        reserva.saldo_pendiente = reserva.total_habitacion

    reserva.save(update_fields=[
        'monto_pagado', 'saldo_pendiente',
        'metodo_pago_inicial', 'numero_referencia_inicial',
    ])
    registrar_actividad(
        'Creación Reserva',
        f'Reserva #{reserva.id} creada para {titular}',
        usuario,
        f'Reserva-{reserva.id}',
    )
    return reserva


@transaction.atomic
def realizar_checkin(reserva_id, usuario, acompanantes_extra=None):
    """Check-in atómico: acompañantes, capacidad, disponibilidad y estado.

    Los acompañantes adicionales se insertan dentro de la misma transacción
    que el cambio de estado (P0-7): si algo falla, no queda ningún registro
    parcial.
    """
    try:
        reserva = (
            Reservacion.objects
            .select_related('id_huesped_titular__ocupacion')
            .select_for_update(of=('self',))
            .get(pk=reserva_id)
        )
    except Reservacion.DoesNotExist:
        raise ValidationError('Reservación no encontrada.')

    if reserva.estado != 'Confirmada':
        raise ValidationError('La reserva no está confirmada.')

    habitacion = _bloquear_habitacion(reserva.id_habitacion_id)
    if habitacion.estado != 'Disponible':
        raise ValidationError('La habitación ya no está disponible.')

    # Normalizar ids y descartar duplicados.
    nuevos_ids = []
    for acomp_id in acompanantes_extra or []:
        try:
            acomp_id = int(acomp_id)
        except (TypeError, ValueError):
            raise ValidationError('Los acompañantes deben enviarse por id.')
        if acomp_id == reserva.id_huesped_titular_id:
            raise ValidationError('El titular no puede registrarse como acompañante.')
        if acomp_id not in nuevos_ids:
            nuevos_ids.append(acomp_id)

    ids_existentes = set(
        reserva.huespedes_secundarios.filter(rol='Acompañante').values_list(
            'id_huesped_id', flat=True
        )
    )

    from apps.huespedes.services import validar_disponibilidad_huesped

    for acomp_id in nuevos_ids:
        try:
            Huesped.objects.get(pk=acomp_id)
        except Huesped.DoesNotExist:
            raise ValidationError(f'El acompañante con id {acomp_id} no existe.')

        # Si ya forma parte de esta reserva no hace falta revalidarlo.
        if acomp_id not in ids_existentes and not validar_disponibilidad_huesped(acomp_id):
            raise ValidationError(
                f'El acompañante con id {acomp_id} ya posee una estancia activa.'
            )

    total_personas = 1 + len(ids_existentes.union(nuevos_ids))
    if total_personas > habitacion.capacidad_maxima:
        raise ValidationError('La habitación no tiene capacidad suficiente.')

    for acomp_id in nuevos_ids:
        if acomp_id in ids_existentes:
            continue
        ReservacionHuespedes.objects.create(
            id_reservacion=reserva,
            id_huesped_id=acomp_id,
            rol='Acompañante',
        )

    cambiar_estado_habitacion(habitacion, 'Ocupada', usuario=usuario)
    reserva.estado = 'EnCurso'
    reserva.fecha_checkin_real = timezone.now()
    reserva.save(update_fields=['estado', 'fecha_checkin_real'])
    registrar_actividad(
        'Check‑in',
        f'Check‑in habitación {habitacion.numero} - {reserva.id_huesped_titular}',
        usuario,
        f'Reserva-{reserva.id}',
    )
    return reserva


@transaction.atomic
def realizar_checkout(reserva_id, usuario):
    try:
        reserva = (
            Reservacion.objects
            .select_related('id_huesped_titular__ocupacion')
            .select_for_update(of=('self',))
            .get(pk=reserva_id)
        )
    except Reservacion.DoesNotExist:
        raise ValidationError('Reservación no encontrada.')

    if reserva.estado != 'EnCurso':
        raise ValidationError('La reserva no está en curso.')

    if reserva.modalidad_pago in ['Contado', 'Abono'] and reserva.saldo_pendiente > 0:
        raise ValidationError('El saldo pendiente debe ser 0 para cerrar la reserva.')

    habitacion = _bloquear_habitacion(reserva.id_habitacion_id)
    # P1-8: el paso a Limpieza pasa por la máquina de estados (lock + log),
    # no por un save() directo que saltaba las transiciones.
    if habitacion.estado == 'Ocupada':
        cambiar_estado_habitacion(habitacion, 'Limpieza', usuario=usuario)

    reserva.estado = 'Finalizada'
    reserva.fecha_checkout_real = timezone.now()
    reserva.save(update_fields=['estado', 'fecha_checkout_real'])
    registrar_actividad(
        'Check‑out',
        f'Check‑out habitación {habitacion.numero} - {reserva.id_huesped_titular}',
        usuario,
        f'Reserva-{reserva.id}',
    )
    return reserva


@transaction.atomic
def agregar_consumo(
    reserva_id, tipo, descripcion, cantidad, precio_unitario, producto=None, usuario=None
):
    cantidad = _to_decimal_validado(cantidad, 'La cantidad')
    precio_unitario = _to_decimal_validado(precio_unitario, 'El precio unitario')

    if cantidad <= 0:
        raise ValidationError('La cantidad debe ser mayor a 0.')
    if precio_unitario < 0:
        raise ValidationError('El precio unitario no puede ser negativo.')

    try:
        reserva = Reservacion.objects.select_for_update().get(pk=reserva_id)
    except Reservacion.DoesNotExist:
        raise ValidationError('Reservación no encontrada.')

    if reserva.estado not in ['EnCurso', 'Confirmada']:
        raise ValidationError('Solo se pueden cargar consumos a reservas en curso.')

    producto_obj = None
    if producto is not None:
        from apps.inventario.models import Producto
        from apps.inventario.services import registrar_salida_consumo

        producto_id = getattr(producto, 'pk', producto)
        try:
            producto_obj = Producto.objects.get(pk=producto_id)
        except (Producto.DoesNotExist, TypeError, ValueError):
            raise ValidationError('El producto seleccionado no existe.')

        # P1-5: descuenta stock y registra el movimiento en la misma
        # transacción; si no hay stock suficiente lanza ValidationError.
        registrar_salida_consumo(producto_obj.pk, cantidad, reserva.id, usuario)

    consumo = Consumo.objects.create(
        id_reservacion=reserva,
        tipo_consumo=tipo,
        descripcion=descripcion,
        cantidad=cantidad,
        precio_unitario=precio_unitario,
        producto=producto_obj,
    )
    _calcular_totales(reserva, calcular_consumos=True)
    reserva.save(update_fields=[
        'monto_total_consumos', 'monto_total_final', 'saldo_pendiente',
    ])
    registrar_actividad(
        'Consumo',
        f'Consumo {tipo} por ${consumo.total} agregado a reserva #{reserva.id}',
        usuario,
        f'Consumo-{consumo.id}',
    )
    return consumo


def registrar_pago_extra(
    reserva_id,
    monto,
    metodo_pago,
    numero_referencia='',
    usuario=None,
    idempotency_key=None,
):
    monto = _to_decimal_validado(monto, 'El monto')
    if monto <= Decimal('0.00'):
        raise ValidationError('El monto debe ser mayor a 0.')

    idempotency_key = _normalizar_idempotency_key(idempotency_key)

    with transaction.atomic():
        try:
            reserva = Reservacion.objects.select_for_update().get(pk=reserva_id)
        except Reservacion.DoesNotExist:
            raise ValidationError('Reservación no encontrada.')

        # P0-6: el reintento se resuelve antes de validar saldo/estado. Si no,
        # un reintento posterior al primer pago fallaría por "supera el saldo"
        # en lugar de devolver el pago original.
        existente = _buscar_pago_idempotente(reserva.id, idempotency_key)
        if existente is not None:
            return _replay_pago(existente, monto, metodo_pago, numero_referencia)

        if monto > reserva.saldo_pendiente:
            raise ValidationError(
                f'El monto a pagar (${monto}) supera el saldo pendiente (${reserva.saldo_pendiente}).'
            )

        es_credito_finalizado = (
            reserva.estado == 'Finalizada'
            and reserva.modalidad_pago == 'Crédito'
            and reserva.saldo_pendiente > Decimal('0.00')
        )
        if reserva.estado not in ['Confirmada', 'EnCurso'] and not es_credito_finalizado:
            raise ValidationError('No se pueden registrar pagos en este estado.')

        pago = registrar_pago(
            reserva,
            monto,
            metodo_pago,
            numero_referencia,
            usuario,
            idempotency_key=idempotency_key,
        )
        # Defensa extra: si otro reintento ganó la carrera dentro del lock de
        # caja, no se vuelve a sumar el monto al saldo de la reserva.
        if getattr(pago, 'idempotent_replay', False):
            return pago

        reserva.monto_pagado = (reserva.monto_pagado or Decimal('0.00')) + monto
        reserva.saldo_pendiente = max(
            Decimal('0.00'), reserva.monto_total_final - reserva.monto_pagado
        )
        reserva.save(update_fields=['monto_pagado', 'saldo_pendiente'])
        registrar_actividad(
            'Pago',
            f'Pago de ${monto} ({metodo_pago}) a reserva #{reserva.id}',
            usuario,
            f'Pago-{pago.id}',
        )
        return pago


@transaction.atomic
def cancelar_reservacion(reserva_id, motivo, acta='', usuario=None):
    try:
        reserva = Reservacion.objects.select_for_update().get(pk=reserva_id)
    except Reservacion.DoesNotExist:
        raise ValidationError('Reservación no encontrada.')

    estado_anterior = reserva.estado
    if estado_anterior not in ['Confirmada', 'EnCurso']:
        raise ValidationError('Solo se pueden cancelar reservas confirmadas o en curso.')

    # P0-8: se calcula antes de cambiar el estado porque las noches disfrutadas
    # dependen del check-in real y de la estancia en curso.
    resumen = calcular_resumen_cancelacion(reserva)

    reserva.estado = 'Cancelada'
    reserva.motivo_cancelacion = motivo
    reserva.acta = acta
    reserva.monto_total_final = resumen['cargos_efectivos']
    reserva.saldo_pendiente = resumen['saldo_pendiente']
    reserva.monto_reembolso = resumen['monto_reembolso']
    reserva.save(update_fields=[
        'estado', 'motivo_cancelacion', 'acta',
        'monto_total_final', 'saldo_pendiente', 'monto_reembolso',
    ])

    # P0-8: una reserva EnCurso bloquea la habitación como Ocupada. Al
    # cancelarla hay que liberarla pasando por la máquina de estados.
    if estado_anterior == 'EnCurso':
        habitacion = _bloquear_habitacion(reserva.id_habitacion_id)
        if habitacion.estado == 'Ocupada':
            cambiar_estado_habitacion(
                habitacion,
                'Limpieza',
                notas=f'Cancelación de reserva #{reserva.id}',
                usuario=usuario,
            )

    registrar_actividad(
        'Cancelación',
        (
            f'Reserva #{reserva.id} cancelada: {motivo}. '
            f'Cargos efectivos ${resumen["cargos_efectivos"]} '
            f'(noches disfrutadas: {resumen["noches_disfrutadas"]}, '
            f'consumos: ${resumen["total_consumos"]}); '
            f'pagado ${resumen["monto_pagado"]}; '
            f'reembolso ${resumen["monto_reembolso"]}; '
            f'saldo ${resumen["saldo_pendiente"]}.'
        ),
        usuario,
        f'Reserva-{reserva.id}',
    )
    if resumen['monto_reembolso'] > Decimal('0.00'):
        registrar_actividad(
            'Reembolso',
            (
                f'Reembolso calculado de ${resumen["monto_reembolso"]} por '
                f'cancelación de reserva #{reserva.id}. '
                'No genera movimiento de caja automático.'
            ),
            usuario,
            f'Reserva-{reserva.id}',
        )
    return reserva


def marcar_noshow(reserva_id, motivo, acta='', usuario=None):
    reserva = Reservacion.objects.get(pk=reserva_id)
    if reserva.estado != 'Confirmada':
        raise ValidationError('Solo se pueden marcar como No‑show reservas confirmadas.')
    if reserva.fecha_entrada > timezone.now().date():
        raise ValidationError('No se puede marcar No‑show antes de la fecha de entrada.')
    reserva.estado = 'NoShow'
    reserva.motivo_cancelacion = motivo
    reserva.acta = acta
    reserva.save()
    registrar_actividad(
        'No‑show',
        f'Reserva #{reserva.id} no-show: {motivo}',
        usuario,
        f'Reserva-{reserva.id}',
    )
    return reserva


def obtener_resumen_para_checkout(reserva):
    return {
        'total_habitacion': str(reserva.total_habitacion),
        'total_consumos': str(reserva.monto_total_consumos),
        'total_final': str(reserva.monto_total_final),
        'monto_pagado': str(reserva.monto_pagado),
        'saldo_pendiente': str(reserva.saldo_pendiente),
    }
