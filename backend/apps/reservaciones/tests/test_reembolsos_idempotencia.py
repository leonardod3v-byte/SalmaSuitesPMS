from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bitacora.caja import calcular_totales_pagos
from apps.bitacora.models import ActividadLog
from apps.bitacora.services import realizar_cierre_caja
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reservaciones import services
from apps.reservaciones.models import Pago, Reservacion
from apps.usuarios.models import User


class BasePagosTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.usuario = User.objects.create_user(
            username='recepcion',
            password='secreto123',
            role='admin',
        )
        self.huesped = Huesped.objects.create(
            tipo_documento='V',
            numero_documento='12345678',
            nombres='Ana',
            apellidos='Pérez',
            fecha_nacimiento=date(1990, 1, 1),
            nacionalidad='Venezolana',
            estado_civil='Soltero',
            telefono='04140000000',
        )
        self.habitacion = Habitacion.objects.create(
            numero='101',
            piso=1,
            cantidad_camas=1,
            capacidad_maxima=2,
            categoria_tipo='Matrimonial',
            precio_por_noche=Decimal('100.00'),
        )
        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.usuario)

    def _crear_reserva(
        self,
        noches=1,
        modalidad='Contado',
        monto_abonado=Decimal('0.00'),
        inicio=None,
    ):
        inicio = inicio or self.hoy
        return services.crear_reservacion(
            id_huesped_titular=self.huesped.id,
            id_habitacion=self.habitacion.id,
            id_empresa=None,
            fecha_entrada=inicio,
            fecha_salida=inicio + timedelta(days=noches),
            modalidad_pago=modalidad,
            metodo_pago_inicial='Efectivo',
            monto_abonado=monto_abonado,
            usuario=self.usuario,
        )

    def _retrasar_checkin(self, reserva, dias):
        Reservacion.objects.filter(pk=reserva.pk).update(
            fecha_checkin_real=timezone.now() - timedelta(days=dias)
        )
        reserva.refresh_from_db()


class ReembolsosCancelacionTests(BasePagosTests):
    """P0-8: la cancelación calcula, registra y audita el reembolso."""

    def test_cancelar_confirmada_reembolsa_lo_pagado(self):
        reserva = self._crear_reserva(noches=1, modalidad='Contado')

        cancelada = services.cancelar_reservacion(
            reserva.id, 'Cambio de planes', usuario=self.usuario
        )

        self.assertEqual(cancelada.estado, 'Cancelada')
        self.assertEqual(cancelada.monto_reembolso, Decimal('100.00'))
        self.assertEqual(cancelada.monto_total_final, Decimal('0.00'))
        self.assertEqual(cancelada.saldo_pendiente, Decimal('0.00'))
        # El total original de la estancia se conserva como snapshot.
        self.assertEqual(cancelada.total_habitacion, Decimal('100.00'))
        # El reembolso no crea ni modifica pagos: la caja sigue igual (NH-2).
        self.assertEqual(Pago.objects.count(), 1)
        self.assertEqual(calcular_totales_pagos(self.hoy)['total_general'], Decimal('100.00'))
        self.assertTrue(
            ActividadLog.objects.filter(
                tipo='Reembolso', id_referencia=f'Reserva-{reserva.id}'
            ).exists()
        )

    def test_cancelar_confirmada_no_reembolsa_consumos(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('40.00')
        )
        services.agregar_consumo(
            reserva.id,
            'Minibar',
            'Agua',
            Decimal('2.00'),
            Decimal('10.00'),
            usuario=self.usuario,
        )

        cancelada = services.cancelar_reservacion(
            reserva.id, 'Cancelación', usuario=self.usuario
        )

        # Sin check-in no hay noches que cobrar; los consumos ya servidos sí.
        self.assertEqual(cancelada.monto_total_final, Decimal('20.00'))
        self.assertEqual(cancelada.monto_reembolso, Decimal('20.00'))
        self.assertEqual(cancelada.saldo_pendiente, Decimal('0.00'))

    def test_cancelar_en_curso_mismo_dia_no_cobra_noches(self):
        reserva = self._crear_reserva(noches=1, modalidad='Contado')
        services.realizar_checkin(reserva.id, self.usuario)
        services.agregar_consumo(
            reserva.id,
            'Minibar',
            'Agua',
            Decimal('2.00'),
            Decimal('10.00'),
            usuario=self.usuario,
        )

        cancelada = services.cancelar_reservacion(
            reserva.id, 'Salida anticipada', usuario=self.usuario
        )

        # Check-in el mismo día: 0 noches disfrutadas; solo consumos.
        self.assertEqual(cancelada.monto_total_final, Decimal('20.00'))
        self.assertEqual(cancelada.monto_reembolso, Decimal('80.00'))
        self.assertEqual(cancelada.saldo_pendiente, Decimal('0.00'))

    def test_cancelar_en_curso_cobra_noches_disfrutadas(self):
        reserva = self._crear_reserva(noches=3, modalidad='Contado')
        services.realizar_checkin(reserva.id, self.usuario)
        self._retrasar_checkin(reserva, dias=2)
        services.agregar_consumo(
            reserva.id,
            'Restaurante',
            'Cena',
            Decimal('1.00'),
            Decimal('30.00'),
            usuario=self.usuario,
        )

        cancelada = services.cancelar_reservacion(
            reserva.id, 'Salida anticipada', usuario=self.usuario
        )

        # 2 noches x $100 + $30 de consumos = $230. Pagó $300.
        self.assertEqual(cancelada.monto_total_final, Decimal('230.00'))
        self.assertEqual(cancelada.monto_reembolso, Decimal('70.00'))
        self.assertEqual(cancelada.saldo_pendiente, Decimal('0.00'))

    def test_cancelar_en_curso_con_deuda_conserva_saldo_sin_reembolso(self):
        reserva = self._crear_reserva(
            noches=3, modalidad='Abono', monto_abonado=Decimal('20.00')
        )
        services.realizar_checkin(reserva.id, self.usuario)
        self._retrasar_checkin(reserva, dias=2)
        services.agregar_consumo(
            reserva.id,
            'Restaurante',
            'Cena',
            Decimal('1.00'),
            Decimal('30.00'),
            usuario=self.usuario,
        )

        cancelada = services.cancelar_reservacion(
            reserva.id, 'Salida anticipada', usuario=self.usuario
        )

        self.assertEqual(cancelada.monto_total_final, Decimal('230.00'))
        self.assertEqual(cancelada.monto_reembolso, Decimal('0.00'))
        self.assertEqual(cancelada.saldo_pendiente, Decimal('210.00'))

    def test_api_resumen_cancelacion_previsualiza_sin_mutar(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('40.00')
        )
        services.agregar_consumo(
            reserva.id,
            'Minibar',
            'Agua',
            Decimal('2.00'),
            Decimal('10.00'),
            usuario=self.usuario,
        )

        respuesta = self.cliente.get(
            reverse('resumen_cancelacion', args=[reserva.id])
        )

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.assertEqual(respuesta.data['cargos_efectivos'], '20.00')
        self.assertEqual(respuesta.data['monto_reembolso'], '20.00')
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, 'Confirmada')
        self.assertEqual(reserva.monto_reembolso, Decimal('0.00'))

    def test_api_cancelar_expone_el_reembolso(self):
        reserva = self._crear_reserva(noches=1, modalidad='Contado')

        respuesta = self.cliente.post(
            reverse('cancelar_reservacion', args=[reserva.id]),
            {'motivo': 'Cambio de planes'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.assertEqual(respuesta.data['estado'], 'Cancelada')
        self.assertEqual(respuesta.data['monto_reembolso'], '100.00')
        self.assertEqual(respuesta.data['saldo_pendiente'], '0.00')


class IdempotenciaPagosTests(BasePagosTests):
    """P0-6: un reintento idéntico del POST de pagos no duplica el cobro."""

    def test_reintento_con_misma_clave_devuelve_el_mismo_pago(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('10.00')
        )

        primero = services.registrar_pago_extra(
            reserva.id, Decimal('40.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-1',
        )
        segundo = services.registrar_pago_extra(
            reserva.id, Decimal('40.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-1',
        )

        self.assertEqual(primero.pk, segundo.pk)
        self.assertTrue(getattr(segundo, 'idempotent_replay', False))
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 2)  # abono + extra
        reserva.refresh_from_db()
        self.assertEqual(reserva.monto_pagado, Decimal('50.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('50.00'))
        self.assertEqual(
            ActividadLog.objects.filter(tipo='Pago', id_referencia=f'Pago-{primero.id}').count(),
            1,
        )

    def test_misma_clave_con_payload_distinto_es_rechazada(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('10.00')
        )
        services.registrar_pago_extra(
            reserva.id, Decimal('40.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-2',
        )

        with self.assertRaisesMessage(ValidationError, 'pago diferente'):
            services.registrar_pago_extra(
                reserva.id, Decimal('30.00'), 'Efectivo',
                usuario=self.usuario, idempotency_key='pago-2',
            )

        reserva.refresh_from_db()
        self.assertEqual(reserva.monto_pagado, Decimal('50.00'))
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 2)

    def test_claves_distintas_crean_pagos_distintos(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )

        services.registrar_pago_extra(
            reserva.id, Decimal('20.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-a',
        )
        services.registrar_pago_extra(
            reserva.id, Decimal('30.00'), 'Tarjeta',
            usuario=self.usuario, idempotency_key='pago-b',
        )

        reserva.refresh_from_db()
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 2)
        self.assertEqual(reserva.monto_pagado, Decimal('50.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('50.00'))

    def test_sin_clave_se_mantiene_el_comportamiento_actual(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )

        services.registrar_pago_extra(
            reserva.id, Decimal('20.00'), 'Efectivo', usuario=self.usuario
        )
        services.registrar_pago_extra(
            reserva.id, Decimal('20.00'), 'Efectivo', usuario=self.usuario
        )

        reserva.refresh_from_db()
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 2)
        self.assertEqual(reserva.monto_pagado, Decimal('40.00'))

    def test_api_reintento_con_header_devuelve_200_y_no_duplica(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )
        url = reverse('pagos_reservacion', args=[reserva.id])
        payload = {'monto': '40.00', 'metodo_pago': 'Efectivo', 'numero_referencia': ''}

        primera = self.cliente.post(
            url, payload, format='json', HTTP_IDEMPOTENCY_KEY='api-pago-1'
        )
        segunda = self.cliente.post(
            url, payload, format='json', HTTP_IDEMPOTENCY_KEY='api-pago-1'
        )

        self.assertEqual(primera.status_code, 201, primera.data)
        self.assertEqual(segunda.status_code, 200, segunda.data)
        self.assertEqual(primera.data['id'], segunda.data['id'])
        self.assertEqual(segunda['Idempotent-Replayed'], 'true')
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 1)
        reserva.refresh_from_db()
        self.assertEqual(reserva.saldo_pendiente, Decimal('60.00'))

    def test_api_clave_en_body_como_alternativa_al_header(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )
        url = reverse('pagos_reservacion', args=[reserva.id])
        payload = {
            'monto': '40.00',
            'metodo_pago': 'Efectivo',
            'idempotency_key': 'body-key-1',
        }

        primera = self.cliente.post(url, payload, format='json')
        segunda = self.cliente.post(url, payload, format='json')

        self.assertEqual(primera.status_code, 201, primera.data)
        self.assertEqual(segunda.status_code, 200, segunda.data)
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 1)

    def test_api_clave_demasiado_larga_devuelve_400(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )

        respuesta = self.cliente.post(
            reverse('pagos_reservacion', args=[reserva.id]),
            {'monto': '40.00', 'metodo_pago': 'Efectivo'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='x' * 65,
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 0)

    def test_cierre_de_caja_sigue_bloqueando_el_primer_pago(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )
        realizar_cierre_caja(self.hoy, self.usuario)

        respuesta = self.cliente.post(
            reverse('pagos_reservacion', args=[reserva.id]),
            {'monto': '40.00', 'metodo_pago': 'Efectivo'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='api-pago-cerrado',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('cerrada', respuesta.data['error'])
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 0)

    def test_replay_tras_cierre_de_caja_no_escribe_nada(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )
        pago = services.registrar_pago_extra(
            reserva.id, Decimal('40.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-antes-cierre',
        )
        realizar_cierre_caja(self.hoy, self.usuario)

        # El reintento del cliente devuelve el pago original sin crear nada:
        # no vulnera el bloqueo de caja porque no hay escritura.
        replay = services.registrar_pago_extra(
            reserva.id, Decimal('40.00'), 'Efectivo',
            usuario=self.usuario, idempotency_key='pago-antes-cierre',
        )

        self.assertEqual(replay.pk, pago.pk)
        self.assertTrue(getattr(replay, 'idempotent_replay', False))
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 1)

    def test_restriccion_de_bd_impide_duplicar_clave(self):
        reserva = self._crear_reserva(
            noches=1, modalidad='Abono', monto_abonado=Decimal('0.00')
        )

        Pago.objects.create(
            id_reservacion=reserva,
            monto=Decimal('10.00'),
            metodo_pago='Efectivo',
            id_usuario=self.usuario,
            idempotency_key='repetida',
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pago.objects.create(
                    id_reservacion=reserva,
                    monto=Decimal('10.00'),
                    metodo_pago='Efectivo',
                    id_usuario=self.usuario,
                    idempotency_key='repetida',
                )

        self.assertEqual(
            Pago.objects.filter(
                id_reservacion=reserva, idempotency_key='repetida'
            ).count(),
            1,
        )
