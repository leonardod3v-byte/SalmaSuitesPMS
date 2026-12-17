from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bitacora.models import ActividadLog
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reservaciones import services
from apps.reservaciones.models import Pago, Reservacion
from apps.usuarios.models import User


class IdempotenciaCreacionReservaTests(TestCase):
    """P0-6: POST /api/reservaciones/ reutiliza la reserva ante reintentos."""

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

    def _payload(self, **extra):
        data = {
            'id_huesped_titular': self.huesped.id,
            'id_habitacion': self.habitacion.id,
            'fecha_entrada': (self.hoy + timedelta(days=1)).isoformat(),
            'fecha_salida': (self.hoy + timedelta(days=3)).isoformat(),
            'modalidad_pago': 'Contado',
            'metodo_pago_inicial': 'Efectivo',
            'requiere_factura': False,
            'acompanantes': [],
            'numero_referencia_inicial': '',
            'monto_abonado': '0.00',
        }
        data.update(extra)
        return data

    def _post(self, payload, key=None, body_key=None):
        if body_key is not None:
            payload = {**payload, 'idempotency_key': body_key}
        extra = {'HTTP_IDEMPOTENCY_KEY': key} if key is not None else {}
        return self.cliente.post(
            reverse('lista_reservaciones'), payload, format='json', **extra
        )

    def test_reintento_contado_devuelve_misma_reserva_y_pago(self):
        payload = self._payload()
        primera = self._post(payload, key='crear-reserva-001')

        self.assertEqual(primera.status_code, 201, primera.data)
        self.assertNotIn('Idempotent-Replayed', primera)

        segunda = self._post(payload, key='crear-reserva-001')

        self.assertEqual(segunda.status_code, 200, segunda.data)
        self.assertEqual(segunda['Idempotent-Replayed'], 'true')
        self.assertEqual(primera.data['id'], segunda.data['id'])
        self.assertEqual(Reservacion.objects.count(), 1)
        self.assertEqual(Pago.objects.count(), 1)
        pago = Pago.objects.get()
        self.assertEqual(pago.idempotency_key, 'crear-reserva-001')
        self.assertEqual(pago.monto, Decimal('200.00'))
        self.assertEqual(
            ActividadLog.objects.filter(tipo='Creación Reserva').count(), 1
        )

    def test_reintento_abono_no_duplica_pago_inicial(self):
        payload = self._payload(modalidad_pago='Abono', monto_abonado='40.00')

        primera = self._post(payload, key='crear-abono-001')
        segunda = self._post(payload, key='crear-abono-001')

        self.assertEqual(primera.status_code, 201, primera.data)
        self.assertEqual(segunda.status_code, 200, segunda.data)
        self.assertEqual(Reservacion.objects.count(), 1)
        pago = Pago.objects.get()
        self.assertEqual(pago.monto, Decimal('40.00'))
        self.assertEqual(pago.idempotency_key, 'crear-abono-001')
        reserva = Reservacion.objects.get()
        self.assertEqual(reserva.monto_pagado, Decimal('40.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('160.00'))

    def test_misma_clave_con_payload_distinto_devuelve_400(self):
        self._post(self._payload(), key='crear-conflicto-001')

        respuesta = self._post(
            self._payload(requiere_factura=True), key='crear-conflicto-001'
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('diferente', respuesta.data['error'])
        self.assertEqual(Reservacion.objects.count(), 1)
        self.assertEqual(Pago.objects.count(), 1)

    def test_clave_en_body_como_alternativa_al_header(self):
        payload = self._payload()

        primera = self._post(payload, body_key='crear-body-001')
        segunda = self._post(payload, body_key='crear-body-001')

        self.assertEqual(primera.status_code, 201, primera.data)
        self.assertEqual(segunda.status_code, 200, segunda.data)
        self.assertEqual(primera.data['id'], segunda.data['id'])
        self.assertEqual(Reservacion.objects.count(), 1)

    def test_sin_clave_mantiene_comportamiento_normal(self):
        respuesta = self._post(self._payload())
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertIsNone(Reservacion.objects.get().idempotency_key)

    def test_recalculo_no_deja_saldo_negativo_ante_sobrepago_historico(self):
        reserva = services.crear_reservacion(
            id_huesped_titular=self.huesped.id,
            id_habitacion=self.habitacion.id,
            id_empresa=None,
            fecha_entrada=self.hoy + timedelta(days=1),
            fecha_salida=self.hoy + timedelta(days=2),
            modalidad_pago='Abono',
            metodo_pago_inicial='Efectivo',
            monto_abonado=Decimal('40.00'),
            usuario=self.usuario,
        )
        Reservacion.objects.filter(pk=reserva.pk).update(
            monto_pagado=Decimal('150.00')
        )
        reserva.refresh_from_db()

        services.agregar_consumo(
            reserva.id,
            'Minibar',
            'Agua',
            Decimal('1.00'),
            Decimal('10.00'),
            usuario=self.usuario,
        )
        reserva.refresh_from_db()

        self.assertEqual(reserva.monto_total_final, Decimal('110.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('0.00'))
