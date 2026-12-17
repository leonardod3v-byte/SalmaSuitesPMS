from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bitacora.models import ActividadLog, CierreCaja
from apps.bitacora.services import realizar_cierre_caja
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reportes.services import obtener_detalle_diario
from apps.reservaciones import services as reservaciones_services
from apps.reservaciones.models import Pago
from apps.usuarios.models import User


class ReaperturaCajaTests(TestCase):
    """NH-2: reapertura de caja solo admin, con motivo y auditoría."""

    def setUp(self):
        self.hoy = timezone.localdate()
        self.admin = User.objects.create_user(
            username='admin_caja',
            password='secreto123',
            role='admin',
        )
        self.recepcionista = User.objects.create_user(
            username='recepcion',
            password='secreto123',
            role='recepcionista',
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

    def _url(self):
        return reverse('reabrir_cierre_caja', args=[self.hoy.isoformat()])

    def test_admin_reabre_caja_con_motivo_y_auditoria(self):
        realizar_cierre_caja(self.hoy, self.admin)
        self.assertTrue(CierreCaja.objects.filter(fecha=self.hoy).exists())
        self.assertTrue(obtener_detalle_diario(self.hoy)['cerrado'])

        self.cliente.force_authenticate(user=self.admin)
        respuesta = self.cliente.post(
            self._url(),
            {'motivo': '  Error en el conteo de efectivo  '},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.assertTrue(respuesta.data['reabierto'])
        self.assertFalse(respuesta.data['cerrado'])
        self.assertEqual(respuesta.data['motivo'], 'Error en el conteo de efectivo')
        self.assertFalse(CierreCaja.objects.filter(fecha=self.hoy).exists())
        self.assertFalse(obtener_detalle_diario(self.hoy)['cerrado'])

        log = ActividadLog.objects.get(tipo='Reapertura de caja')
        self.assertEqual(log.id_usuario, self.admin)
        self.assertIn('Error en el conteo de efectivo', log.descripcion)
        self.assertTrue(log.id_referencia.startswith('Cierre-'))

        # Reabierta la jornada, se pueden registrar pagos y volver a cerrar.
        reserva = reservaciones_services.crear_reservacion(
            id_huesped_titular=self.huesped.id,
            id_habitacion=self.habitacion.id,
            id_empresa=None,
            fecha_entrada=self.hoy,
            fecha_salida=self.hoy + timedelta(days=1),
            modalidad_pago='Contado',
            metodo_pago_inicial='Efectivo',
            usuario=self.admin,
        )
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 1)

        nuevo_cierre = realizar_cierre_caja(self.hoy, self.admin)
        self.assertEqual(nuevo_cierre.total_general, Decimal('100.00'))

    def test_recepcionista_no_puede_reabrir(self):
        realizar_cierre_caja(self.hoy, self.admin)

        self.cliente.force_authenticate(user=self.recepcionista)
        respuesta = self.cliente.post(
            self._url(), {'motivo': 'Intento no autorizado'}, format='json'
        )

        self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(CierreCaja.objects.filter(fecha=self.hoy).exists())
        self.assertFalse(
            ActividadLog.objects.filter(tipo='Reapertura de caja').exists()
        )

    def test_motivo_obligatorio_devuelve_400(self):
        realizar_cierre_caja(self.hoy, self.admin)
        self.cliente.force_authenticate(user=self.admin)

        for payload in ({}, {'motivo': ''}, {'motivo': '   '}):
            respuesta = self.cliente.post(self._url(), payload, format='json')
            self.assertEqual(respuesta.status_code, 400)
            self.assertIn('motivo', respuesta.data['error'].lower())

        self.assertTrue(CierreCaja.objects.filter(fecha=self.hoy).exists())
        self.assertFalse(
            ActividadLog.objects.filter(tipo='Reapertura de caja').exists()
        )

    def test_reabrir_sin_cierre_devuelve_400(self):
        self.cliente.force_authenticate(user=self.admin)

        respuesta = self.cliente.post(
            self._url(), {'motivo': 'No existe cierre'}, format='json'
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('no hay un cierre', respuesta.data['error'].lower())

    def test_endpoint_alternativo_con_fecha_en_body(self):
        realizar_cierre_caja(self.hoy, self.admin)
        self.cliente.force_authenticate(user=self.admin)

        respuesta = self.cliente.post(
            reverse('reabrir_cierre'),
            {'fecha': self.hoy.isoformat(), 'motivo': 'Ajuste administrativo'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.assertFalse(CierreCaja.objects.filter(fecha=self.hoy).exists())
