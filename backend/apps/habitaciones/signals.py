from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.cache_utils import (
    invalidar_catalogo_habitaciones,
    invalidar_dashboard,
)

from .models import Habitacion


@receiver(post_save, sender=Habitacion)
@receiver(post_delete, sender=Habitacion)
def invalidar_cache_habitaciones(sender, **kwargs):
    """Mantiene fresco el catálogo y el dashboard al cambiar habitaciones."""
    invalidar_catalogo_habitaciones()
    invalidar_dashboard()
