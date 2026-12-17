from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.cache_utils import invalidar_dashboard

from .models import Producto


@receiver(post_save, sender=Producto)
@receiver(post_delete, sender=Producto)
def invalidar_dashboard_por_inventario(sender, **kwargs):
    """El KPI de productos bajos depende del stock: se invalida al mutarlo."""
    invalidar_dashboard()
