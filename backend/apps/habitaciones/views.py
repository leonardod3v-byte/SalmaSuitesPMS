import logging

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.cache_utils import (
    KEY_HABITACIONES,
    KEY_HABITACIONES_DISPONIBLES,
    TTL_CATALOGOS,
)
from apps.utils import mensaje_error_validacion
from apps.usuarios.permissions import CanManageHabitaciones

from . import services
from .models import Habitacion
from .serializers import (
    CambioEstadoSerializer,
    HabitacionCreateSerializer,
    HabitacionSerializer,
)

logger = logging.getLogger(__name__)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, CanManageHabitaciones])
@parser_classes([JSONParser, FormParser, MultiPartParser])
def lista_habitaciones(request):
    if request.method == 'GET':
        estado = request.query_params.get('estado')
        cache_key = KEY_HABITACIONES.format(estado=estado or 'todas')
        data = cache.get(cache_key)
        if data is None:
            habitaciones = services.listar_habitaciones(estado=estado)
            data = HabitacionSerializer(habitaciones, many=True).data
            cache.set(cache_key, data, TTL_CATALOGOS)
        return Response(data)

    elif request.method == 'POST':
        logger.debug(
            'Creando habitación. Campos: %s. Archivos: %s',
            sorted(request.data.keys()),
            sorted(request.FILES.keys()),
        )
        serializer = HabitacionCreateSerializer(data=request.data)
        if serializer.is_valid():
            habitacion = serializer.save()
            return Response(HabitacionSerializer(habitacion).data, status=status.HTTP_201_CREATED)
        logger.warning('Errores creando habitación: %s', serializer.errors)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(['GET', 'PUT', 'PATCH'])
@permission_classes([IsAuthenticated, CanManageHabitaciones])
@parser_classes([JSONParser, FormParser, MultiPartParser])
def detalle_habitacion(request, pk):
    habitacion = get_object_or_404(Habitacion, pk=pk)

    if request.method == 'GET':
        serializer = HabitacionSerializer(habitacion)
        return Response(serializer.data)

    elif request.method in ('PUT', 'PATCH'):
        partial = request.method == 'PATCH'
        serializer = HabitacionSerializer(habitacion, data=request.data, partial=partial)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(['POST'])
@permission_classes([IsAuthenticated, CanManageHabitaciones])
def cambiar_estado_habitacion(request, pk):
    habitacion = get_object_or_404(Habitacion, pk=pk)

    serializer = CambioEstadoSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    datos = serializer.validated_data
    estado = datos['estado']
    notas = datos.get('notas', '')
    es_emergencia = datos.get('es_emergencia', False)

    try:
        # Despacho explícito: la máquina de estados vive en services.cambiar_estado.
        if estado == 'Mantenimiento':
            habitacion = services.iniciar_mantenimiento(
                habitacion, notas, es_emergencia, usuario=request.user
            )
        elif estado == 'Obra':
            habitacion = services.iniciar_obra(
                habitacion, notas, es_emergencia, usuario=request.user
            )
        else:
            habitacion = services.cambiar_estado(
                habitacion, estado, notas=notas,
                es_emergencia=es_emergencia, usuario=request.user
            )
    except ValueError as exc:
        # No exponer detalles internos de la máquina de estados
        return Response({'error': 'Transición de estado no permitida.'}, status=status.HTTP_400_BAD_REQUEST)
    except ValidationError as exc:
        return Response(
            {'error': mensaje_error_validacion(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(HabitacionSerializer(habitacion).data)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def verificar_disponibilidad(request, pk):
    disponible = services.esta_disponible(pk)
    return Response({'disponible': disponible})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def listar_disponibles_view(request):
    data = cache.get(KEY_HABITACIONES_DISPONIBLES)
    if data is None:
        habitaciones = Habitacion.objects.filter(estado='Disponible').order_by('piso', 'numero')
        data = HabitacionSerializer(habitaciones, many=True).data
        cache.set(KEY_HABITACIONES_DISPONIBLES, data, TTL_CATALOGOS)
    return Response(data)
