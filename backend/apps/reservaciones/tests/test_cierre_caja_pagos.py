from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bitacora.caja import calcular_totales_pagos
from apps.bitacora.models import CierreCaja
from apps.bitacora.services import realizar_cierre_caja
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reportes.pdf_services import generar_cierre_caja_pdf
from apps.reservaciones.models import Pago, Reservacion
from apps.reservaciones.services import crear_reservacion, registrar_pago_extra
from apps.usuarios.models import User


class CierreCajaPagosTests(TestCase):
    """Integridad de caja (NH-2): los pagos no pueden tocar una jornada cerrada."""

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

    def _crear_reserva(self, modalidad='Abono'):
        return Reservacion.objects.create(
            id_huesped_titular=self.huesped,
            id_habitacion=self.habitacion,
            fecha_entrada=self.hoy,
            fecha_salida=self.hoy + timedelta(days=1),
            numero_noches=1,
            total_habitacion=Decimal('100.00'),
            estado='Confirmada',
            modalidad_pago=modalidad,
            precio_noche_aplicado=Decimal('100.00'),
            monto_total_final=Decimal('100.00'),
            monto_pagado=Decimal('0.00'),
            saldo_pendiente=Decimal('100.00'),
        )

    def _cerrar_caja(self):
        return realizar_cierre_caja(self.hoy, self.usuario)

    def _crear_pagos(self, reserva):
        for monto, metodo in (
            ('40.00', 'Efectivo'),
            ('30.00', 'Tarjeta'),
            ('20.00', 'PagoMovil'),
        ):
            Pago.objects.create(
                id_reservacion=reserva,
                monto=Decimal(monto),
                metodo_pago=metodo,
                id_usuario=self.usuario,
            )

    def test_totales_de_pagos_en_una_sola_consulta(self):
        reserva = self._crear_reserva()
        self._crear_pagos(reserva)

        with self.assertNumQueries(1):
            totales = calcular_totales_pagos(self.hoy)

        self.assertEqual(totales['total_efectivo'], Decimal('40.00'))
        self.assertEqual(totales['total_tarjeta'], Decimal('30.00'))
        self.assertEqual(totales['total_pago_movil'], Decimal('20.00'))
        self.assertEqual(totales['total_general'], Decimal('90.00'))

    def test_cierre_y_pdf_mantienen_los_mismos_totales(self):
        reserva = self._crear_reserva()
        self._crear_pagos(reserva)

        cierre = self._cerrar_caja()
        self.assertEqual(cierre.total_efectivo, Decimal('40.00'))
        self.assertEqual(cierre.total_tarjeta, Decimal('30.00'))
        self.assertEqual(cierre.total_pago_movil, Decimal('20.00'))
        self.assertEqual(cierre.total_general, Decimal('90.00'))

        pdf = generar_cierre_caja_pdf(self.hoy)
        self.assertTrue(pdf.getvalue().startswith(b'%PDF'))

    def test_pago_extra_permitido_con_caja_abierta(self):
        reserva = self._crear_reserva()

        pago = registrar_pago_extra(
            reserva.id,
            Decimal('40.00'),
            'Efectivo',
            usuario=self.usuario,
        )

        self.assertIsNotNone(pago.pk)
        self.assertEqual(Pago.objects.count(), 1)
        reserva.refresh_from_db()
        self.assertEqual(reserva.monto_pagado, Decimal('40.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('60.00'))

    def test_pago_inicial_permitido_con_caja_abierta(self):
        reserva = crear_reservacion(
            id_huesped_titular=self.huesped.id,
            id_habitacion=self.habitacion.id,
            id_empresa=None,
            fecha_entrada=self.hoy,
            fecha_salida=self.hoy + timedelta(days=1),
            modalidad_pago='Contado',
            metodo_pago_inicial='Efectivo',
            usuario=self.usuario,
        )

        self.assertEqual(Pago.objects.count(), 1)
        self.assertEqual(reserva.monto_pagado, Decimal('100.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('0.00'))

    def test_pago_extra_rechazado_tras_cierre_de_caja(self):
        reserva = self._crear_reserva()
        self._cerrar_caja()

        with self.assertRaisesMessage(ValidationError, 'ya está cerrada'):
            registrar_pago_extra(
                reserva.id,
                Decimal('10.00'),
                'Efectivo',
                usuario=self.usuario,
            )

        self.assertEqual(Pago.objects.count(), 0)
        reserva.refresh_from_db()
        self.assertEqual(reserva.saldo_pendiente, Decimal('100.00'))

    def test_pago_inicial_rechazado_tras_cierre_de_caja(self):
        self._cerrar_caja()

        with self.assertRaisesMessage(ValidationError, 'ya está cerrada'):
            crear_reservacion(
                id_huesped_titular=self.huesped.id,
                id_habitacion=self.habitacion.id,
                id_empresa=None,
                fecha_entrada=self.hoy,
                fecha_salida=self.hoy + timedelta(days=1),
                modalidad_pago='Contado',
                metodo_pago_inicial='Efectivo',
                usuario=self.usuario,
            )

        # La transacción completa se revierte: no queda reserva ni pago.
        self.assertFalse(Reservacion.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_modificar_pago_de_caja_cerrada_rechazado(self):
        reserva = self._crear_reserva()
        pago = registrar_pago_extra(
            reserva.id,
            Decimal('10.00'),
            'Efectivo',
            usuario=self.usuario,
        )
        self._cerrar_caja()

        pago.monto = Decimal('20.00')
        with self.assertRaisesMessage(ValidationError, 'ya está cerrada'):
            pago.save()

        pago.refresh_from_db()
        self.assertEqual(pago.monto, Decimal('10.00'))

    def test_eliminar_pago_de_caja_cerrada_rechazado(self):
        reserva = self._crear_reserva()
        pago = registrar_pago_extra(
            reserva.id,
            Decimal('10.00'),
            'Efectivo',
            usuario=self.usuario,
        )
        self._cerrar_caja()

        with self.assertRaisesMessage(ValidationError, 'ya está cerrada'):
            with transaction.atomic():
                pago.delete()

        self.assertTrue(Pago.objects.filter(pk=pago.pk).exists())

    def test_api_pago_extra_devuelve_400_tras_cierre(self):
        reserva = self._crear_reserva()
        self._cerrar_caja()

        cliente = APIClient()
        cliente.force_authenticate(user=self.usuario)
        respuesta = cliente.post(
            reverse('pagos_reservacion', args=[reserva.id]),
            {'monto': '10.00', 'metodo_pago': 'Efectivo'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('cerrada', respuesta.data['error'])
        self.assertEqual(Pago.objects.count(), 0)

    def test_cierre_de_caja_duplicado_rechazado(self):
        self._cerrar_caja()

        with self.assertRaisesMessage(ValidationError, 'ya fue realizado'):
            self._cerrar_caja()

        self.assertEqual(CierreCaja.objects.filter(fecha=self.hoy).count(), 1)
