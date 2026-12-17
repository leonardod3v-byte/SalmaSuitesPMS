"""Saneamiento previo a VALIDATE CONSTRAINT de saldo_pendiente >= 0 (P1-3/P2-2).

Las reservas con ``saldo_pendiente < 0`` son sobrepagos históricos: el dinero
cobrado (y la caja) es correcto, pero el saldo debe quedar en cero. El comando
es dry-run por defecto; con ``--apply`` fija ``saldo_pendiente = 0.00`` sin
tocar ``monto_pagado`` ni los ``Pago``, y registra la corrección en
``ActividadLog``. Con ``--validar`` (junto a ``--apply``) ejecuta
``VALIDATE CONSTRAINT`` en PostgreSQL.
"""

from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.bitacora.models import ActividadLog
from apps.reservaciones.models import Reservacion
from apps.usuarios.models import User


class Command(BaseCommand):
    help = (
        'Detecta/sanea reservaciones con saldo_pendiente negativo y, '
        'opcionalmente, valida check_reservacion_saldo_pendiente_no_negativo.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Aplica el saneamiento (sin esta bandera solo informa).',
        )
        parser.add_argument(
            '--usuario',
            type=str,
            default='',
            help='Username que se registra en ActividadLog al aplicar.',
        )
        parser.add_argument(
            '--validar',
            action='store_true',
            help='Tras sanear, ejecuta VALIDATE CONSTRAINT (solo PostgreSQL).',
        )

    def handle(self, *args, **options):
        aplicar = options['apply']
        validar = options['validar']

        reservas = list(
            Reservacion.objects
            .filter(saldo_pendiente__lt=0)
            .select_related('id_huesped_titular')
            .order_by('id')
        )

        if not reservas:
            self.stdout.write(
                self.style.SUCCESS(
                    'No hay reservaciones con saldo_pendiente negativo.'
                )
            )
            if validar:
                self._validar_constraint()
            return

        self.stdout.write(
            f'Reservaciones con saldo_pendiente negativo: {len(reservas)}'
        )
        for reserva in reservas:
            titular = reserva.id_huesped_titular
            self.stdout.write(
                f'  - Reserva #{reserva.id} ({reserva.estado}, '
                f'{reserva.modalidad_pago}): total_final=${reserva.monto_total_final}, '
                f'pagado=${reserva.monto_pagado}, saldo=${reserva.saldo_pendiente} '
                f'(sobrepago ${abs(reserva.saldo_pendiente)}); titular={titular}'
            )

        if not aplicar:
            self.stdout.write(
                self.style.WARNING(
                    'Modo dry-run: no se modificó nada. Para sanear use '
                    '--apply --usuario <username> (y opcionalmente --validar).'
                )
            )
            if validar:
                self.stderr.write(
                    'No se ejecuta VALIDATE CONSTRAINT mientras existan saldos '
                    'negativos sin sanear.'
                )
            return

        username = (options.get('usuario') or '').strip()
        if not username:
            raise CommandError(
                'Debe indicar --usuario <username> para auditar el saneamiento.'
            )
        try:
            usuario = User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError(f'El usuario "{username}" no existe.')

        corregidas = 0
        for reserva in reservas:
            with transaction.atomic():
                actual = (
                    Reservacion.objects
                    .select_for_update()
                    .filter(pk=reserva.pk, saldo_pendiente__lt=0)
                    .first()
                )
                if actual is None:
                    continue
                saldo_anterior = actual.saldo_pendiente
                actual.saldo_pendiente = Decimal('0.00')
                actual.save(update_fields=['saldo_pendiente'])
                ActividadLog.objects.create(
                    tipo='Otra',
                    descripcion=(
                        f'Saneamiento de saldo negativo en reserva #{actual.id}: '
                        f'saldo_pendiente ${saldo_anterior} -> $0.00 '
                        f'(sobrepago histórico ${abs(saldo_anterior)}). '
                        'No se alteran monto_pagado ni los pagos de caja. '
                        f'Fecha de saneamiento: {timezone.localdate().isoformat()}.'
                    ),
                    id_usuario=usuario,
                    id_referencia=f'Reserva-{actual.id}',
                )
                corregidas += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Saneadas {corregidas} reservación(es); '
                'saldo_pendiente fijado en 0.00.'
            )
        )

        if validar:
            self._validar_constraint()

    def _validar_constraint(self):
        if connection.vendor != 'postgresql':
            self.stdout.write(
                'VALIDATE CONSTRAINT solo aplica a PostgreSQL; '
                f'omitido en "{connection.vendor}".'
            )
            return
        with connection.cursor() as cursor:
            cursor.execute(
                'ALTER TABLE reservaciones VALIDATE CONSTRAINT '
                'check_reservacion_saldo_pendiente_no_negativo'
            )
        self.stdout.write(
            self.style.SUCCESS(
                'Constraint check_reservacion_saldo_pendiente_no_negativo validada.'
            )
        )
