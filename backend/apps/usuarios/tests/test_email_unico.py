from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.usuarios.models import User


class EmailUnicoTests(TestCase):
    """P0-10: email único sin distinguir mayúsculas y sin bloquear vacíos."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin',
            password='secreto123',
            role='admin',
            email='Admin@Example.com',
        )
        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.admin)

    def test_api_rechaza_email_duplicado_sin_distinguir_mayusculas(self):
        respuesta = self.cliente.post(
            reverse('gestion_usuarios'),
            {
                'username': 'nuevo',
                'password': 'secreto123',
                'email': 'admin@example.com',
                'role': 'recepcionista',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('email', respuesta.data)
        self.assertFalse(User.objects.filter(username='nuevo').exists())

    def test_api_permite_varios_usuarios_sin_email(self):
        for username in ('sin_email_1', 'sin_email_2'):
            respuesta = self.cliente.post(
                reverse('gestion_usuarios'),
                {
                    'username': username,
                    'password': 'secreto123',
                    'email': '',
                    'role': 'recepcionista',
                },
                format='json',
            )
            self.assertEqual(respuesta.status_code, 201, respuesta.data)

        self.assertEqual(User.objects.filter(email='').count(), 2)

    def test_base_de_datos_rechaza_duplicado_case_insensitive(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username='copia',
                    password='secreto123',
                    email='ADMIN@example.com',
                )

        self.assertFalse(User.objects.filter(username='copia').exists())

    def test_actualizar_a_email_de_otro_usuario_devuelve_400(self):
        otro = User.objects.create_user(
            username='otro',
            password='secreto123',
            email='otro@example.com',
        )

        respuesta = self.cliente.patch(
            reverse('gestion_usuario_individual', args=[otro.pk]),
            {'email': 'ADMIN@example.com'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        otro.refresh_from_db()
        self.assertEqual(otro.email, 'otro@example.com')
