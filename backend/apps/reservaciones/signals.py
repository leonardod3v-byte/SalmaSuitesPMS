"""Señales de integridad y caché para reservas, pagos y consumos."""

from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.bitacora.caja import validar_caja_abierta
from apps.cache_utils import invalidar_dashboard

from .models import Consumo, Pago, Reservacion


@receiver(pre_delete, sender=Pago)
def bloquear_eliminacion_pago_de_caja_cerrada(sender, instance, **kwargs):
    """Impide borrar un pago (incluso por cascada/queryset) si su caja cerró."""
    validar_caja_abierta(instance.fecha_hora or timezone.localdate())


@receiver(post_save, sender=Reservacion)
@receiver(post_delete, sender=Reservacion)
@receiver(post_save, sender=Pago)
@receiver(post_delete, sender=Pago)
@receiver(post_save, sender=Consumo)
@receiver(post_delete, sender=Consumo)
def invalidar_dashboard_por_mutacion(sender, **kwargs):
    """Mantiene frescos KPIs y ocupación semanal ante cambios operativos."""
    invalidar_dashboard()
