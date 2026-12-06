from django.db import transaction
from .models import Habitacion

def listar_habitaciones(estado=None):
    qs = Habitacion.objects.all()
    if estado:
        qs = qs.filter(estado=estado)
    return qs

def obtener_habitacion(pk: int) -> Habitacion:
    return Habitacion.objects.get(pk=pk)

def crear_habitacion(**datos) -> Habitacion:
    habitacion = Habitacion(**datos)
    habitacion.full_clean()
    habitacion.save()
    return habitacion

def actualizar_habitacion(habitacion: Habitacion, datos: dict) -> Habitacion:
    for campo, valor in datos.items():
        setattr(habitacion, campo, valor)
    habitacion.full_clean()
    habitacion.save()
    return habitacion

ESTADOS_VALIDOS = {'Disponible', 'Ocupada', 'Limpieza', 'Mantenimiento', 'Obra'}

# Matriz explícita de transiciones permitidas (estado_actual → estados destino).
TRANSICIONES_VALIDAS = {
    'Disponible': {'Ocupada', 'Mantenimiento', 'Obra'},
    'Limpieza': {'Disponible', 'Mantenimiento', 'Obra'},
    'Mantenimiento': {'Limpieza', 'Obra'},
    'Obra': {'Limpieza', 'Mantenimiento'},
    'Ocupada': {'Limpieza', 'Mantenimiento', 'Obra'},
}


def _validar_transicion(estado_actual: str, nuevo_estado: str, es_emergencia: bool = False):
    if nuevo_estado not in ESTADOS_VALIDOS:
        raise ValueError(f'Estado no reconocido: {nuevo_estado}.')
    if nuevo_estado == estado_actual:
        raise ValueError(f'La habitación ya se encuentra en estado {estado_actual}.')
    if nuevo_estado not in TRANSICIONES_VALIDAS.get(estado_actual, set()):
        raise ValueError(
            f'Transición no permitida: {estado_actual} → {nuevo_estado}.'
        )
    if (
        estado_actual == 'Ocupada'
        and nuevo_estado in ('Mantenimiento', 'Obra')
        and not es_emergencia
    ):
        raise ValueError(
            'No se puede enviar a mantenimiento/obra una habitación ocupada '
            'sin marcar emergencia.'
        )


def cambiar_estado(habitacion: Habitacion, nuevo_estado: str, notas: str = '',
                   es_emergencia: bool = False, usuario=None):
    """
    Lógica central de transiciones de estado.

    Bloquea la fila con select_for_update() para que dos cambios concurrentes
    no se pisen (en SQLite el lock es no-op; en PostgreSQL/Supabase sí aplica).
    Registra el cambio en ActividadLog cuando se recibe el usuario.
    """
    with transaction.atomic():
        # Releer bajo lock: el objeto recibido puede estar desactualizado.
        habitacion = Habitacion.objects.select_for_update().get(pk=habitacion.pk)
        estado_actual = habitacion.estado

        _validar_transicion(estado_actual, nuevo_estado, es_emergencia)

        habitacion.estado = nuevo_estado
        campos = ['estado']
        if notas:
            habitacion.notas = notas
            campos.append('notas')
        habitacion.save(update_fields=campos)

        if usuario is not None:
            # Import diferido para evitar ciclos entre habitaciones y bitácora.
            from apps.bitacora.services import registrar_actividad

            registrar_actividad(
                'Cambio estado habitación',
                f'Habitación {habitacion.numero}: {estado_actual} → {nuevo_estado}.',
                usuario,
                f'Habitacion-{habitacion.pk}',
            )

    return habitacion

def marcar_como_disponible(habitacion: Habitacion, usuario=None):
    """Termina la limpieza y deja la habitación lista para nuevos huéspedes."""
    return cambiar_estado(habitacion, 'Disponible', usuario=usuario)

def iniciar_mantenimiento(habitacion: Habitacion, notas: str,
                          es_emergencia: bool = False, usuario=None):
    return cambiar_estado(
        habitacion, 'Mantenimiento', notas=notas,
        es_emergencia=es_emergencia, usuario=usuario
    )

def iniciar_obra(habitacion: Habitacion, notas: str,
                 es_emergencia: bool = False, usuario=None):
    return cambiar_estado(
        habitacion, 'Obra', notas=notas,
        es_emergencia=es_emergencia, usuario=usuario
    )

def finalizar_mantenimiento_obra(habitacion: Habitacion, usuario=None):
    """Al terminar mantenimiento/obra, pasa a Limpieza (para que la limpien antes de reusar)."""
    return cambiar_estado(habitacion, 'Limpieza', usuario=usuario)

def esta_disponible(habitacion_id: int) -> bool:
    return Habitacion.objects.filter(pk=habitacion_id, estado='Disponible').exists()

def listar_disponibles():
    return Habitacion.objects.filter(estado='Disponible')
