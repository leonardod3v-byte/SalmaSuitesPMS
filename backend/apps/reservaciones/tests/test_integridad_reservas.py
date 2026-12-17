from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bitacora.models import ActividadLog
from apps.habitaciones.models import Habitacion
from apps.huespedes.models import Huesped
from apps.inventario.models import InventarioMovimiento, Producto
from apps.reservaciones import services
from apps.reservaciones.models import Consumo, Pago, Reservacion, ReservacionHuespedes
from apps.usuarios.models import User


class BaseIntegridadReservasTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(
            username='recepcion',
            password='secreto123',
            role='admin',
        )
        self.hoy = timezone.localdate()
        self.huesped = self._crear_huesped('12345678', 'Ana', 'Pérez')
        self.habitacion = self._crear_habitacion('101', capacidad=3)

        self.cliente = APIClient()
        self.cliente.force_authenticate(user=self.usuario)

    def _crear_huesped(self, documento, nombres, apellidos, **extra):
        datos = {
            'tipo_documento': 'V',
            'numero_documento': documento,
            'nombres': nombres,
            'apellidos': apellidos,
            'fecha_nacimiento': date(1990, 1, 1),
            'nacionalidad': 'Venezolana',
            'estado_civil': 'Soltero',
            'telefono': '04140000000',
        }
        datos.update(extra)
        return Huesped.objects.create(**datos)

    def _crear_habitacion(self, numero, capacidad=3, estado='Disponible', precio='100.00'):
        return Habitacion.objects.create(
            numero=numero,
            piso=1,
            cantidad_camas=1,
            capacidad_maxima=capacidad,
            categoria_tipo='Matrimonial',
            precio_por_noche=Decimal(precio),
            estado=estado,
        )

    def _crear_reserva(
        self,
        inicio=None,
        noches=1,
        modalidad='Contado',
        metodo='Efectivo',
        monto_abonado=Decimal('0.00'),
        acompanantes=None,
        huesped=None,
        habitacion=None,
    ):
        inicio = inicio or (self.hoy + timedelta(days=1))
        return services.crear_reservacion(
            id_huesped_titular=(huesped or self.huesped).id,
            id_habitacion=(habitacion or self.habitacion).id,
            id_empresa=None,
            fecha_entrada=inicio,
            fecha_salida=inicio + timedelta(days=noches),
            modalidad_pago=modalidad,
            acompanantes=acompanantes or [],
            metodo_pago_inicial=metodo if modalidad != 'Crédito' else None,
            monto_abonado=monto_abonado,
            usuario=self.usuario,
        )


class ReservacionPreciosYCreditosTests(BaseIntegridadReservasTests):
    def test_crear_contado_sin_monto_abonado_no_revienta(self):
        respuesta = self.cliente.post(
            reverse('lista_reservaciones'),
            {
                'id_huesped_titular': self.huesped.id,
                'id_habitacion': self.habitacion.id,
                'fecha_entrada': (self.hoy + timedelta(days=1)).isoformat(),
                'fecha_salida': (self.hoy + timedelta(days=3)).isoformat(),
                'modalidad_pago': 'Contado',
                'metodo_pago_inicial': 'Efectivo',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        reserva = Reservacion.objects.get(pk=respuesta.data['id'])
        self.assertEqual(reserva.total_habitacion, Decimal('200.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('0.00'))

    def test_contado_sin_metodo_pago_devuelve_400(self):
        respuesta = self.cliente.post(
            reverse('lista_reservaciones'),
            {
                'id_huesped_titular': self.huesped.id,
                'id_habitacion': self.habitacion.id,
                'fecha_entrada': (self.hoy + timedelta(days=1)).isoformat(),
                'fecha_salida': (self.hoy + timedelta(days=2)).isoformat(),
                'modalidad_pago': 'Contado',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('metodo_pago_inicial', respuesta.data)
        self.assertFalse(Reservacion.objects.exists())

    def test_abono_negativo_devuelve_400(self):
        respuesta = self.cliente.post(
            reverse('lista_reservaciones'),
            {
                'id_huesped_titular': self.huesped.id,
                'id_habitacion': self.habitacion.id,
                'fecha_entrada': (self.hoy + timedelta(days=1)).isoformat(),
                'fecha_salida': (self.hoy + timedelta(days=2)).isoformat(),
                'modalidad_pago': 'Abono',
                'metodo_pago_inicial': 'Efectivo',
                'monto_abonado': '-5.00',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('monto_abonado', respuesta.data)
        self.assertFalse(Reservacion.objects.exists())

    def test_abono_mayor_al_total_rechazado(self):
        respuesta = self.cliente.post(
            reverse('lista_reservaciones'),
            {
                'id_huesped_titular': self.huesped.id,
                'id_habitacion': self.habitacion.id,
                'fecha_entrada': (self.hoy + timedelta(days=1)).isoformat(),
                'fecha_salida': (self.hoy + timedelta(days=3)).isoformat(),
                'modalidad_pago': 'Abono',
                'metodo_pago_inicial': 'Efectivo',
                'monto_abonado': '250.00',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 400)
        # La transacción completa se revierte: ni reserva ni pago parcial.
        self.assertFalse(Reservacion.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_limite_credito_incluye_reservas_confirmadas(self):
        self.huesped.credito_autorizado = True
        self.huesped.limite_credito = Decimal('100.00')
        self.huesped.save(update_fields=['credito_autorizado', 'limite_credito'])

        habitacion_2 = self._crear_habitacion('102')
        Reservacion.objects.create(
            id_huesped_titular=self.huesped,
            id_habitacion=habitacion_2,
            fecha_entrada=self.hoy + timedelta(days=10),
            fecha_salida=self.hoy + timedelta(days=11),
            numero_noches=1,
            total_habitacion=Decimal('80.00'),
            estado='Confirmada',
            modalidad_pago='Crédito',
            precio_noche_aplicado=Decimal('80.00'),
            monto_total_final=Decimal('80.00'),
            monto_pagado=Decimal('0.00'),
            saldo_pendiente=Decimal('80.00'),
        )

        with self.assertRaisesMessage(ValidationError, 'límite de crédito'):
            self._crear_reserva(
                inicio=self.hoy + timedelta(days=20),
                modalidad='Crédito',
            )

        self.assertEqual(Reservacion.objects.count(), 1)

    def test_limite_credito_none_no_bloquea(self):
        self.huesped.credito_autorizado = True
        self.huesped.limite_credito = None
        self.huesped.save(update_fields=['credito_autorizado', 'limite_credito'])

        reserva = self._crear_reserva(
            inicio=self.hoy + timedelta(days=1),
            modalidad='Crédito',
        )

        self.assertEqual(reserva.modalidad_pago, 'Crédito')
        self.assertEqual(reserva.saldo_pendiente, Decimal('100.00'))

    def test_editar_reserva_no_reprecia_el_snapshot(self):
        reserva = self._crear_reserva(inicio=self.hoy + timedelta(days=1))

        self.habitacion.precio_por_noche = Decimal('250.00')
        self.habitacion.save(update_fields=['precio_por_noche'])

        reserva.acta = 'Acta actualizada'
        reserva.save()
        reserva.refresh_from_db()

        self.assertEqual(reserva.precio_noche_aplicado, Decimal('100.00'))
        self.assertEqual(reserva.total_habitacion, Decimal('100.00'))

        respuesta = self.cliente.patch(
            reverse('detalle_reservacion', args=[reserva.id]),
            {'acta': 'Otra acta'},
            format='json',
        )
        self.assertEqual(respuesta.status_code, 200)
        reserva.refresh_from_db()
        self.assertEqual(reserva.total_habitacion, Decimal('100.00'))


class ReservacionDisponibilidadTests(BaseIntegridadReservasTests):
    def test_solapamiento_rechazado_y_adyacente_permitido(self):
        inicio = self.hoy + timedelta(days=5)
        self._crear_reserva(inicio=inicio, noches=2)

        with self.assertRaisesMessage(ValidationError, 'reservada'):
            self._crear_reserva(inicio=inicio + timedelta(days=1), noches=2)

        # Entrada el mismo día de la salida anterior: no hay solapamiento.
        reserva = self._crear_reserva(inicio=inicio + timedelta(days=2), noches=1)
        self.assertIsNotNone(reserva.pk)
        self.assertEqual(Reservacion.objects.count(), 2)

    def test_reserva_futura_no_depende_del_estado_operativo(self):
        self.habitacion.estado = 'Ocupada'
        self.habitacion.save(update_fields=['estado'])

        reserva = self._crear_reserva(inicio=self.hoy + timedelta(days=30))

        self.assertIsNotNone(reserva.pk)
        self.habitacion.refresh_from_db()
        self.assertEqual(self.habitacion.estado, 'Ocupada')

    def test_acompanantes_duplicados_se_deduplican(self):
        acompanante = self._crear_huesped('11111111', 'Luis', 'Gómez')

        reserva = self._crear_reserva(
            inicio=self.hoy + timedelta(days=1),
            acompanantes=[acompanante.id, acompanante.id],
        )

        self.assertEqual(
            ReservacionHuespedes.objects.filter(
                id_reservacion=reserva, rol='Acompañante'
            ).count(),
            1,
        )

    def test_capacidad_insuficiente_rechazada(self):
        habitacion = self._crear_habitacion('103', capacidad=1)
        acompanante = self._crear_huesped('87654321', 'Luis', 'Gómez')

        with self.assertRaisesMessage(ValidationError, 'capacidad'):
            self._crear_reserva(
                inicio=self.hoy + timedelta(days=1),
                habitacion=habitacion,
                acompanantes=[acompanante.id],
            )


class CheckinCheckoutCancelacionTests(BaseIntegridadReservasTests):
    def test_checkin_crea_acompanantes_dentro_de_la_transaccion(self):
        acompanante_1 = self._crear_huesped('11111111', 'Luis', 'Gómez')
        acompanante_2 = self._crear_huesped('22222222', 'Marta', 'Díaz')
        reserva = self._crear_reserva(inicio=self.hoy)

        services.realizar_checkin(
            reserva.id,
            self.usuario,
            acompanantes_extra=[acompanante_1.id, acompanante_2.id],
        )

        reserva.refresh_from_db()
        self.habitacion.refresh_from_db()
        self.assertEqual(reserva.estado, 'EnCurso')
        self.assertEqual(self.habitacion.estado, 'Ocupada')
        self.assertEqual(
            ReservacionHuespedes.objects.filter(
                id_reservacion=reserva, rol='Acompañante'
            ).count(),
            2,
        )

    def test_checkin_que_excede_capacidad_no_persiste_nada(self):
        acompanante_1 = self._crear_huesped('11111111', 'Luis', 'Gómez')
        acompanante_2 = self._crear_huesped('22222222', 'Marta', 'Díaz')
        habitacion = self._crear_habitacion('104', capacidad=2)
        reserva = self._crear_reserva(inicio=self.hoy, habitacion=habitacion)

        with self.assertRaisesMessage(ValidationError, 'capacidad'):
            services.realizar_checkin(
                reserva.id,
                self.usuario,
                acompanantes_extra=[acompanante_1.id, acompanante_2.id],
            )

        reserva.refresh_from_db()
        habitacion.refresh_from_db()
        self.assertEqual(reserva.estado, 'Confirmada')
        self.assertEqual(habitacion.estado, 'Disponible')
        self.assertFalse(
            ReservacionHuespedes.objects.filter(
                id_reservacion=reserva, rol='Acompañante'
            ).exists()
        )

    def test_checkin_con_acompanante_ya_alojado_falla(self):
        acompanante = self._crear_huesped('11111111', 'Luis', 'Gómez')
        habitacion_2 = self._crear_habitacion('105')
        Reservacion.objects.create(
            id_huesped_titular=acompanante,
            id_habitacion=habitacion_2,
            fecha_entrada=self.hoy,
            fecha_salida=self.hoy + timedelta(days=1),
            numero_noches=1,
            total_habitacion=Decimal('100.00'),
            estado='EnCurso',
            modalidad_pago='Contado',
            precio_noche_aplicado=Decimal('100.00'),
            monto_total_final=Decimal('100.00'),
            monto_pagado=Decimal('100.00'),
            saldo_pendiente=Decimal('0.00'),
        )
        habitacion_2.estado = 'Ocupada'
        habitacion_2.save(update_fields=['estado'])

        reserva = self._crear_reserva(inicio=self.hoy)

        with self.assertRaisesMessage(ValidationError, 'estancia activa'):
            services.realizar_checkin(
                reserva.id,
                self.usuario,
                acompanantes_extra=[acompanante.id],
            )

        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, 'Confirmada')

    def test_cancelar_reserva_en_curso_libera_la_habitacion(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        services.realizar_checkin(reserva.id, self.usuario)

        services.cancelar_reservacion(
            reserva.id, 'Cancelación del huésped', usuario=self.usuario
        )

        reserva.refresh_from_db()
        self.habitacion.refresh_from_db()
        self.assertEqual(reserva.estado, 'Cancelada')
        self.assertEqual(self.habitacion.estado, 'Limpieza')
        self.assertTrue(
            ActividadLog.objects.filter(tipo='Cambio estado habitación').exists()
        )

    def test_checkout_pasa_por_la_maquina_de_estados(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        services.realizar_checkin(reserva.id, self.usuario)

        services.realizar_checkout(reserva.id, self.usuario)

        reserva.refresh_from_db()
        self.habitacion.refresh_from_db()
        self.assertEqual(reserva.estado, 'Finalizada')
        self.assertEqual(self.habitacion.estado, 'Limpieza')
        self.assertTrue(
            ActividadLog.objects.filter(
                tipo='Cambio estado habitación',
                descripcion__contains='Ocupada → Limpieza',
            ).exists()
        )


class PagosConsumosTests(BaseIntegridadReservasTests):
    def test_pago_extra_no_supera_el_saldo(self):
        reserva = self._crear_reserva(
            inicio=self.hoy,
            noches=1,
            modalidad='Abono',
            monto_abonado=Decimal('40.00'),
        )

        with self.assertRaisesMessage(ValidationError, 'supera el saldo'):
            services.registrar_pago_extra(
                reserva.id, Decimal('70.00'), 'Efectivo', usuario=self.usuario
            )

        services.registrar_pago_extra(
            reserva.id, Decimal('60.00'), 'Efectivo', usuario=self.usuario
        )
        reserva.refresh_from_db()
        self.assertEqual(reserva.saldo_pendiente, Decimal('0.00'))
        self.assertEqual(Pago.objects.filter(id_reservacion=reserva).count(), 2)

    def test_consumo_con_producto_descuenta_stock(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        producto = Producto.objects.create(
            nombre='Agua',
            categoria='Bebida',
            precio_venta=Decimal('10.00'),
            stock_actual=Decimal('5.00'),
            stock_minimo=Decimal('1.00'),
            unidad='unidad',
            maneja_stock=True,
        )

        consumo = services.agregar_consumo(
            reserva.id,
            'Minibar',
            'Agua mineral',
            Decimal('2.00'),
            Decimal('10.00'),
            producto=producto,
            usuario=self.usuario,
        )

        producto.refresh_from_db()
        reserva.refresh_from_db()
        self.assertEqual(producto.stock_actual, Decimal('3.00'))
        self.assertEqual(consumo.total, Decimal('20.00'))
        self.assertEqual(reserva.monto_total_consumos, Decimal('20.00'))
        self.assertEqual(reserva.saldo_pendiente, Decimal('20.00'))
        self.assertTrue(
            InventarioMovimiento.objects.filter(
                producto=producto, tipo='salida', cantidad=Decimal('2.00')
            ).exists()
        )

    def test_consumo_sin_stock_no_crea_consumo_ni_movimiento(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        producto = Producto.objects.create(
            nombre='Cerveza',
            categoria='Bebida',
            precio_venta=Decimal('10.00'),
            stock_actual=Decimal('1.00'),
            stock_minimo=Decimal('0.00'),
            unidad='unidad',
            maneja_stock=True,
        )

        with self.assertRaisesMessage(ValidationError, 'Stock insuficiente'):
            services.agregar_consumo(
                reserva.id,
                'Minibar',
                'Cerveza',
                Decimal('2.00'),
                Decimal('10.00'),
                producto=producto,
                usuario=self.usuario,
            )

        producto.refresh_from_db()
        self.assertEqual(producto.stock_actual, Decimal('1.00'))
        self.assertFalse(Consumo.objects.filter(id_reservacion=reserva).exists())
        self.assertFalse(InventarioMovimiento.objects.exists())

    def test_consumo_rechaza_cantidad_y_precio_invalidos(self):
        reserva = self._crear_reserva(inicio=self.hoy)

        with self.assertRaises(ValidationError):
            services.agregar_consumo(
                reserva.id, 'Otro', 'Inválido', Decimal('0'), Decimal('10'),
                usuario=self.usuario,
            )
        with self.assertRaises(ValidationError):
            services.agregar_consumo(
                reserva.id, 'Otro', 'Inválido', Decimal('-1'), Decimal('10'),
                usuario=self.usuario,
            )
        with self.assertRaises(ValidationError):
            services.agregar_consumo(
                reserva.id, 'Otro', 'Inválido', Decimal('1'), Decimal('-1'),
                usuario=self.usuario,
            )

        self.assertFalse(Consumo.objects.exists())

    def test_producto_sin_control_de_stock_no_genera_movimiento(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        producto = Producto.objects.create(
            nombre='Llamada local',
            categoria='Otro',
            precio_venta=Decimal('5.00'),
            stock_actual=Decimal('0.00'),
            stock_minimo=Decimal('0.00'),
            unidad='servicio',
            maneja_stock=False,
        )

        services.agregar_consumo(
            reserva.id,
            'Llamadas',
            'Llamada local',
            Decimal('1'),
            Decimal('5.00'),
            producto=producto,
            usuario=self.usuario,
        )

        self.assertFalse(InventarioMovimiento.objects.exists())

    def test_api_consumo_valido_con_producto_descuenta_stock(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        producto = Producto.objects.create(
            nombre='Agua',
            categoria='Bebida',
            precio_venta=Decimal('10.00'),
            stock_actual=Decimal('5.00'),
            stock_minimo=Decimal('1.00'),
            unidad='unidad',
            maneja_stock=True,
        )
        url = reverse('consumos_reservacion', args=[reserva.id])

        respuesta = self.cliente.post(
            url,
            {
                'tipo_consumo': 'Minibar',
                'descripcion': producto.nombre,
                'cantidad': '2.00',
                'precio_unitario': '10.00',
                'producto_id': producto.id,
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        producto.refresh_from_db()
        reserva.refresh_from_db()
        self.assertEqual(producto.stock_actual, Decimal('3.00'))
        self.assertEqual(respuesta.data['total'], '20.00')
        self.assertEqual(reserva.monto_total_consumos, Decimal('20.00'))

    def test_api_consumo_invalido_devuelve_400(self):
        reserva = self._crear_reserva(inicio=self.hoy)
        url = reverse('consumos_reservacion', args=[reserva.id])

        respuesta = self.cliente.post(
            url,
            {
                'tipo_consumo': 'Minibar',
                'descripcion': 'Inválido',
                'cantidad': '0',
                'precio_unitario': '10.00',
            },
            format='json',
        )
        self.assertEqual(respuesta.status_code, 400)

        respuesta = self.cliente.post(
            url,
            {
                'tipo_consumo': 'Minibar',
                'descripcion': 'Inválido',
                'cantidad': '1',
                'precio_unitario': '-1',
            },
            format='json',
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(Consumo.objects.exists())


class ConstraintSolapamientoTests(BaseIntegridadReservasTests):
    """P0-4: la base de datos impide solapamientos activos por sí misma."""

    def setUp(self):
        super().setUp()
        if connection.vendor != 'postgresql':
            self.skipTest('ExclusionConstraint requiere PostgreSQL.')

    def _crear_reserva_directa(self, inicio, noches=1, estado='Confirmada'):
        return Reservacion.objects.create(
            id_huesped_titular=self.huesped,
            id_habitacion=self.habitacion,
            fecha_entrada=inicio,
            fecha_salida=inicio + timedelta(days=noches),
            numero_noches=noches,
            total_habitacion=Decimal('100.00'),
            estado=estado,
            modalidad_pago='Contado',
            precio_noche_aplicado=Decimal('100.00'),
            monto_total_final=Decimal('100.00'),
            monto_pagado=Decimal('100.00'),
            saldo_pendiente=Decimal('0.00'),
        )

    def test_constraint_de_exclusion_existe_en_la_base(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM pg_constraint "
                "WHERE conname = %s AND conrelid = 'reservaciones'::regclass",
                ['no_overlap_reserva_habitacion'],
            )
            self.assertIsNotNone(cursor.fetchone())

    def test_bd_rechaza_solapamiento_aunque_se_esquive_el_servicio(self):
        inicio = self.hoy + timedelta(days=5)
        self._crear_reserva_directa(inicio, noches=2)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._crear_reserva_directa(inicio + timedelta(days=1), noches=2)

        self.assertEqual(Reservacion.objects.count(), 1)

    def test_bd_permite_reservas_adyacentes(self):
        inicio = self.hoy + timedelta(days=5)
        self._crear_reserva_directa(inicio, noches=2)
        self._crear_reserva_directa(inicio + timedelta(days=2), noches=1)

        self.assertEqual(Reservacion.objects.count(), 2)

    def test_bd_permite_solapar_reservas_canceladas(self):
        inicio = self.hoy + timedelta(days=5)
        self._crear_reserva_directa(inicio, noches=3)
        self._crear_reserva_directa(inicio + timedelta(days=1), noches=1, estado='Cancelada')

        self.assertEqual(Reservacion.objects.count(), 2)


class SoloAlojadosTests(BaseIntegridadReservasTests):
    def test_solo_alojados_incluye_acompanantes(self):
        acompanante = self._crear_huesped('11111111', 'Luis', 'Gómez')
        no_alojado = self._crear_huesped('99999999', 'Pedro', 'Ruiz')
        reserva = self._crear_reserva(
            inicio=self.hoy, acompanantes=[acompanante.id]
        )
        services.realizar_checkin(reserva.id, self.usuario)

        respuesta = self.cliente.get(
            reverse('lista_huespedes') + '?solo_alojados=1'
        )

        self.assertEqual(respuesta.status_code, 200)
        ids = {item['id'] for item in respuesta.data}
        self.assertIn(self.huesped.id, ids)
        self.assertIn(acompanante.id, ids)
        self.assertNotIn(no_alojado.id, ids)
