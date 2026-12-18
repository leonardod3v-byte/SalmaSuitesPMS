from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from django.shortcuts import get_object_or_404
from django.http import FileResponse
from django.utils import timezone
from datetime import date, timedelta

from . import services
from .serializers import (
    EstadoCuentaEmpresasSerializer,
    IngresoPeriodoSerializer,
    ResumenDiarioSerializer,
)
from .pdf_services import generar_hoja_huesped, generar_registro_reservaciones_semanal, generar_cierre_caja_pdf
from apps.reservaciones.models import Reservacion
from apps.usuarios.permissions import CanViewReportes

@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewReportes])
def detalle_diario(request):
    fecha_str = request.query_params.get('fecha')
    if not fecha_str:
        return Response({'error': 'Parámetro fecha requerido (YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        fecha = date.fromisoformat(fecha_str)
    except ValueError:
        return Response({'error': 'Formato de fecha inválido.'}, status=status.HTTP_400_BAD_REQUEST)

    if request.user.role == 'recepcionista':
        hoy = timezone.localdate()
        limite = hoy - timedelta(days=7)
        if fecha < limite or fecha > hoy:
            return Response({'error': 'Solo puedes consultar los últimos 7 días.'}, status=status.HTTP_403_FORBIDDEN)

    data = services.obtener_detalle_diario(fecha)
    serializer = ResumenDiarioSerializer(data)
    return Response(serializer.data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def ingresos_periodo(request):
    inicio_str = request.query_params.get('inicio')
    fin_str = request.query_params.get('fin')
    if not inicio_str or not fin_str:
        return Response({'error': 'Parámetros inicio y fin requeridos (YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        inicio = date.fromisoformat(inicio_str)
        fin = date.fromisoformat(fin_str)
    except ValueError:
        return Response({'error': 'Formato de fecha inválido.'}, status=status.HTTP_400_BAD_REQUEST)

    if inicio > fin:
        return Response({'error': 'La fecha de inicio debe ser anterior o igual a la de fin.'}, status=status.HTTP_400_BAD_REQUEST)

    if (fin - inicio).days > 366:
        return Response({'error': 'El rango máximo es de 366 días.'}, status=status.HTTP_400_BAD_REQUEST)

    metodo = request.query_params.get('metodo')
    data = services.obtener_ingresos_por_periodo(inicio, fin, metodo=metodo)
    serializer = IngresoPeriodoSerializer(data, many=True)
    return Response(serializer.data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def estado_cuenta_empresas(request):
    solo_raw = request.query_params.get('solo_con_saldo', '1').strip().lower()
    solo_con_saldo = solo_raw not in ('0', 'false', 'no')

    id_empresa_raw = request.query_params.get('id_empresa')
    id_empresa = None
    if id_empresa_raw not in (None, ''):
        try:
            id_empresa = int(id_empresa_raw)
        except (TypeError, ValueError):
            return Response(
                {'error': 'id_empresa debe ser un número entero.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if id_empresa < 1:
            return Response(
                {'error': 'id_empresa debe ser mayor o igual a 1.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

    data = services.obtener_estado_cuenta_empresas(
        solo_con_saldo=solo_con_saldo,
        id_empresa=id_empresa,
    )
    serializer = EstadoCuentaEmpresasSerializer(data)
    return Response(serializer.data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def hoja_huesped_pdf(request, reserva_id):
    # El PDF accede a habitación y ocupación del titular: se resuelven aquí.
    reserva = get_object_or_404(
        Reservacion.objects.select_related(
            'id_habitacion', 'id_huesped_titular__ocupacion'
        ),
        pk=reserva_id,
    )
    buffer = generar_hoja_huesped(reserva)

    nombre_huesped = f"{reserva.id_huesped_titular.nombres}_{reserva.id_huesped_titular.apellidos}".replace(' ', '_')
    filename = f'Hoja_Registro_{nombre_huesped}_{timezone.localdate().isoformat()}.pdf'

    return FileResponse(buffer, as_attachment=False, filename=filename, content_type='application/pdf')


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def registro_reservaciones_pdf(request):
    fecha_str = request.query_params.get('fecha')
    if fecha_str:
        try:
            fecha = date.fromisoformat(fecha_str)
        except ValueError:
            fecha = timezone.localdate()
    else:
        fecha = timezone.localdate()

    buffer = generar_registro_reservaciones_semanal(fecha)
    filename = f'Registro_Semanal_{fecha.isoformat()}.pdf'

    return FileResponse(buffer, as_attachment=False, filename=filename, content_type='application/pdf')


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def cierre_caja_pdf(request):
    fecha_str = request.query_params.get('fecha')
    if not fecha_str:
        return Response({'error': 'Parámetro fecha requerido (YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        fecha = date.fromisoformat(fecha_str)
    except ValueError:
        return Response({'error': 'Formato de fecha inválido.'}, status=status.HTTP_400_BAD_REQUEST)

    buffer = generar_cierre_caja_pdf(fecha)
    filename = f'Cierre_Caja_{fecha.isoformat()}.pdf'

    return FileResponse(buffer, as_attachment=False, filename=filename, content_type='application/pdf')
