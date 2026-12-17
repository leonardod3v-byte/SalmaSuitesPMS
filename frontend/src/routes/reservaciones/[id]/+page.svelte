<script lang="ts">
    import { onMount } from 'svelte';
    import { page } from '$app/stores';
    import { goto } from '$app/navigation';
    import { toast } from '$lib/stores/toast';
    import PageHeader from '$components/ui/PageHeader.svelte';
    import Button from '$components/ui/Button.svelte';
    import Modal from '$components/ui/Modal.svelte';
    import Textarea from '$components/ui/Textarea.svelte';
    import Loading from '$components/ui/Loading.svelte';
    import Icon from '$components/ui/Icons.svelte';
    import CheckInForm from '$components/reservaciones/CheckInForm.svelte';
    import CheckOutForm from '$components/reservaciones/CheckOutForm.svelte';
    import ConsumoSelector from '$components/reservaciones/ConsumoSelector.svelte';
    import PagoRegistro from '$components/reservaciones/PagoRegistro.svelte';
    import {
        fetchReservacion,
        fetchConsumos,
        fetchPagos,
        cancelarReservacion,
        fetchResumenCancelacion,
    } from '$lib/services/reservaciones';
    import type {
        Reservacion,
        Consumo,
        Pago,
        ResumenCancelacion,
    } from '$lib/types/reservacion';
    import { abrirBlobEnPestana } from '$utils/blob';

    let reservacion = $state<Reservacion | null>(null);
    let consumos = $state<Consumo[]>([]);
    let pagos = $state<Pago[]>([]);
    let cargando = $state(true);
    let error = $state('');

    let mostrarCheckin = $state(false);
    let mostrarCheckout = $state(false);
    let mostrarConsumo = $state(false);
    let mostrarPago = $state(false);
    let mostrarCancelar = $state(false);

    let motivoCancelacion = $state('');
    let actaCancelacion = $state('');
    let cancelando = $state(false);
    let errorCancelacion = $state('');
    let resumenCancelacion = $state<ResumenCancelacion | null>(null);
    let cargandoResumenCancelacion = $state(false);
    let errorResumenCancelacion = $state('');

    let saldoPendiente = $derived(parseFloat(reservacion?.saldo_pendiente || '0'));
    let acompanantes = $derived(reservacion?.acompanantes || []);
    let totalPersonas = $derived(1 + acompanantes.length);
    let esEmpresa = $derived(!!reservacion?.empresa_nombre);

    const estadoClases: Record<string, string> = {
        'Confirmada': 'bg-hotel-info/10 text-hotel-info-light border-hotel-info/30',
        'EnCurso': 'bg-hotel-gold/10 text-hotel-gold-light border-hotel-gold/30',
        'Finalizada': 'bg-hotel-success/10 text-hotel-success-light border-hotel-success/30',
        'Cancelada': 'bg-hotel-error/10 text-hotel-error-light border-hotel-error/30',
        'NoShow': 'bg-hotel-text-tertiary/10 text-hotel-text-tertiary border-hotel-text-tertiary/30',
    };

    onMount(async () => {
        const id = Number($page.params.id);
        await cargarDatos(id);
    });

    async function cargarDatos(id: number) {
        cargando = true;
        try {
            const [r, c, p] = await Promise.all([
                fetchReservacion(id),
                fetchConsumos(id),
                fetchPagos(id),
            ]);
            reservacion = r;
            consumos = c;
            pagos = p;
        } catch (e: any) {
            error = e.message;
        } finally {
            cargando = false;
        }
    }

    async function refrescar() {
        if (!reservacion) return;
        await cargarDatos(reservacion.id);
    }

    async function abrirCancelar() {
        motivoCancelacion = '';
        actaCancelacion = '';
        errorCancelacion = '';
        errorResumenCancelacion = '';
        resumenCancelacion = null;
        mostrarCancelar = true;

        if (!reservacion) return;
        cargandoResumenCancelacion = true;
        try {
            resumenCancelacion = await fetchResumenCancelacion(reservacion.id);
        } catch (e: any) {
            errorResumenCancelacion =
                e.message || 'No se pudo calcular la liquidación de la cancelación.';
        } finally {
            cargandoResumenCancelacion = false;
        }
    }

    async function ejecutarCancelacion() {
        if (!reservacion || cancelando) return;
        const motivo = motivoCancelacion.trim();
        if (!motivo) {
            errorCancelacion = 'Indica el motivo de la cancelación.';
            return;
        }
        cancelando = true;
        errorCancelacion = '';
        try {
            const cancelada = await cancelarReservacion(
                reservacion.id,
                motivo,
                actaCancelacion.trim() || undefined
            );
            const reembolso = parseFloat(cancelada.monto_reembolso || '0');
            if (reembolso > 0) {
                toast.success(
                    `Reserva cancelada. Reembolso a devolver: $${reembolso.toFixed(2)}.`
                );
            } else {
                toast.success('Reserva cancelada.');
            }
            mostrarCancelar = false;
            // Se queda en el detalle para que el usuario vea el reembolso y
            // el saldo final de la cancelación.
            await refrescar();
        } catch (e: any) {
            errorCancelacion = e.message || 'No se pudo cancelar la reserva.';
        } finally {
            cancelando = false;
        }
    }

    function volver() {
        goto('/reservaciones', { invalidateAll: true });
    }

    async function abrirHojaRegistro() {
        if (!reservacion) return;
        try {
            const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';

            const res = await fetch(`${apiUrl}/reportes/hoja-huesped/${reservacion.id}/`, {
                credentials: 'include'
            });

            if (!res.ok) throw new Error('Error al generar la hoja');

            const blob = await res.blob();
            if (!abrirBlobEnPestana(blob)) {
                throw new Error('El navegador bloqueó la pestaña del PDF. Habilita las ventanas emergentes e inténtalo de nuevo.');
            }
        } catch (err: any) {
            toast.error(err.message || 'Error al abrir la hoja');
        }
    }
</script>

<svelte:head>
    <title>Reserva #{reservacion?.id || '...'} | SalmaSuitesPMS</title>
</svelte:head>

{#if cargando}
    <Loading type="dashboard" message="Cargando reserva..." />
{:else if error}
    <div class="text-center p-8">
        <p class="text-hotel-error-light font-bold uppercase tracking-widest text-xs mb-4">{error}</p>
        <Button variant="gold" size="md" onclick={volver}>Volver</Button>
    </div>
{:else if reservacion}
    <PageHeader
        title="Reserva #{reservacion.id}"
        subtitle="{reservacion.huesped_nombre} · Hab. #{reservacion.habitacion_numero} · {totalPersonas} {(totalPersonas === 1 ? 'persona' : 'personas')}"
    >
        <div class="flex flex-wrap gap-2">
            {#if reservacion.estado === 'Confirmada'}
                <Button variant="success" size="md" onclick={() => mostrarCheckin = true}>
                    <span class="flex items-center gap-1.5">
                        <Icon name="checkIn" class="w-4 h-4" /> Check-in
                    </span>
                </Button>
                <Button variant="danger" size="md" onclick={abrirCancelar}>
                    <span class="flex items-center gap-1.5">
                        <Icon name="close" class="w-4 h-4" /> Cancelar
                    </span>
                </Button>
            {:else if reservacion.estado === 'EnCurso'}
                <Button variant="gold" size="md" onclick={() => mostrarCheckout = true}>
                    <span class="flex items-center gap-1.5">
                        <Icon name="checkOut" class="w-4 h-4" /> Check-out
                    </span>
                </Button>
                <Button variant="secondary" size="md" onclick={() => mostrarConsumo = true}>
                    <span class="flex items-center gap-1.5">
                        <Icon name="plus" class="w-4 h-4" /> Consumo
                    </span>
                </Button>
                {#if saldoPendiente > 0}
                    <Button variant="secondary" size="md" onclick={() => mostrarPago = true}>
                        <span class="flex items-center gap-1.5">
                            <Icon name="dinero" class="w-4 h-4" /> Pago
                        </span>
                    </Button>
                {/if}
            {/if}

            <Button variant="secondary" size="sm" onclick={abrirHojaRegistro}>
                <span class="flex items-center gap-1.5">
                    <Icon name="file" class="w-4 h-4" /> Hoja de Registro
                </span>
            </Button>

            <Button variant="ghost" size="md" onclick={volver}>Volver</Button>
        </div>
    </PageHeader>

    <div class="space-y-6">

        <!-- FILA SUPERIOR: Info + Finanzas -->
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">

            <!-- Info de la reserva -->
            <div class="lg:col-span-2 bg-hotel-surface rounded-2xl border border-hotel-border p-6">
                <!-- Encabezado -->
                <div>
                    <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-1">Huésped Titular</p>
                    <div class="flex items-center gap-2">
                        <p class="text-lg font-bold text-hotel-text-primary">{reservacion.huesped_nombre}</p>
                        {#if reservacion.huesped_titular_detalle?.categoria === 'VIP'}
                            <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-black uppercase tracking-wider bg-hotel-vip/10 text-hotel-vip-light border border-hotel-vip/30">
                                <svg class="w-3 h-3" fill="currentColor" viewBox="0 0 24 24"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>
                                VIP
                            </span>
                        {/if}
                    </div>
                    {#if reservacion.huesped_titular_detalle?.ocupacion_nombre}
                        <p class="text-[11px] text-hotel-text-tertiary mt-0.5">
                            {reservacion.huesped_titular_detalle.ocupacion_nombre}
                        </p>
                    {/if}
                </div>

                <!-- Datos -->
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-6">
                    <div>
                        <p class="text-[10px] uppercase text-hotel-text-tertiary mb-1">Habitación</p>
                        <p class="font-bold text-hotel-text-primary">#{reservacion.habitacion_numero}</p>
                    </div>
                    <div>
                        <p class="text-[10px] uppercase text-hotel-text-tertiary mb-1">Entrada</p>
                        <p class="font-medium text-hotel-text-primary text-sm">{reservacion.fecha_entrada}</p>
                    </div>
                    <div>
                        <p class="text-[10px] uppercase text-hotel-text-tertiary mb-1">Salida</p>
                        <p class="font-medium text-hotel-text-primary text-sm">{reservacion.fecha_salida}</p>
                    </div>
                    <div>
                        <p class="text-[10px] uppercase text-hotel-text-tertiary mb-1">Noches</p>
                        <p class="font-medium text-hotel-text-primary text-sm">{reservacion.numero_noches}</p>
                    </div>
                </div>

                <!-- Empresa (si aplica) -->
                {#if esEmpresa}
                    <div class="pt-4 border-t border-hotel-border/50">
                        <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-2">Empresa</p>
                        <div class="flex flex-wrap items-center gap-x-6 gap-y-1">
                            <div>
                                <p class="text-sm font-medium text-hotel-text-primary">{reservacion.empresa_nombre}</p>
                            </div>
                            {#if reservacion.empresa_rif}
                                <div class="flex items-center gap-1.5 text-xs text-hotel-text-tertiary">
                                    <span class="font-semibold">RIF</span>
                                    <span class="font-mono">{reservacion.empresa_rif}</span>
                                </div>
                            {/if}
                            {#if reservacion.requiere_factura}
                                <span class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary border-l border-hotel-border pl-3">
                                    Requiere factura
                                </span>
                            {/if}
                        </div>
                    </div>
                {/if}

                <!-- Acompañantes -->
                <div class="pt-4 border-t border-hotel-border/50">
                    <div class="flex items-center justify-between mb-3">
                        <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">
                            Acompañantes <span class="text-hotel-text-primary font-semibold">{acompanantes.length}</span>
                        </p>
                    </div>

                    {#if acompanantes.length === 0}
                        <p class="text-xs text-hotel-text-tertiary italic">Sin acompañantes registrados</p>
                    {:else}
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                            {#each acompanantes as a}
                                <div class="flex items-center gap-3 p-2.5 rounded-lg bg-hotel-bg/40 border border-hotel-border">
                                    <div
                                        class="w-8 h-8 rounded-full flex items-center justify-center text-[10px] font-bold shrink-0"
                                        style="background-color: {(a.huesped_detalle?.ocupacion_color || '#9E9E9E')}15; color: {a.huesped_detalle?.ocupacion_color || '#9E9E9E'}"
                                    >
                                        {a.huesped_detalle?.nombres?.charAt(0)}{a.huesped_detalle?.apellidos?.charAt(0)}
                                    </div>
                                    <div class="min-w-0 flex-1">
                                        <p class="text-xs font-medium text-hotel-text-primary truncate">
                                            {a.huesped_detalle?.nombres} {a.huesped_detalle?.apellidos}
                                        </p>
                                        <p class="text-[10px] text-hotel-text-tertiary truncate">
                                            {a.huesped_detalle?.tipo_documento}-{a.huesped_detalle?.numero_documento}
                                            {#if a.huesped_detalle?.edad}
                                                · {a.huesped_detalle.edad} años
                                            {/if}
                                        </p>
                                    </div>
                                </div>
                            {/each}
                        </div>
                    {/if}
                </div>
            </div>

            <!-- Resumen Financiero -->
            <div class="bg-hotel-surface rounded-2xl border border-hotel-border p-6 flex flex-col">
                <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-4">Resumen Financiero</p>

                <div class="space-y-2 text-sm flex-1">
                    <div class="flex justify-between">
                        <span class="text-hotel-text-secondary">Habitación</span>
                        <span class="text-hotel-text-primary">${reservacion.total_habitacion}</span>
                    </div>
                    <div class="flex justify-between">
                        <span class="text-hotel-text-secondary">Consumos</span>
                        <span class="text-hotel-text-primary">${reservacion.monto_total_consumos}</span>
                    </div>
                    <div class="flex justify-between pt-2 border-t border-hotel-border/50">
                        <span class="font-semibold text-hotel-text-primary">Total</span>
                        <span class="font-bold text-hotel-text-primary">${reservacion.monto_total_final}</span>
                    </div>
                    <div class="flex justify-between">
                        <span class="text-hotel-text-secondary">Pagado</span>
                        <span class="text-hotel-success-light">- ${reservacion.monto_pagado}</span>
                    </div>
                    {#if parseFloat(reservacion.monto_reembolso || '0') > 0}
                        <div class="flex justify-between">
                            <span class="text-hotel-text-secondary">Reembolso a devolver</span>
                            <span class="text-hotel-info-light">${reservacion.monto_reembolso}</span>
                        </div>
                    {/if}
                </div>

                <div class="mt-4 pt-4 border-t border-hotel-border/50">
                    <div class="flex justify-between items-baseline">
                        <span class="text-xs uppercase tracking-wider text-hotel-text-tertiary">
                            {saldoPendiente > 0 ? 'Saldo pendiente' : 'Saldado'}
                        </span>
                        <span class="text-xl font-bold {saldoPendiente > 0 ? 'text-hotel-error-light' : 'text-hotel-success-light'}">
                            ${reservacion.saldo_pendiente}
                        </span>
                    </div>
                </div>
            </div>
        </div>

        <!-- Consumos -->
        <div class="bg-hotel-surface rounded-2xl border border-hotel-border overflow-hidden">
            <div class="px-6 py-4 border-b border-hotel-border/50 flex justify-between items-center">
                <h3 class="text-sm font-semibold text-hotel-text-primary">Consumos</h3>
                <span class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">
                    {consumos.length} {(consumos.length === 1 ? 'registro' : 'registros')}
                </span>
            </div>

            {#if consumos.length > 0}
                <div class="overflow-x-auto">
                    <table class="w-full text-sm">
                        <thead>
                            <tr class="text-[10px] uppercase text-hotel-text-tertiary text-left border-b border-hotel-border/30">
                                <th class="px-6 py-3 font-medium">Fecha</th>
                                <th class="px-6 py-3 font-medium">Tipo</th>
                                <th class="px-6 py-3 font-medium hidden sm:table-cell">Producto</th>
                                <th class="px-6 py-3 font-medium">Descripción</th>
                                <th class="px-6 py-3 font-medium text-right">Total</th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each consumos as c}
                                <tr class="border-b border-hotel-border/20 last:border-0">
                                    <td class="px-6 py-3 text-hotel-text-secondary text-xs">{new Date(c.fecha_hora).toLocaleDateString()}</td>
                                    <td class="px-6 py-3 text-xs text-hotel-text-secondary">{c.tipo_consumo}</td>
                                    <td class="px-6 py-3 hidden sm:table-cell text-xs text-hotel-text-secondary">
                                        {c.producto_nombre || '—'}
                                    </td>
                                    <td class="px-6 py-3 text-xs text-hotel-text-secondary">{c.descripcion}</td>
                                    <td class="px-6 py-3 text-right font-medium text-hotel-text-primary">${c.total}</td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                </div>
            {:else}
                <div class="px-6 py-8 text-center">
                    <p class="text-xs text-hotel-text-tertiary">Sin consumos registrados</p>
                </div>
            {/if}
        </div>

        <!-- Pagos -->
        <div class="bg-hotel-surface rounded-2xl border border-hotel-border overflow-hidden">
            <div class="px-6 py-4 border-b border-hotel-border/50 flex justify-between items-center">
                <h3 class="text-sm font-semibold text-hotel-text-primary">Pagos</h3>
                <span class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">
                    {pagos.length} {(pagos.length === 1 ? 'registro' : 'registros')}
                </span>
            </div>

            {#if pagos.length > 0}
                <div class="overflow-x-auto">
                    <table class="w-full text-sm">
                        <thead>
                            <tr class="text-[10px] uppercase text-hotel-text-tertiary text-left border-b border-hotel-border/30">
                                <th class="px-6 py-3 font-medium">Fecha</th>
                                <th class="px-6 py-3 font-medium">Método</th>
                                <th class="px-6 py-3 font-medium hidden sm:table-cell">Referencia</th>
                                <th class="px-6 py-3 font-medium text-right">Monto</th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each pagos as p}
                                <tr class="border-b border-hotel-border/20 last:border-0">
                                    <td class="px-6 py-3 text-hotel-text-secondary text-xs">{new Date(p.fecha_hora).toLocaleDateString()}</td>
                                    <td class="px-6 py-3 text-xs text-hotel-text-secondary">{p.metodo_pago}</td>
                                    <td class="px-6 py-3 hidden sm:table-cell text-xs text-hotel-text-secondary">{p.numero_referencia || '—'}</td>
                                    <td class="px-6 py-3 text-right font-medium text-hotel-text-primary">${p.monto}</td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                </div>
            {:else}
                <div class="px-6 py-8 text-center">
                    <p class="text-xs text-hotel-text-tertiary">Sin pagos registrados</p>
                </div>
            {/if}
        </div>
    </div>
{/if}

{#if mostrarCheckin && reservacion}
    <Modal title="Check‑in" onclose={() => { mostrarCheckin = false; refrescar(); }}>
        <CheckInForm reservacion={reservacion} onclose={() => { mostrarCheckin = false; refrescar(); }} />
    </Modal>
{/if}
{#if mostrarCheckout && reservacion}
    <Modal title="Check‑out" onclose={() => { mostrarCheckout = false; refrescar(); }}>
        <CheckOutForm reservacion={reservacion} onclose={() => { mostrarCheckout = false; refrescar(); }} />
    </Modal>
{/if}
{#if mostrarConsumo && reservacion}
    <Modal title="Registrar Consumo" onclose={() => { mostrarConsumo = false; refrescar(); }}>
        <ConsumoSelector reservaId={reservacion.id} onclose={() => { mostrarConsumo = false; refrescar(); }} />
    </Modal>
{/if}
{#if mostrarPago && reservacion}
    <Modal title="Registrar Pago" onclose={() => { mostrarPago = false; refrescar(); }}>
        <PagoRegistro reservaId={reservacion.id} onclose={() => { mostrarPago = false; refrescar(); }} />
    </Modal>
{/if}

{#if mostrarCancelar && reservacion}
    <Modal
        title="Cancelar reserva #{reservacion.id}"
        subtitle="Esta acción no se puede deshacer"
        maxWidth="max-w-lg"
        onclose={() => { if (!cancelando) mostrarCancelar = false; }}
    >
        <div class="space-y-5">
            {#if errorCancelacion}
                <div class="flex items-center gap-2 p-3 rounded-xl bg-hotel-error/10 border border-hotel-error/20 text-hotel-error-light text-sm">
                    <Icon name="alert" class="w-4 h-4 shrink-0" />
                    {errorCancelacion}
                </div>
            {/if}

            <!-- Resumen de lo que se cancela -->
            <div class="p-4 rounded-2xl bg-hotel-surface border border-hotel-border space-y-2 text-sm">
                <div class="flex justify-between gap-3">
                    <span class="text-hotel-text-tertiary">Huésped</span>
                    <span class="font-semibold text-hotel-text-primary text-right">{reservacion.huesped_nombre}</span>
                </div>
                <div class="flex justify-between gap-3">
                    <span class="text-hotel-text-tertiary">Habitación</span>
                    <span class="font-semibold text-hotel-text-primary">#{reservacion.habitacion_numero}</span>
                </div>
                <div class="flex justify-between gap-3">
                    <span class="text-hotel-text-tertiary">Estancia</span>
                    <span class="text-hotel-text-primary text-right">{reservacion.fecha_entrada} → {reservacion.fecha_salida}</span>
                </div>
                <div class="flex justify-between gap-3 pt-2 border-t border-hotel-border/50">
                    <span class="text-hotel-text-tertiary">Total</span>
                    <span class="text-hotel-text-primary">${reservacion.monto_total_final}</span>
                </div>
                <div class="flex justify-between gap-3">
                    <span class="text-hotel-text-tertiary">Pagado</span>
                    <span class="text-hotel-success-light">${reservacion.monto_pagado}</span>
                </div>
                <div class="flex justify-between gap-3">
                    <span class="text-hotel-text-tertiary">Saldo pendiente</span>
                    <span class="font-semibold {saldoPendiente > 0 ? 'text-hotel-error-light' : 'text-hotel-success-light'}">
                        ${reservacion.saldo_pendiente}
                    </span>
                </div>
            </div>

            <!-- Liquidación estimada (P0-8): se calcula en el backend antes de cancelar -->
            {#if cargandoResumenCancelacion}
                <p class="text-xs text-hotel-text-tertiary">Calculando la liquidación de la cancelación...</p>
            {:else if errorResumenCancelacion}
                <p class="text-xs text-hotel-error-light">{errorResumenCancelacion}</p>
            {:else if resumenCancelacion}
                <div class="p-4 rounded-xl bg-hotel-bg/40 border border-hotel-border space-y-2">
                    <p class="text-[10px] font-bold uppercase tracking-wider text-hotel-gold">Liquidación estimada</p>
                    <div class="flex justify-between gap-3 text-xs">
                        <span class="text-hotel-text-tertiary">
                            Noches disfrutadas
                            {#if resumenCancelacion.estado === 'EnCurso'}
                                ({resumenCancelacion.noches_disfrutadas})
                            {:else}
                                (sin check-in)
                            {/if}
                        </span>
                        <span class="text-hotel-text-primary">${resumenCancelacion.cargo_habitacion}</span>
                    </div>
                    <div class="flex justify-between gap-3 text-xs">
                        <span class="text-hotel-text-tertiary">Consumos no reembolsables</span>
                        <span class="text-hotel-text-primary">${resumenCancelacion.total_consumos}</span>
                    </div>
                    <div class="flex justify-between gap-3 pt-2 border-t border-hotel-border/50 text-sm">
                        <span class="font-semibold text-hotel-text-primary">Cargos efectivos</span>
                        <span class="font-bold text-hotel-text-primary">${resumenCancelacion.cargos_efectivos}</span>
                    </div>
                    <div class="flex justify-between gap-3 text-sm">
                        <span class="font-semibold text-hotel-text-primary">Reembolso estimado</span>
                        <span class="font-bold {parseFloat(resumenCancelacion.monto_reembolso) > 0 ? 'text-hotel-info-light' : 'text-hotel-text-tertiary'}">
                            ${resumenCancelacion.monto_reembolso}
                        </span>
                    </div>
                    {#if parseFloat(resumenCancelacion.saldo_pendiente) > 0}
                        <div class="flex justify-between gap-3 text-sm">
                            <span class="font-semibold text-hotel-error-light">Saldo que quedaría</span>
                            <span class="font-bold text-hotel-error-light">${resumenCancelacion.saldo_pendiente}</span>
                        </div>
                    {/if}
                </div>
            {/if}

            <div class="p-4 rounded-xl bg-hotel-error/10 border border-hotel-error/20 space-y-2">
                <p class="text-xs font-bold uppercase tracking-wider text-hotel-error-light">Ten en cuenta</p>
                <ul class="text-xs text-hotel-text-secondary space-y-1 list-disc list-inside">
                    <li>La reserva pasará a estado <span class="font-semibold text-hotel-text-primary">Cancelada</span>.</li>
                    {#if reservacion.estado === 'EnCurso'}
                        <li>La habitación quedará en <span class="font-semibold text-hotel-text-primary">Limpieza</span> al liberarse.</li>
                    {/if}
                    {#if resumenCancelacion}
                        {#if parseFloat(resumenCancelacion.monto_reembolso) > 0}
                            <li>
                                Se registrará un reembolso de
                                <span class="font-semibold text-hotel-text-primary">${resumenCancelacion.monto_reembolso}</span>
                                en la reserva. El desembolso se gestiona con el huésped; no genera un movimiento de caja automático.
                            </li>
                        {:else if parseFloat(resumenCancelacion.saldo_pendiente) > 0}
                            <li>
                                Quedaría un saldo pendiente de
                                <span class="font-semibold text-hotel-text-primary">${resumenCancelacion.saldo_pendiente}</span>
                                por noches disfrutadas y consumos.
                            </li>
                        {:else}
                            <li>No hay reembolso ni saldo pendiente para esta cancelación.</li>
                        {/if}
                    {:else if parseFloat(reservacion.monto_pagado) > 0}
                        <li>Hay <span class="font-semibold text-hotel-text-primary">${reservacion.monto_pagado}</span> pagados: el reembolso se calculará al confirmar.</li>
                    {:else}
                        <li>No hay pagos registrados para esta reserva.</li>
                    {/if}
                    <li>El motivo y el acta quedarán guardados en la reserva.</li>
                </ul>
            </div>

            <Textarea
                label="Motivo de cancelación"
                bind:value={motivoCancelacion}
                placeholder="Ej: cambio de planes del huésped, error de reserva..."
                rows={3}
                required
            />

            <Textarea
                label="Acta / observaciones (opcional)"
                bind:value={actaCancelacion}
                placeholder="Detalles adicionales, acuerdos con el huésped..."
                rows={2}
            />

            <div class="flex flex-col sm:flex-row gap-3 pt-2">
                <Button
                    type="button"
                    variant="danger"
                    loading={cancelando}
                    onclick={ejecutarCancelacion}
                    fullWidth
                >
                    Confirmar cancelación
                </Button>
                <Button type="button" variant="ghost" disabled={cancelando} onclick={() => mostrarCancelar = false}>
                    Volver
                </Button>
            </div>
        </div>
    </Modal>
{/if}
