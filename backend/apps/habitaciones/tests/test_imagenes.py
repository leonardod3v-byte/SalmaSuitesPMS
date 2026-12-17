import io
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from apps.habitaciones.models import Habitacion
from apps.habitaciones.validators import (
    MAX_IMAGEN_BYTES,
    validar_imagen_habitacion,
)
from apps.usuarios.models import User


def _bytes_imagen(formato='PNG'):
    buffer = io.BytesIO()
    imagen = Image.new('RGB', (32, 32), color=(200, 160, 40))
    imagen.save(buffer, format=formato)
    return buffer.getvalue()


def _archivo_imagen(nombre='foto.png', formato='PNG', content_type='image/png'):
    return SimpleUploadedFile(nombre, _bytes_imagen(formato), content_type=content_type)


class ImagenHabitacionTests(TestCase):
    """P2-5: validación de subidas y limpieza de archivos reemplazados/borrados."""

    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix='salmasuites-media-')
        self._override_media = override_settings(MEDIA_ROOT=self.media_dir)
        self._override_media.enable()
        self.addCleanup(self._override_media.disable)
        self.addCleanup(shutil.rmtree, self.media_dir, ignore_errors=True)

        self.usuario = User.objects.create_user(
            username='admin_imagenes',
            password='secreto123',
            role='admin',
        )
        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.usuario)

    def _crear_habitacion(self, **extra):
        payload = {
            'numero': '501',
            'piso': 5,
            'cantidad_camas': 1,
            'capacidad_maxima': 2,
            'categoria_tipo': 'Matrimonial',
            'precio_por_noche': '100.00',
            **extra,
        }
        return self.cliente.post(
            reverse('lista_habitaciones'), payload, format='multipart'
        )

    def _ruta_archivo(self, nombre):
        return Path(self.media_dir) / nombre

    def test_subir_imagen_valida_la_guarda_y_devuelve_url(self):
        respuesta = self._crear_habitacion(imagen=_archivo_imagen())

        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        habitacion = Habitacion.objects.get(pk=respuesta.data['id'])
        self.assertTrue(habitacion.imagen.name.startswith('habitaciones/'))
        self.assertTrue(self._ruta_archivo(habitacion.imagen.name).exists())
        self.assertTrue(respuesta.data['imagen_url'].startswith('/media/'))

    def test_rechaza_tipo_mime_no_permitido(self):
        archivo = SimpleUploadedFile(
            'documento.txt', b'contenido', content_type='text/plain'
        )

        respuesta = self._crear_habitacion(imagen=archivo)

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('imagen', respuesta.data)
        self.assertFalse(Habitacion.objects.filter(numero='501').exists())

    def test_rechaza_archivo_que_no_es_imagen_real(self):
        archivo = SimpleUploadedFile(
            'falso.png', b'esto no es una imagen', content_type='image/png'
        )

        respuesta = self._crear_habitacion(imagen=archivo)

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('imagen', respuesta.data)
        self.assertFalse(Habitacion.objects.filter(numero='501').exists())

    def test_rechaza_mime_que_no_coincide_con_el_contenido(self):
        archivo = _archivo_imagen(
            nombre='foto.png', formato='JPEG', content_type='image/png'
        )

        respuesta = self._crear_habitacion(imagen=archivo)

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('imagen', respuesta.data)

    def test_rechaza_imagen_que_supera_el_tamano_maximo(self):
        contenido = b'\x89PNG\r\n\x1a\n' + b'0' * MAX_IMAGEN_BYTES
        archivo = SimpleUploadedFile(
            'enorme.png', contenido, content_type='image/png'
        )

        respuesta = self._crear_habitacion(imagen=archivo)

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('imagen', respuesta.data)
        self.assertFalse(Habitacion.objects.filter(numero='501').exists())

    def test_validador_rechaza_tamano_excesivo_con_mensaje_claro(self):
        archivo = SimpleUploadedFile(
            'enorme.png',
            b'\x89PNG\r\n\x1a\n' + b'0' * MAX_IMAGEN_BYTES,
            content_type='image/png',
        )

        with self.assertRaisesMessage(ValidationError, '5 MB'):
            validar_imagen_habitacion(archivo)

    def test_validador_rechaza_mime_que_no_coincide(self):
        archivo = _archivo_imagen(
            nombre='foto.png', formato='JPEG', content_type='image/png'
        )

        with self.assertRaisesMessage(ValidationError, 'no coincide'):
            validar_imagen_habitacion(archivo)

    def test_validador_rechaza_extension_incorrecta(self):
        archivo = _archivo_imagen(
            nombre='foto.jpg', formato='PNG', content_type='image/png'
        )

        with self.assertRaisesMessage(ValidationError, 'extensión'):
            validar_imagen_habitacion(archivo)

    def test_reemplazar_imagen_elimina_la_anterior(self):
        creacion = self._crear_habitacion(imagen=_archivo_imagen())
        self.assertEqual(creacion.status_code, 201, creacion.data)
        habitacion = Habitacion.objects.get(pk=creacion.data['id'])
        nombre_anterior = habitacion.imagen.name
        ruta_anterior = self._ruta_archivo(nombre_anterior)
        self.assertTrue(ruta_anterior.exists())

        nueva = _archivo_imagen(nombre='nueva.png')
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.cliente.patch(
                reverse('detalle_habitacion', args=[habitacion.id]),
                {'imagen': nueva},
                format='multipart',
            )

        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        habitacion.refresh_from_db()
        self.assertNotEqual(habitacion.imagen.name, nombre_anterior)
        self.assertTrue(self._ruta_archivo(habitacion.imagen.name).exists())
        self.assertFalse(ruta_anterior.exists())

    def test_eliminar_habitacion_elimina_su_imagen(self):
        creacion = self._crear_habitacion(imagen=_archivo_imagen())
        self.assertEqual(creacion.status_code, 201, creacion.data)
        habitacion = Habitacion.objects.get(pk=creacion.data['id'])
        ruta = self._ruta_archivo(habitacion.imagen.name)
        self.assertTrue(ruta.exists())

        with self.captureOnCommitCallbacks(execute=True):
            habitacion.delete()

        self.assertFalse(ruta.exists())

    def test_limpiar_imagen_en_modelo_elimina_el_archivo(self):
        habitacion = Habitacion.objects.create(
            numero='502',
            piso=5,
            cantidad_camas=1,
            capacidad_maxima=2,
            categoria_tipo='Matrimonial',
            precio_por_noche=Decimal('100.00'),
            imagen=_archivo_imagen(),
        )
        ruta = self._ruta_archivo(habitacion.imagen.name)
        self.assertTrue(ruta.exists())

        with self.captureOnCommitCallbacks(execute=True):
            habitacion.imagen = None
            habitacion.save(update_fields=['imagen'])

        self.assertFalse(ruta.exists())
