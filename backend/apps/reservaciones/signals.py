"""Señales de integridad para pagos y cierres de caja (NH-2)."""

from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.bitacora.caja import validar_caja_abierta

from .models import Pago


@receiver(pre_delete, sender=Pago)
def bloquear_eliminacion_pago_de_caja_cerrada(sender, instance, **kwargs):
    """Impide borrar un pago (incluso por cascada/queryset) si su caja cerró."""
    validar_caja_abierta(instance.fecha_hora or timezone.localdate())
