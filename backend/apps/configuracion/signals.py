from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.cache_utils import invalidar_catalogo_ocupaciones

from .models import Ocupacion


@receiver(post_save, sender=Ocupacion)
@receiver(post_delete, sender=Ocupacion)
def invalidar_cache_ocupaciones(sender, **kwargs):
    """Mantiene fresco el catálogo cacheado al crear, editar o borrar ocupaciones."""
    invalidar_catalogo_ocupaciones()
