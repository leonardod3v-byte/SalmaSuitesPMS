from decimal import Decimal

from rest_framework import serializers

from apps.huespedes.models import Huesped

from .models import Consumo, Pago, Reservacion, ReservacionHuespedes


class HuespedBasicoSerializer(serializers.ModelSerializer):
    ocupacion_nombre = serializers.SerializerMethodField()
    ocupacion_color = serializers.SerializerMethodField()

    class Meta:
        model = Huesped
        fields = [
            'id', 'tipo_documento', 'numero_documento', 'nombres', 'apellidos',
            'fecha_nacimiento', 'edad', 'nacionalidad', 'estado_civil',
            'telefono', 'email', 'direccion', 'alergias',
            'ocupacion_nombre', 'ocupacion_color',
        ]

    def get_ocupacion_nombre(self, obj):
        return obj.ocupacion.nombre if obj.ocupacion else None

    def get_ocupacion_color(self, obj):
        return obj.ocupacion.color if obj.ocupacion else None


class ReservacionHuespedesSerializer(serializers.ModelSerializer):
    huesped_detalle = HuespedBasicoSerializer(source='id_huesped', read_only=True)

    class Meta:
        model = ReservacionHuespedes
        fields = ['id', 'id_huesped', 'rol', 'huesped_detalle']


class ReservacionSerializer(serializers.ModelSerializer):
    habitacion_numero = serializers.CharField(source='id_habitacion.numero', read_only=True)
    habitacion_tipo = serializers.CharField(source='id_habitacion.categoria_tipo', read_only=True)
    huesped_nombre = serializers.SerializerMethodField(read_only=True)
    huesped_documento = serializers.SerializerMethodField(read_only=True)
    huesped_titular_detalle = HuespedBasicoSerializer(source='id_huesped_titular', read_only=True)

    ocupacion_nombre = serializers.SerializerMethodField(read_only=True)
    ocupacion_color = serializers.SerializerMethodField(read_only=True)

    empresa_nombre = serializers.CharField(source='id_empresa.nombre', read_only=True, default=None)
    empresa_rif = serializers.CharField(source='id_empresa.rif', read_only=True, default=None)

    acompanantes = serializers.SerializerMethodField()

    class Meta:
        model = Reservacion
        fields = [
            'id', 'id_huesped_titular', 'id_habitacion', 'id_empresa',
            'fecha_entrada', 'fecha_salida', 'numero_noches', 'total_habitacion',
            'estado', 'modalidad_pago', 'metodo_pago_inicial', 'numero_referencia_inicial',
            'requiere_factura', 'acta', 'motivo_cancelacion',
            'monto_total_consumos', 'monto_total_final', 'monto_pagado', 'saldo_pendiente',
            'monto_reembolso',
            'fecha_checkin_real', 'fecha_checkout_real',
            'habitacion_numero', 'habitacion_tipo',
            'huesped_nombre', 'huesped_documento', 'huesped_titular_detalle',
            'ocupacion_nombre', 'ocupacion_color',
            'empresa_nombre', 'empresa_rif',
            'acompanantes',
        ]
        read_only_fields = [
            'numero_noches', 'total_habitacion', 'monto_total_consumos',
            'monto_total_final', 'monto_pagado', 'saldo_pendiente',
            'monto_reembolso',
            'fecha_checkin_real', 'fecha_checkout_real'
        ]

    def get_huesped_nombre(self, obj):
        return f"{obj.id_huesped_titular.nombres} {obj.id_huesped_titular.apellidos}"

    def get_huesped_documento(self, obj):
        return f"{obj.id_huesped_titular.tipo_documento}-{obj.id_huesped_titular.numero_documento}"

    def get_ocupacion_nombre(self, obj):
        if obj.id_huesped_titular and obj.id_huesped_titular.ocupacion:
            return obj.id_huesped_titular.ocupacion.nombre
        return "Sin Ocupación"

    def get_ocupacion_color(self, obj):
        if obj.id_huesped_titular and obj.id_huesped_titular.ocupacion:
            return obj.id_huesped_titular.ocupacion.color
        return "#9E9E9E"

    def get_acompanantes(self, obj):
        # El listado usa Prefetch(to_attr=...) para resolver los acompañantes
        # en una sola consulta; el detalle individual cae al queryset normal.
        acompanantes = getattr(obj, 'acompanantes_filtrados', None)
        if acompanantes is None:
            acompanantes = obj.huespedes_secundarios.filter(
                rol='Acompañante'
            ).select_related('id_huesped__ocupacion')
        return ReservacionHuespedesSerializer(acompanantes, many=True).data


class NullableIntegerField(serializers.IntegerField):
    """Entero que acepta ``''``/``null`` como ``None`` (formularios vacíos)."""

    def to_internal_value(self, data):
        if data in ('', None):
            return None
        return super().to_internal_value(data)


class ReservacionCreateSerializer(serializers.Serializer):
    """Contrato de entrada de ``POST /api/reservaciones/``.

    Valida tipos antes de tocar la base de datos: un ``monto_abonado``
    omitido usa ``Decimal('0.00')`` (P1-1) y el método de pago es obligatorio
    para Contado/Abono (P1-2).
    """

    id_huesped_titular = serializers.IntegerField(min_value=1)
    id_habitacion = serializers.IntegerField(min_value=1)
    id_empresa = NullableIntegerField(
        required=False, allow_null=True, default=None, min_value=1
    )
    fecha_entrada = serializers.DateField()
    fecha_salida = serializers.DateField()
    modalidad_pago = serializers.ChoiceField(
        choices=Reservacion.MODALIDAD_PAGO, default='Contado'
    )
    requiere_factura = serializers.BooleanField(required=False, default=False)
    acompanantes = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
    )
    metodo_pago_inicial = serializers.ChoiceField(
        choices=Reservacion.METODO_PAGO, required=False, allow_null=True
    )
    numero_referencia_inicial = serializers.CharField(
        required=False, allow_blank=True, default=''
    )
    monto_abonado = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        default=Decimal('0.00'),
        min_value=Decimal('0.00'),
    )
    # Alternativa al header ``Idempotency-Key``; el header tiene prioridad.
    idempotency_key = serializers.CharField(
        required=False, allow_blank=True, max_length=64, default=''
    )

    def validate(self, attrs):
        if attrs['fecha_entrada'] >= attrs['fecha_salida']:
            raise serializers.ValidationError({
                'fecha_salida': 'La fecha de salida debe ser posterior a la de entrada.'
            })

        modalidad = attrs['modalidad_pago']
        if modalidad in ('Contado', 'Abono') and not attrs.get('metodo_pago_inicial'):
            raise serializers.ValidationError({
                'metodo_pago_inicial': 'El método de pago es obligatorio para Contado y Abono.'
            })

        if modalidad != 'Abono':
            attrs['monto_abonado'] = Decimal('0.00')

        acompanantes = attrs.get('acompanantes') or []
        if len(set(acompanantes)) != len(acompanantes):
            raise serializers.ValidationError({
                'acompanantes': 'No se puede repetir un acompañante.'
            })
        if attrs['id_huesped_titular'] in acompanantes:
            raise serializers.ValidationError({
                'acompanantes': 'El titular no puede registrarse como acompañante.'
            })

        return attrs


class CheckInSerializer(serializers.Serializer):
    acompanantes_extra = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
    )


class ConsumoCreateSerializer(serializers.Serializer):
    tipo_consumo = serializers.ChoiceField(choices=Consumo.TIPO_CONSUMO)
    descripcion = serializers.CharField(required=False, allow_blank=True, default='')
    cantidad = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal('0.01')
    )
    precio_unitario = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal('0.00')
    )
    producto_id = serializers.IntegerField(
        required=False, allow_null=True, min_value=1
    )


class PagoCreateSerializer(serializers.Serializer):
    monto = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal('0.01')
    )
    metodo_pago = serializers.ChoiceField(choices=Pago.METODO_PAGO)
    numero_referencia = serializers.CharField(required=False, allow_blank=True, default='')
    # Alternativa al header ``Idempotency-Key`` para clientes que no pueden
    # fijar cabeceras (por ejemplo integraciones sencillas). El header tiene
    # prioridad si llegan ambos.
    idempotency_key = serializers.CharField(
        required=False, allow_blank=True, max_length=64, default=''
    )


class ConsumoSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source='producto.nombre', read_only=True, default=None)
    producto_precio = serializers.CharField(source='producto.precio_venta', read_only=True, default=None)

    class Meta:
        model = Consumo
        fields = '__all__'
        read_only_fields = ['total']


class PagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Pago
        fields = '__all__'
