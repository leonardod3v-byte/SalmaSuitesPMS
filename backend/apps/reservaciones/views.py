from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError

from apps.utils import mensaje_error_validacion, parsear_limite

from .models import Reservacion, Consumo, Pago, ReservacionHuespedes
from .serializers import (
    CheckInSerializer,
    ConsumoCreateSerializer,
    ConsumoSerializer,
    PagoCreateSerializer,
    PagoSerializer,
    ReservacionCreateSerializer,
    ReservacionSerializer,
)
from . import services


def _reservaciones_con_detalle():
    """Queryset base para listados: evita N+1 en titular, habitación, empresa y acompañantes."""
    acompanantes = ReservacionHuespedes.objects.filter(
        rol='Acompañante'
    ).select_related('id_huesped__ocupacion')

    return Reservacion.objects.select_related(
        'id_huesped_titular__ocupacion', 'id_habitacion', 'id_empresa'
    ).prefetch_related(
        Prefetch(
            'huespedes_secundarios',
            queryset=acompanantes,
            to_attr='acompanantes_filtrados',
        )
    )


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def lista_reservaciones(request):
    if request.method == 'GET':
        qs = _reservaciones_con_detalle().all().order_by('-fecha_entrada', '-id')

        estado = request.query_params.get('estado')
        if estado:
            qs = qs.filter(estado=estado)

        desde = request.query_params.get('desde')
        hasta = request.query_params.get('hasta')

        if desde:
            qs = qs.filter(fecha_salida__gte=desde)
        if hasta:
            qs = qs.filter(fecha_entrada__lte=hasta)

        limite = parsear_limite(request, default=500, maximo=1000)
        serializer = ReservacionSerializer(qs[:limite], many=True)
        return Response(serializer.data)

    elif request.method == 'POST':
        serializer = ReservacionCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        datos = dict(serializer.validated_data)
        body_key = datos.pop('idempotency_key', None)
        idempotency_key = (
            request.headers.get('Idempotency-Key')
            or body_key
            or None
        )
        try:
            reserva = services.crear_reservacion(
                **datos,
                usuario=request.user,
                idempotency_key=idempotency_key,
            )
            replay = getattr(reserva, 'idempotent_replay', False)
            respuesta = Response(
                ReservacionSerializer(reserva).data,
                status=status.HTTP_200_OK if replay else status.HTTP_201_CREATED,
            )
            if replay:
                respuesta['Idempotent-Replayed'] = 'true'
            return respuesta
        except ValidationError as e:
            detalle = mensaje_error_validacion(e)
            return Response({'error': detalle}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH'])
@permission_classes([IsAuthenticated])
def detalle_reservacion(request, pk):
    reserva = get_object_or_404(_reservaciones_con_detalle(), pk=pk)
    if request.method == 'GET':
        serializer = ReservacionSerializer(reserva)
        return Response(serializer.data)
    elif request.method in ('PUT', 'PATCH'):
        allowed_fields = ['requiere_factura', 'acta', 'motivo_cancelacion']
        data = request.data
        actualizados = []
        for field in allowed_fields:
            if field in data:
                setattr(reserva, field, data[field])
                actualizados.append(field)
        if actualizados:
            # No usar save() completo: el snapshot de precio no se toca y no
            # se disparan recálculos accidentales.
            reserva.save(update_fields=actualizados)
        return Response(ReservacionSerializer(reserva).data)
    return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def checkin_reservacion(request, pk):
    serializer = CheckInSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    try:
        reserva = services.realizar_checkin(
            pk,
            request.user,
            acompanantes_extra=serializer.validated_data.get('acompanantes_extra', []),
        )
        return Response(ReservacionSerializer(reserva).data)
    except ValidationError as e:
        detalle = mensaje_error_validacion(e)
        return Response({'error': detalle}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def checkout_reservacion(request, pk):
    try:
        reserva = services.realizar_checkout(pk, request.user)
        return Response(ReservacionSerializer(reserva).data)
    except ValidationError as e:
        return Response({'error': mensaje_error_validacion(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def resumen_cancelacion(request, pk):
    """Previsualiza cargos, reembolso y saldo antes de cancelar (P0-8)."""
    reserva = get_object_or_404(Reservacion, pk=pk)
    if reserva.estado not in ('Confirmada', 'EnCurso'):
        return Response(
            {'error': 'Solo se pueden cancelar reservas confirmadas o en curso.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    resumen = services.calcular_resumen_cancelacion(reserva)
    return Response({
        'estado': reserva.estado,
        'noches_disfrutadas': resumen['noches_disfrutadas'],
        'cargo_habitacion': str(resumen['cargo_habitacion']),
        'total_consumos': str(resumen['total_consumos']),
        'cargos_efectivos': str(resumen['cargos_efectivos']),
        'monto_pagado': str(resumen['monto_pagado']),
        'monto_reembolso': str(resumen['monto_reembolso']),
        'saldo_pendiente': str(resumen['saldo_pendiente']),
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def cancelar_reservacion(request, pk):
    motivo = request.data.get('motivo', '')
    acta = request.data.get('acta', '')
    try:
        reserva = services.cancelar_reservacion(pk, motivo, acta, request.user)
        return Response(ReservacionSerializer(reserva).data)
    except ValidationError as e:
        return Response({'error': mensaje_error_validacion(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def noshow_reservacion(request, pk):
    motivo = request.data.get('motivo', '')
    acta = request.data.get('acta', '')
    try:
        reserva = services.marcar_noshow(pk, motivo, acta, request.user)
        return Response(ReservacionSerializer(reserva).data)
    except ValidationError as e:
        return Response({'error': mensaje_error_validacion(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def resumen_checkout(request, pk):
    reserva = get_object_or_404(Reservacion, pk=pk)
    if reserva.estado != 'EnCurso':
        return Response({'error': 'La reserva no está en curso'}, status=status.HTTP_400_BAD_REQUEST)
    resumen = services.obtener_resumen_para_checkout(reserva)
    return Response(resumen)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def consumos_reservacion(request, pk):
    reserva = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'GET':
        # ConsumoSerializer lee producto.nombre y producto.precio_venta:
        # se resuelven en la misma consulta en lugar de una por consumo.
        consumos = reserva.consumos.select_related('producto').all()
        serializer = ConsumoSerializer(consumos, many=True)
        return Response(serializer.data)
    elif request.method == 'POST':
        serializer = ConsumoCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        datos = serializer.validated_data
        try:
            producto = None
            if datos.get('producto_id'):
                from apps.inventario.models import Producto
                producto = get_object_or_404(Producto, pk=datos['producto_id'])

            consumo = services.agregar_consumo(
                reserva_id=pk,
                tipo=datos['tipo_consumo'],
                descripcion=datos.get('descripcion', ''),
                cantidad=datos['cantidad'],
                precio_unitario=datos['precio_unitario'],
                producto=producto,
                usuario=request.user
            )
            return Response(ConsumoSerializer(consumo).data, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            detalle = mensaje_error_validacion(e)
            return Response({'error': detalle}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def pagos_reservacion(request, pk):
    reserva = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'GET':
        pagos = reserva.pagos.all()
        serializer = PagoSerializer(pagos, many=True)
        return Response(serializer.data)
    elif request.method == 'POST':
        serializer = PagoCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        datos = serializer.validated_data
        # El header es el mecanismo estándar; el body queda como alternativa.
        idempotency_key = (
            request.headers.get('Idempotency-Key')
            or datos.get('idempotency_key')
            or None
        )
        try:
            pago = services.registrar_pago_extra(
                reserva_id=pk,
                monto=datos['monto'],
                metodo_pago=datos['metodo_pago'],
                numero_referencia=datos.get('numero_referencia', ''),
                usuario=request.user,
                idempotency_key=idempotency_key,
            )
            replay = getattr(pago, 'idempotent_replay', False)
            respuesta = Response(
                PagoSerializer(pago).data,
                status=status.HTTP_200_OK if replay else status.HTTP_201_CREATED,
            )
            if replay:
                respuesta['Idempotent-Replayed'] = 'true'
            return respuesta
        except ValidationError as e:
            detalle = mensaje_error_validacion(e)
            return Response({'error': detalle}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def saldo_reservacion(request, pk):
    reserva = get_object_or_404(Reservacion, pk=pk)
    return Response({
        'total_habitacion': str(reserva.total_habitacion),
        'total_consumos': str(reserva.monto_total_consumos),
        'total_final': str(reserva.monto_total_final),
        'monto_pagado': str(reserva.monto_pagado),
        'saldo_pendiente': str(reserva.saldo_pendiente),
    })
