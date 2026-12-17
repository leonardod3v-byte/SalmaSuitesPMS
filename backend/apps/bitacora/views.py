from datetime import date

from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from apps.utils import mensaje_error_validacion, parsear_limite

from .serializers import ActividadLogSerializer, CierreCajaSerializer
from . import services

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def lista_actividades(request):
    limit = parsear_limite(request, default=20, maximo=200)
    actividades = services.listar_actividades(limit=limit)
    serializer = ActividadLogSerializer(actividades, many=True)
    return Response(serializer.data)

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def cierres_caja(request):
    if request.method == 'GET':
        cierres = services.listar_cierres()
        serializer = CierreCajaSerializer(cierres, many=True)
        return Response(serializer.data)
    elif request.method == 'POST':
        # Solo admin puede cerrar caja (se valida en el permiso o en la vista)
        if request.user.role != 'admin':
            return Response({'error': 'Solo el administrador puede cerrar caja.'}, status=status.HTTP_403_FORBIDDEN)
        fecha_str = request.data.get('fecha')
        if not fecha_str:
            return Response({'error': 'Fecha requerida (YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            fecha = date.fromisoformat(str(fecha_str))
        except ValueError:
            return Response({'error': 'Formato de fecha inválido. Use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        if fecha > timezone.localdate():
            return Response({'error': 'No se puede cerrar la caja de una fecha futura.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            cierre = services.realizar_cierre_caja(fecha, request.user)
            return Response(CierreCajaSerializer(cierre).data, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response({'error': mensaje_error_validacion(e)}, status=status.HTTP_400_BAD_REQUEST)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def detalle_cierre(request, fecha):
    from .models import CierreCaja
    try:
        cierre = CierreCaja.objects.get(fecha=fecha)
        serializer = CierreCajaSerializer(cierre)
        return Response(serializer.data)
    except CierreCaja.DoesNotExist:
        return Response({'error': 'No hay cierre para esa fecha.'}, status=status.HTTP_404_NOT_FOUND)