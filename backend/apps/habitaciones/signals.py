import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from apps.cache_utils import (
    invalidar_catalogo_habitaciones,
    invalidar_dashboard,
)

from .models import Habitacion

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Habitacion)
@receiver(post_delete, sender=Habitacion)
def invalidar_cache_habitaciones(sender, **kwargs):
    """Mantiene fresco el catálogo y el dashboard al cambiar habitaciones."""
    invalidar_catalogo_habitaciones()
    invalidar_dashboard()


def _eliminar_archivo_si_no_referenciado(modelo, nombre):
    """Borra el archivo del storage solo si ninguna fila lo sigue usando."""
    if not nombre:
        return
    try:
        if modelo.objects.filter(imagen=nombre).exists():
            return
        storage = modelo._meta.get_field('imagen').storage
        if storage.exists(nombre):
            storage.delete(nombre)
    except Exception:
        logger.exception('No se pudo eliminar la imagen huérfana %s', nombre)


@receiver(pre_save, sender=Habitacion)
def recordar_imagen_anterior(sender, instance, **kwargs):
    """Guarda el nombre de la imagen previa para eliminarla tras reemplazarla."""
    instance._imagen_anterior_a_eliminar = None
    if not instance.pk:
        return
    nombre_anterior = (
        sender.objects.filter(pk=instance.pk)
        .values_list('imagen', flat=True)
        .first()
    )
    nombre_nuevo = instance.imagen.name if instance.imagen else ''
    if nombre_anterior and nombre_anterior != nombre_nuevo:
        instance._imagen_anterior_a_eliminar = nombre_anterior


@receiver(post_save, sender=Habitacion)
def eliminar_imagen_reemplazada(sender, instance, **kwargs):
    """Elimina la imagen antigua cuando la habitación cambia o quita su imagen."""
    nombre_anterior = getattr(instance, '_imagen_anterior_a_eliminar', None)
    if not nombre_anterior:
        return
    instance._imagen_anterior_a_eliminar = None
    transaction.on_commit(
        lambda n=nombre_anterior, m=sender: _eliminar_archivo_si_no_referenciado(m, n)
    )


@receiver(post_delete, sender=Habitacion)
def eliminar_imagen_borrada(sender, instance, **kwargs):
    """Elimina la imagen cuando se borra la habitación."""
    if not instance.imagen:
        return
    nombre = instance.imagen.name
    transaction.on_commit(
        lambda n=nombre, m=sender: _eliminar_archivo_si_no_referenciado(m, n)
    )
