from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.db import models
from django.db.models import Q, CheckConstraint, F, Func
from apps.huespedes.models import Huesped
from apps.habitaciones.models import Habitacion
from apps.usuarios.models import User
from apps.empresas.models import Empresa

class Reservacion(models.Model):
    ESTADO = [
        ('Confirmada', 'Confirmada'),
        ('EnCurso', 'En Curso'),
        ('Finalizada', 'Finalizada'),
        ('Cancelada', 'Cancelada'),
        ('NoShow', 'No Show'),
    ]
    MODALIDAD_PAGO = [
        ('Contado', 'Contado'),
        ('Abono', 'Abono'),
        ('Crédito', 'Crédito'),
    ]
    METODO_PAGO = [
        ('Efectivo', 'Efectivo'),
        ('Tarjeta', 'Tarjeta'),
        ('PagoMovil', 'Pago Móvil'),
    ]

    id_huesped_titular = models.ForeignKey(Huesped, on_delete=models.PROTECT, related_name='reservaciones_titular')
    id_empresa = models.ForeignKey(Empresa, on_delete=models.SET_NULL, null=True, blank=True, related_name='reservaciones')
    id_habitacion = models.ForeignKey(Habitacion, on_delete=models.PROTECT, related_name='reservaciones')
    fecha_entrada = models.DateField()
    fecha_salida = models.DateField()
    numero_noches = models.PositiveSmallIntegerField(editable=False)
    total_habitacion = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    estado = models.CharField(max_length=15, choices=ESTADO, default='Confirmada')
    modalidad_pago = models.CharField(max_length=10, choices=MODALIDAD_PAGO)
    metodo_pago_inicial = models.CharField(max_length=10, choices=METODO_PAGO, null=True, blank=True)
    numero_referencia_inicial = models.CharField(max_length=50, blank=True)
    requiere_factura = models.BooleanField(default=False)
    acta = models.TextField(blank=True)
    motivo_cancelacion = models.TextField(blank=True)
    monto_total_consumos = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)
    monto_total_final = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)
    monto_pagado = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)
    saldo_pendiente = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)
    monto_reembolso = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, editable=False,
        help_text=(
            'Monto a devolver al huésped al cancelar la reserva (P0-8). '
            'Se calcula al cancelar y no representa un movimiento de caja.'
        ),
    )
    fecha_checkin_real = models.DateTimeField(null=True, blank=True)
    fecha_checkout_real = models.DateTimeField(null=True, blank=True)
    precio_noche_aplicado = models.DecimalField(
        max_digits=10, decimal_places=2, null=False, default=0,
        help_text="Precio por noche congelado al crear la reserva (snapshot)"
    )
    es_tarifa_empresa = models.BooleanField(
        default=False,
        help_text="Indica si el precio_noche_aplicado corresponde a tarifa empresa"
    )
    empresa_nombre_snapshot = models.CharField(
        max_length=200, blank=True,
        help_text="Nombre de la empresa snapshot al crear la reserva"
    )
    empresa_rif_snapshot = models.CharField(
        max_length=20, blank=True,
        help_text="RIF de la empresa snapshot al crear la reserva"
    )
    # P0-6: idempotencia del alta de reservas (POST /api/reservaciones/).
    # La clave es única globalmente y el hash del payload canónico impide
    # devolver una reserva distinta si el cliente reutiliza la clave.
    idempotency_key = models.CharField(
        max_length=64, null=True, blank=True, editable=False,
        help_text='Clave de idempotencia enviada por el cliente (Idempotency-Key).',
    )
    idempotency_payload_hash = models.CharField(
        max_length=64, blank=True, default='', editable=False,
        help_text='Hash del payload canónico asociado a idempotency_key.',
    )

    class Meta:
        db_table = 'reservaciones'
        verbose_name = 'Reservación'
        verbose_name_plural = 'Reservaciones'
        indexes = [
            # P2-2: acelera la consulta de disponibilidad/solapamiento por
            # habitación, estado activo y rango de fechas.
            models.Index(
                fields=['id_habitacion', 'estado', 'fecha_entrada', 'fecha_salida'],
                name='idx_reserva_hab_estado_fechas',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['idempotency_key'],
                condition=Q(idempotency_key__isnull=False),
                name='uniq_reservacion_idempotency_key',
            ),
            CheckConstraint(
                name='check_fecha_salida_gt_entrada',
                condition=~Q(fecha_salida__lte=F('fecha_entrada')),
            ),
            # P2-2: los importes monetarios de la reserva nunca pueden ser
            # negativos. El saldo se controla aparte porque hay datos
            # históricos con sobrepago (ver migración 0007).
            CheckConstraint(
                name='check_reservacion_montos_no_negativos',
                condition=(
                    Q(total_habitacion__gte=0)
                    & Q(monto_total_consumos__gte=0)
                    & Q(monto_total_final__gte=0)
                    & Q(monto_pagado__gte=0)
                    & Q(monto_reembolso__gte=0)
                    & Q(precio_noche_aplicado__gte=0)
                ),
            ),
            CheckConstraint(
                name='check_reservacion_saldo_pendiente_no_negativo',
                condition=Q(saldo_pendiente__gte=0),
            ),
            # P0-4: dos reservas activas de la misma habitación no pueden
            # solaparse. Es una garantía a nivel de base de datos que
            # complementa el lock de ``crear_reservacion``: cubre escrituras
            # concurrentes y cualquier alta directa que esquive el servicio.
            # Requiere PostgreSQL + btree_gist (Supabase lo soporta).
            ExclusionConstraint(
                name='no_overlap_reserva_habitacion',
                expressions=[
                    ('id_habitacion', RangeOperators.EQUAL),
                    (
                        Func(
                            F('fecha_entrada'),
                            F('fecha_salida'),
                            function='daterange',
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=Q(estado__in=['Confirmada', 'EnCurso']),
            ),
        ]

    def __str__(self):
        return f"Reserva {self.id} - {self.id_huesped_titular}"

    def save(self, *args, **kwargs):
        if self.fecha_entrada and self.fecha_salida and not self.pk:
            # numero_noches se calcula solo al crear; el total_habitacion usa el snapshot
            self.numero_noches = (self.fecha_salida - self.fecha_entrada).days

        super().save(*args, **kwargs)


class ReservacionHuespedes(models.Model):
    ROL = [
        ('Titular', 'Titular'),
        ('Acompañante', 'Acompañante'),
    ]
    id_reservacion = models.ForeignKey(Reservacion, on_delete=models.CASCADE, related_name='huespedes_secundarios')
    id_huesped = models.ForeignKey(Huesped, on_delete=models.PROTECT)
    rol = models.CharField(max_length=15, choices=ROL)

    class Meta:
        db_table = 'reservacion_huespedes'
        unique_together = ('id_reservacion', 'id_huesped')
        verbose_name = 'Reservación-Huésped'
        verbose_name_plural = 'Reservaciones-Huéspedes'


class Consumo(models.Model):
    TIPO_CONSUMO = [
        ('Restaurante', 'Restaurante'),
        ('Minibar', 'Minibar'),
        ('Lavandería', 'Lavandería'),
        ('Llamadas', 'Llamadas'),
        ('Otro', 'Otro'),
    ]
    id_reservacion = models.ForeignKey(Reservacion, on_delete=models.CASCADE, related_name='consumos')
    fecha_hora = models.DateTimeField(auto_now_add=True)
    descripcion = models.TextField()
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    total = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    tipo_consumo = models.CharField(max_length=20, choices=TIPO_CONSUMO)
    producto = models.ForeignKey('inventario.Producto', null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        db_table = 'consumos'
        verbose_name = 'Consumo'
        verbose_name_plural = 'Consumos'
        # Nota: ``id_reservacion`` ya está indexado automáticamente por ser FK.
        constraints = [
            CheckConstraint(
                name='check_consumo_cantidad_positiva',
                condition=Q(cantidad__gt=0),
            ),
            CheckConstraint(
                name='check_consumo_valores_no_negativos',
                condition=Q(precio_unitario__gte=0) & Q(total__gte=0),
            ),
        ]

    def save(self, *args, **kwargs):
        self.total = self.cantidad * self.precio_unitario
        super().save(*args, **kwargs)


class Pago(models.Model):
    METODO_PAGO = [
        ('Efectivo', 'Efectivo'),
        ('Tarjeta', 'Tarjeta'),
        ('PagoMovil', 'Pago Móvil'),
    ]
    id_reservacion = models.ForeignKey(Reservacion, on_delete=models.CASCADE, related_name='pagos')
    fecha_hora = models.DateTimeField(auto_now_add=True)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    metodo_pago = models.CharField(max_length=10, choices=METODO_PAGO)
    numero_referencia = models.CharField(max_length=50, blank=True)
    id_usuario = models.ForeignKey(User, on_delete=models.PROTECT)
    # P0-6: clave del cliente para que un reintento idéntico del POST de pagos
    # devuelva el mismo registro en lugar de duplicar el cobro. Se guarda por
    # reservación (el endpoint es /reservaciones/<id>/pagos/).
    idempotency_key = models.CharField(
        max_length=64, null=True, blank=True, editable=False,
        help_text='Clave de idempotencia enviada por el cliente (Idempotency-Key).',
    )

    class Meta:
        db_table = 'pagos'
        verbose_name = 'Pago'
        verbose_name_plural = 'Pagos'
        indexes = [
            # P2-2: consultas de caja/reportes por rango de fecha_hora.
            models.Index(fields=['fecha_hora'], name='idx_pago_fecha_hora'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['id_reservacion', 'idempotency_key'],
                condition=Q(idempotency_key__isnull=False),
                name='uniq_pago_idempotency_key_por_reserva',
            ),
            CheckConstraint(
                name='check_pago_monto_positivo',
                condition=Q(monto__gt=0),
            ),
        ]

    def save(self, *args, **kwargs):
        # Defensa en la capa de modelo: aunque un pago se cree o modifique
        # fuera de los servicios, no puede tocar una jornada ya cerrada.
        from django.utils import timezone

        from apps.bitacora.caja import validar_caja_abierta

        validar_caja_abierta(self.fecha_hora or timezone.localdate())
        super().save(*args, **kwargs)
