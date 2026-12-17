import re
from unittest.mock import patch

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.usuarios.models import PasswordResetToken, User


class LoginFlowTests(TestCase):
    """El login normal sigue funcionando y no expone el token en el cuerpo."""

    def setUp(self):
        self.cliente = APIClient()
        self.email = 'recepcion@example.com'
        self.user = User.objects.create_user(
            username='recepcion',
            password='secreto123',
            email=self.email,
            role='recepcionista',
        )

    def test_login_exitoso_emite_cookie_http_only(self):
        respuesta = self.cliente.post(
            reverse('login'),
            {'username': 'recepcion', 'password': 'secreto123'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()['user']['username'], 'recepcion')
        self.assertNotIn('token', respuesta.json())

        cookie = respuesta.cookies[settings.AUTH_TOKEN_COOKIE_NAME]
        self.assertTrue(cookie['httponly'])
        self.assertTrue(Token.objects.filter(user=self.user).exists())

    def test_login_con_password_incorrecta_devuelve_400(self):
        respuesta = self.cliente.post(
            reverse('login'),
            {'username': 'recepcion', 'password': 'incorrecta'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(Token.objects.filter(user=self.user).exists())


class PasswordResetPersistenceTests(TestCase):
    """P0-9/P0-10: reset persistido en BD y unicidad de email en la base."""

    def setUp(self):
        self.cliente = APIClient()
        self.email = 'duplicado@example.com'
        self.user = User.objects.create_user(
            username='titular',
            password='secreto123',
            email=self.email,
            role='recepcionista',
        )

    @staticmethod
    def _codigo_del_correo(mock_send_mail) -> str:
        mensaje = mock_send_mail.call_args.kwargs['message']
        coincidencia = re.search(r'es:\s*(\d{6})', mensaje)
        if not coincidencia:
            raise AssertionError(f'No se encontró el código en el correo: {mensaje!r}')
        return coincidencia.group(1)

    @patch('apps.usuarios.views.send_mail')
    def test_solicitud_guarda_codigo_persistente_en_bd(self, mock_send_mail):
        respuesta = self.cliente.post(
            reverse('password_reset_request'),
            {'email': self.email},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(mock_send_mail.call_count, 1)

        token = PasswordResetToken.objects.get(user=self.user)
        self.assertTrue(token.code_hash)
        self.assertFalse(token.token_hash)
        self.assertIsNone(token.used_at)
        self.assertGreater(token.expires_at, timezone.now())

    @patch('apps.usuarios.views.send_mail')
    def test_flujo_verificar_y_resetear_es_de_un_solo_uso(self, mock_send_mail):
        self.cliente.post(
            reverse('password_reset_request'),
            {'email': self.email},
            format='json',
        )
        codigo = self._codigo_del_correo(mock_send_mail)

        verificacion = self.cliente.post(
            reverse('password_reset_verify'),
            {'email': self.email, 'code': codigo},
            format='json',
        )
        self.assertEqual(verificacion.status_code, 200)
        raw_token = verificacion.json()['token']

        reset = self.cliente.post(
            reverse('password_reset'),
            {
                'email': self.email,
                'token': raw_token,
                'new_password': 'NuevaClave123',
            },
            format='json',
        )
        self.assertEqual(reset.status_code, 200)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NuevaClave123'))
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        self.assertIsNotNone(PasswordResetToken.objects.get(user=self.user).used_at)

        repetido = self.cliente.post(
            reverse('password_reset'),
            {
                'email': self.email,
                'token': raw_token,
                'new_password': 'OtraClave123',
            },
            format='json',
        )
        self.assertEqual(repetido.status_code, 400)

    @patch('apps.usuarios.views.send_mail')
    def test_email_duplicado_rechazado_por_la_base(self, mock_send_mail):
        # P0-10: el índice único (LOWER(email), sólo no vacíos) impide crear
        # dos cuentas con el mismo correo aunque cambie el uso de mayúsculas.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username='segundo',
                    password='secreto123',
                    email=self.email.upper(),
                    role='recepcionista',
                )

        self.assertEqual(
            User.objects.filter(email__iexact=self.email).count(),
            1,
        )

        respuesta = self.cliente.post(
            reverse('password_reset_request'),
            {'email': self.email},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(mock_send_mail.call_count, 1)
        self.assertEqual(
            PasswordResetToken.objects.filter(email__iexact=self.email).count(),
            1,
        )
