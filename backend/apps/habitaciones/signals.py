from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.cache_utils import invalidar_catalogo_habitaciones

from .models import Habitacion


@receiver(post_save, sender=Habitacion)
@receiver(post_delete, sender=Habitacion)
def invalidar_cache_habitaciones(sender, **kwargs):
    """Mantiene fresco el listado cacheado al crear, editar o borrar habitaciones."""
    invalidar_catalogo_habitaciones()
