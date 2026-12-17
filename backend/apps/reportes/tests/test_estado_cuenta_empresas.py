from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.empresas.models import Empresa
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reservaciones import services
from apps.usuarios.models import User


class EstadoCuentaEmpresasTests(TestCase):
    """1.2.6: saldos pendientes agrupados por empresa."""

    def setUp(self):
        self.hoy = timezone.localdate()
        self.usuario = User.objects.create_user(
            username='admin_empresas',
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
        self.empresa_a = Empresa.objects.create(
            nombre='Empresa Alfa',
            rif='J-100000001',
            direccion_fiscal='Av. Principal',
        )
        self.empresa_b = Empresa.objects.create(
            nombre='Empresa Beta',
            rif='J-100000002',
            direccion_fiscal='Av. Secundaria',
        )
        self.empresa_c = Empresa.objects.create(
            nombre='Empresa Gamma',
            rif='J-100000003',
            direccion_fiscal='Av. Terciaria',
        )
        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.usuario)
        self._crear_datos()

    def _reservar(self, empresa=None, modalidad='Abono', monto_abonado='40.00', dias=0, noches=1):
        inicio = self.hoy + timedelta(days=dias)
        metodo = 'Efectivo' if modalidad != 'Crédito' else None
        return services.crear_reservacion(
            id_huesped_titular=self.huesped.id,
            id_habitacion=self.habitacion.id,
            id_empresa=empresa.id if empresa else None,
            fecha_entrada=inicio,
            fecha_salida=inicio + timedelta(days=noches),
            modalidad_pago=modalidad,
            metodo_pago_inicial=metodo,
            monto_abonado=Decimal(monto_abonado) if modalidad == 'Abono' else Decimal('0.00'),
            usuario=self.usuario,
        )

    def _crear_datos(self):
        # Empresa A: una con saldo (60) y una de contado sin saldo.
        self.reserva_a1 = self._reservar(self.empresa_a, 'Abono', '40.00', dias=1)
        self.reserva_a2 = self._reservar(self.empresa_a, 'Contado', '0.00', dias=5)
        # Empresa B: abono completo (saldo 0).
        self.reserva_b1 = self._reservar(self.empresa_b, 'Abono', '100.00', dias=10)
        # Sin empresa: saldo 90.
        self.reserva_sin = self._reservar(None, 'Abono', '10.00', dias=15)
        # Empresa C: se elimina para comprobar agrupación por snapshot.
        self.reserva_c1 = self._reservar(self.empresa_c, 'Abono', '30.00', dias=20)
        self.empresa_c.delete()

    def _get(self, params=None):
        url = reverse('estado_cuenta_empresas')
        if params:
            url = f'{url}?{params}'
        return self.cliente.get(url)

    def test_por_defecto_solo_incluye_reservas_con_saldo(self):
        respuesta = self._get()

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        data = respuesta.data
        self.assertEqual(data['totales']['cantidad_reservas'], 3)
        self.assertEqual(Decimal(data['totales']['saldo_pendiente']), Decimal('220.00'))

        grupos = {g['nombre']: g for g in data['empresas']}
        self.assertIn('Empresa Alfa', grupos)
        self.assertNotIn('Empresa Beta', grupos)
        self.assertIn('Sin empresa', grupos)
        self.assertIn('Empresa Gamma', grupos)

        alfa = grupos['Empresa Alfa']
        self.assertEqual(alfa['id_empresa'], self.empresa_a.id)
        self.assertEqual(alfa['cantidad_reservas'], 1)
        self.assertEqual(Decimal(alfa['saldo_pendiente']), Decimal('60.00'))
        self.assertEqual(alfa['reservas'][0]['id'], self.reserva_a1.id)

        gamma = grupos['Empresa Gamma']
        self.assertIsNone(gamma['id_empresa'])
        self.assertEqual(gamma['rif'], 'J-100000003')
        self.assertEqual(Decimal(gamma['saldo_pendiente']), Decimal('70.00'))

        sin_empresa = grupos['Sin empresa']
        self.assertIsNone(sin_empresa['id_empresa'])
        self.assertEqual(sin_empresa['rif'], '')
        self.assertEqual(Decimal(sin_empresa['saldo_pendiente']), Decimal('90.00'))

    def test_solo_con_saldo_falso_incluye_todas(self):
        respuesta = self._get('solo_con_saldo=0')

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        data = respuesta.data
        self.assertEqual(data['totales']['cantidad_reservas'], 5)
        self.assertEqual(Decimal(data['totales']['monto_total_final']), Decimal('500.00'))
        self.assertEqual(Decimal(data['totales']['monto_pagado']), Decimal('280.00'))
        self.assertEqual(Decimal(data['totales']['saldo_pendiente']), Decimal('220.00'))

        grupos = {g['nombre']: g for g in data['empresas']}
        self.assertEqual(grupos['Empresa Alfa']['cantidad_reservas'], 2)
        self.assertEqual(Decimal(grupos['Empresa Alfa']['saldo_pendiente']), Decimal('60.00'))
        self.assertEqual(grupos['Empresa Beta']['cantidad_reservas'], 1)
        self.assertEqual(Decimal(grupos['Empresa Beta']['saldo_pendiente']), Decimal('0.00'))

    def test_filtro_por_empresa(self):
        respuesta = self._get(f'id_empresa={self.empresa_a.id}&solo_con_saldo=0')

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        data = respuesta.data
        self.assertEqual(data['totales']['cantidad_reservas'], 2)
        self.assertEqual(len(data['empresas']), 1)
        self.assertEqual(data['empresas'][0]['nombre'], 'Empresa Alfa')

    def test_id_empresa_invalido_devuelve_400(self):
        respuesta = self._get('id_empresa=abc')

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('id_empresa', respuesta.data['error'])

    def test_requiere_autenticacion(self):
        self.cliente.force_authenticate(user=None)
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 401)
