from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.bitacora.models import ActividadLog
from apps.habitaciones import services
from apps.habitaciones.models import Habitacion
from apps.usuarios.models import User


class CambioEstadoHabitacionTests(TestCase):
    """NH-1 / P0-11: transiciones sin parámetros fantasma ni estados viejos."""

    def setUp(self):
        self.usuario = User.objects.create_user(
            username='recepcion',
            password='secreto123',
            role='admin',
        )
        self.habitacion = Habitacion.objects.create(
            numero='101',
            piso=1,
            cantidad_camas=1,
            capacidad_maxima=2,
            categoria_tipo='Matrimonial',
            precio_por_noche=Decimal('100.00'),
            estado='Limpieza',
        )
        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.usuario)

    def _cambiar_estado(self, estado, **extra):
        payload = {'estado': estado, **extra}
        return self.cliente.post(
            reverse('cambiar_estado', args=[self.habitacion.id]),
            payload,
            format='json',
        )

    def test_limpieza_a_disponible_funciona_y_registra_actividad(self):
        respuesta = self._cambiar_estado('Disponible')

        self.assertEqual(respuesta.status_code, 200)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Disponible')
        self.assertTrue(
            ActividadLog.objects.filter(
                tipo='Cambio estado habitación',
                id_referencia=f'Habitacion-{self.habitacion.id}',
            ).exists()
        )

    def test_mantenimiento_a_limpieza_funciona(self):
        self.habitacion.estado = 'Mantenimiento'
        self.habitacion.save(update_fields=['estado'])

        respuesta = self._cambiar_estado('Limpieza')

        self.assertEqual(respuesta.status_code, 200)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Limpieza')

    def test_obra_a_limpieza_funciona(self):
        self.habitacion.estado = 'Obra'
        self.habitacion.save(update_fields=['estado'])

        respuesta = self._cambiar_estado('Limpieza')

        self.assertEqual(respuesta.status_code, 200)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Limpieza')

    def test_transicion_invalida_devuelve_400_no_500(self):
        respuesta = self._cambiar_estado('Ocupada')

        self.assertEqual(respuesta.status_code, 400)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Limpieza')

    def test_ocupada_a_mantenimiento_requiere_emergencia(self):
        self.habitacion.estado = 'Ocupada'
        self.habitacion.save(update_fields=['estado'])

        respuesta = self._cambiar_estado('Mantenimiento')
        self.assertEqual(respuesta.status_code, 400)

        respuesta = self._cambiar_estado('Mantenimiento', es_emergencia=True)
        self.assertEqual(respuesta.status_code, 200)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Mantenimiento')

    def test_crear_habitacion_permite_fijar_estado_inicial(self):
        respuesta = self.cliente.post(
            reverse('lista_habitaciones'),
            {
                'numero': '202',
                'piso': 2,
                'cantidad_camas': 2,
                'capacidad_maxima': 3,
                'categoria_tipo': 'Matrimonial',
                'precio_por_noche': '120.00',
                'estado': 'Limpieza',
                'notas': 'Alta con estado explícito',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(respuesta.data['estado'], 'Limpieza')

    def test_estado_no_se_puede_cambiar_por_patch(self):
        respuesta = self.cliente.patch(
            reverse('detalle_habitacion', args=[self.habitacion.id]),
            {'estado': 'Disponible', 'notas': 'intento de salto'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, 200)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Limpieza')
        self.assertEqual(self.habitacion.notas, 'intento de salto')
        self.assertEqual(respuesta.data['estado'], 'Limpieza')

    def test_servicio_marcar_como_disponible_existe(self):
        habitacion = services.marcar_como_disponible(
            self.habitacion, usuario=self.usuario
        )

        self.assertEqual(habitacion.estado, 'Disponible')

    def test_servicio_finalizar_mantenimiento_obra(self):
        self.habitacion.estado = 'Mantenimiento'
        self.habitacion.save(update_fields=['estado'])

        habitacion = services.finalizar_mantenimiento_obra(
            self.habitacion, usuario=self.usuario
        )

        self.assertEqual(habitacion.estado, 'Limpieza')

    def test_estado_inexistente_no_destruye_la_habitacion(self):
        # Si alguien usa un estado viejo del frontend, el serializer lo
        # rechaza con 400 y la habitación conserva su estado.
        respuesta = self._cambiar_estado('Limpia')

        self.assertEqual(respuesta.status_code, 400)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Limpieza')
