import base64
import re
import zlib
from datetime import date, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.reportes.pdf_services import generar_hoja_huesped
from apps.reservaciones.models import Consumo, Reservacion, ReservacionHuespedes
from apps.usuarios.models import User


def _decodificar_texto_pdf(raw):
    """Decodifica el contenido de una cadena literal ``(...)`` de un content stream."""
    salida = bytearray()
    i = 0
    while i < len(raw):
        byte = raw[i]
        if byte != 0x5C:  # backslash
            salida.append(byte)
            i += 1
            continue
        i += 1
        if i >= len(raw):
            break
        siguiente = raw[i]
        if 0x30 <= siguiente <= 0x37:  # escape octal \ddd
            octal = bytes([siguiente])
            i += 1
            for _ in range(2):
                if i < len(raw) and 0x30 <= raw[i] <= 0x37:
                    octal += bytes([raw[i]])
                    i += 1
                else:
                    break
            salida.append(int(octal, 8))
            continue
        equivalencias = {
            ord('n'): 0x0A, ord('r'): 0x0D, ord('t'): 0x09,
            ord('b'): 0x08, ord('f'): 0x0C,
        }
        salida.append(equivalencias.get(siguiente, siguiente))
        i += 1
    return bytes(salida).decode('cp1252', errors='replace')


def _texto_pdf(buffer):
    """Extrae el texto de los content streams comprimidos del PDF."""
    data = buffer.getvalue()
    fragmentos = []
    for stream in re.findall(rb'stream\r?\n(.*?)endstream', data, re.S):
        stream = stream.strip()
        try:
            if stream.endswith(b'~>'):
                stream = base64.a85decode(stream, adobe=True)
            contenido = zlib.decompress(stream)
        except (ValueError, zlib.error):
            contenido = stream
        for raw in re.findall(rb'\(((?:\\.|[^\\()])*)\)\s*Tj', contenido):
            fragmentos.append(_decodificar_texto_pdf(raw))
    return ''.join(fragmentos)


def _numero_paginas(buffer):
    return len(re.findall(rb'/Type\s*/Page\b', buffer.getvalue()))


class HojaHuespedPDFTests(TestCase):
    """NH-3: la hoja de huésped incluye consumos y escapa texto dinámico."""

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
            nombres='Ana <María>',
            apellidos='Pérez & Cía',
            fecha_nacimiento=date(1990, 1, 1),
            nacionalidad='Venezolana',
            estado_civil='Soltero',
            telefono='04140000000',
            direccion='Calle 1 & Avenida 2 <este>',
        )
        self.habitacion = Habitacion.objects.create(
            numero='101',
            piso=1,
            cantidad_camas=1,
            capacidad_maxima=2,
            categoria_tipo='Matrimonial',
            precio_por_noche=Decimal('100.00'),
        )
        self.reserva = Reservacion.objects.create(
            id_huesped_titular=self.huesped,
            id_habitacion=self.habitacion,
            fecha_entrada=self.hoy,
            fecha_salida=self.hoy + timedelta(days=2),
            numero_noches=2,
            total_habitacion=Decimal('200.00'),
            estado='EnCurso',
            modalidad_pago='Crédito',
            monto_total_consumos=Decimal('0.00'),
            monto_total_final=Decimal('235.50'),
            monto_pagado=Decimal('50.00'),
            saldo_pendiente=Decimal('185.50'),
            precio_noche_aplicado=Decimal('100.00'),
        )

    def _crear_consumo(self, descripcion, cantidad, precio, tipo='Restaurante'):
        return Consumo.objects.create(
            id_reservacion=self.reserva,
            descripcion=descripcion,
            cantidad=Decimal(cantidad),
            precio_unitario=Decimal(precio),
            tipo_consumo=tipo,
        )

    def test_pdf_con_consumos_incluye_tabla_y_totales(self):
        self._crear_consumo('Cena para dos', '2', '15.50')
        self._crear_consumo('Minibar', '1', '4.50', tipo='Minibar')

        buffer = generar_hoja_huesped(self.reserva)
        texto = _texto_pdf(buffer)

        self.assertTrue(buffer.getvalue().startswith(b'%PDF'))
        self.assertIn('CONSUMOS DE LA RESERVA', texto)
        self.assertIn('Cena para dos', texto)
        self.assertIn('Minibar', texto)
        self.assertIn('TOTAL CONSUMOS / TOTAL CHARGES', texto)
        # Total de líneas = 2 * 15.50 + 1 * 4.50 = 35.50
        self.assertIn('$35.50', texto)
        # Resumen: habitación 200.00 + consumos 35.50 = 235.50
        self.assertIn('$235.50', texto)
        self.assertIn('$50.00', texto)
        self.assertIn('$185.50', texto)

    def test_pdf_escapa_caracteres_especiales_sin_romper(self):
        self._crear_consumo('<Sonrisa> & "café" <b>NO HTML</b>', '1', '7.25')

        buffer = generar_hoja_huesped(self.reserva)
        texto = _texto_pdf(buffer)

        self.assertTrue(buffer.getvalue().startswith(b'%PDF'))
        # El texto original se muestra literal: no se interpreta como HTML.
        self.assertIn('<Sonrisa> & "café" <b>NO HTML</b>', texto)
        # Los datos personales también se escapan (sin excepción de ReportLab).
        self.assertIn('Ana <María>', texto)
        self.assertIn('Pérez & Cía', texto)

    def test_pdf_sin_consumos_muestra_estado_vacio(self):
        buffer = generar_hoja_huesped(self.reserva)
        texto = _texto_pdf(buffer)

        self.assertIn('Sin consumos registrados', texto)
        self.assertIn('$0.00', texto)

    def test_consumos_se_cargan_en_una_sola_consulta(self):
        self._crear_consumo('Desayuno', '1', '5.00')
        self._crear_consumo('Almuerzo', '1', '8.00')

        # Precalienta las relaciones que no forman parte del alcance de NH-3.
        reserva = Reservacion.objects.select_related(
            'id_habitacion', 'id_huesped_titular', 'id_huesped_titular__ocupacion'
        ).get(pk=self.reserva.pk)

        with CaptureQueriesContext(connection) as consultas:
            generar_hoja_huesped(reserva)

        consultas_consumos = [
            q['sql'] for q in consultas.captured_queries if 'FROM "consumos"' in q['sql']
        ]
        self.assertEqual(len(consultas_consumos), 1)

    def test_pdf_cabe_en_una_pagina_landscape_sin_acompanantes(self):
        self._crear_consumo('Cena', '2', '15.50')
        self._crear_consumo('Minibar', '1', '4.50', tipo='Minibar')
        self._crear_consumo('Lavandería', '1', '6.00', tipo='Lavandería')

        buffer = generar_hoja_huesped(self.reserva)

        self.assertEqual(_numero_paginas(buffer), 1)

    def test_pdf_cabe_en_una_pagina_landscape_con_acompanantes(self):
        for indice, (nombres, apellidos) in enumerate(
            [('Luis & Ana', 'Gómez <hijo>'), ('María', 'Rodríguez')], start=1
        ):
            acomp = Huesped.objects.create(
                tipo_documento='V',
                numero_documento=f'9000000{indice}',
                nombres=nombres,
                apellidos=apellidos,
                fecha_nacimiento=date(2015, 1, 1),
                nacionalidad='Venezolana',
                estado_civil='Soltero',
                telefono='04140000000',
            )
            ReservacionHuespedes.objects.create(
                id_reservacion=self.reserva, id_huesped=acomp, rol='Acompañante'
            )
        self._crear_consumo('Cena', '2', '15.50')
        self._crear_consumo('Minibar', '1', '4.50', tipo='Minibar')
        self._crear_consumo('Lavandería', '1', '6.00', tipo='Lavandería')

        buffer = generar_hoja_huesped(self.reserva)

        self.assertEqual(_numero_paginas(buffer), 1)

    def test_endpoint_hoja_huesped_devuelve_pdf(self):
        self._crear_consumo('Cena', '2', '15.50')
        cliente = APIClient()
        cliente.force_authenticate(user=self.usuario)

        response = cliente.get(reverse('hoja_huesped_pdf', args=[self.reserva.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        contenido = b''.join(response.streaming_content)
        self.assertTrue(contenido.startswith(b'%PDF'))
