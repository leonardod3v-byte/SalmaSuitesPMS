import json
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.urls import reverse

from config.urls import handler404, handler500


class HealthCheckTests(TestCase):
    """P4: el health check no filtra excepciones ni detalles de conexión."""

    def test_health_ok_devuelve_solo_estado(self):
        respuesta = self.client.get(reverse('health_check'))

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'status': 'ok'})

    @patch(
        'config.urls.get_user_model',
        side_effect=RuntimeError('postgresql://usuario:clave@host/db'),
    )
    def test_health_error_no_filtra_detalles_internos(self, _mock_user_model):
        with self.assertLogs('config.urls', level='ERROR'):
            respuesta = self.client.get(reverse('health_check'))

        self.assertEqual(respuesta.status_code, 500)
        self.assertEqual(respuesta.json(), {'status': 'error'})

        cuerpo = respuesta.content.decode()
        self.assertNotIn('postgresql://', cuerpo)
        self.assertNotIn('clave', cuerpo)
        self.assertNotIn('details', cuerpo)


class ErrorHandlersTests(TestCase):
    """Los handlers de error devuelven mensajes genéricos, sin `str(e)`."""

    def setUp(self):
        self.request = RequestFactory()

    def test_handler404_no_filtra_la_excepcion(self):
        respuesta = handler404(
            self.request.get('/api/no-existe/'),
            Exception('ruta interna /srv/app'),
        )

        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(
            json.loads(respuesta.content),
            {'detail': 'Recurso no encontrado.'},
        )
        self.assertNotIn('ruta interna', respuesta.content.decode())

    def test_handler500_no_filtra_la_excepcion(self):
        with self.assertLogs('config.urls', level='ERROR'):
            respuesta = handler500(self.request.get('/api/reservaciones/'))

        self.assertEqual(respuesta.status_code, 500)
        self.assertEqual(
            json.loads(respuesta.content),
            {'detail': 'Error interno del servidor.'},
        )
