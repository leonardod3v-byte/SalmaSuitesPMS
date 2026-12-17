from rest_framework import serializers

class PagoDiarioSerializer(serializers.Serializer):
    hora = serializers.TimeField()
    reserva_id = serializers.IntegerField()
    huesped = serializers.CharField()
    metodo_pago = serializers.CharField()
    numero_referencia = serializers.CharField()
    monto = serializers.DecimalField(max_digits=10, decimal_places=2)

class ResumenDiarioSerializer(serializers.Serializer):
    total_general = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_efectivo = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_tarjeta = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_pago_movil = serializers.DecimalField(max_digits=10, decimal_places=2)
    cantidad_transacciones = serializers.IntegerField()
    cerrado = serializers.BooleanField()
    detalle = PagoDiarioSerializer(many=True)

class IngresoPeriodoSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    total = serializers.DecimalField(max_digits=10, decimal_places=2)
    efectivo = serializers.DecimalField(max_digits=10, decimal_places=2)
    tarjeta = serializers.DecimalField(max_digits=10, decimal_places=2)
    pago_movil = serializers.DecimalField(max_digits=10, decimal_places=2)


class TotalesEstadoCuentaEmpresasSerializer(serializers.Serializer):
    cantidad_reservas = serializers.IntegerField()
    monto_total_final = serializers.DecimalField(max_digits=14, decimal_places=2)
    monto_pagado = serializers.DecimalField(max_digits=14, decimal_places=2)
    saldo_pendiente = serializers.DecimalField(max_digits=14, decimal_places=2)


class ReservaEstadoCuentaEmpresaSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    estado = serializers.CharField()
    modalidad_pago = serializers.CharField()
    fecha_entrada = serializers.DateField()
    fecha_salida = serializers.DateField()
    huesped = serializers.CharField()
    monto_total_final = serializers.DecimalField(max_digits=14, decimal_places=2)
    monto_pagado = serializers.DecimalField(max_digits=14, decimal_places=2)
    saldo_pendiente = serializers.DecimalField(max_digits=14, decimal_places=2)


class GrupoEstadoCuentaEmpresaSerializer(serializers.Serializer):
    id_empresa = serializers.IntegerField(allow_null=True)
    nombre = serializers.CharField()
    rif = serializers.CharField(allow_blank=True)
    cantidad_reservas = serializers.IntegerField()
    monto_total_final = serializers.DecimalField(max_digits=14, decimal_places=2)
    monto_pagado = serializers.DecimalField(max_digits=14, decimal_places=2)
    saldo_pendiente = serializers.DecimalField(max_digits=14, decimal_places=2)
    reservas = ReservaEstadoCuentaEmpresaSerializer(many=True)


class EstadoCuentaEmpresasSerializer(serializers.Serializer):
    totales = TotalesEstadoCuentaEmpresasSerializer()
    empresas = GrupoEstadoCuentaEmpresaSerializer(many=True)