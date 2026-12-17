<script lang="ts">
    import { onMount } from 'svelte';
    import Button from '$components/ui/Button.svelte';
    import Icon from '$components/ui/Icons.svelte';
    import Loading from '$components/ui/Loading.svelte';
    import { fetchEstadoCuentaEmpresas } from '$lib/services/reportes';
    import type { EstadoCuentaEmpresas } from '$lib/types/reporte';

    let datos = $state<EstadoCuentaEmpresas | null>(null);
    let cargando = $state(false);
    let error = $state('');
    let soloConSaldo = $state(true);

    async function cargar() {
        cargando = true;
        error = '';
        try {
            datos = await fetchEstadoCuentaEmpresas({ soloConSaldo });
        } catch (e: any) {
            error = e.message || 'Error al cargar el estado de cuenta.';
        } finally {
            cargando = false;
        }
    }

    function alternarFiltro() {
        soloConSaldo = !soloConSaldo;
        cargar();
    }

    function formatNumber(val: string): string {
        return (parseFloat(val) || 0).toFixed(2);
    }

    onMount(cargar);
</script>

<div class="space-y-6">
    <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 p-4 rounded-2xl bg-hotel-surface/40 border border-hotel-border">
        <label class="flex items-center gap-2 cursor-pointer select-none">
            <input
                type="checkbox"
                checked={soloConSaldo}
                onchange={alternarFiltro}
                class="rounded border-hotel-border text-hotel-gold focus:ring-hotel-gold"
            />
            <span class="text-sm text-hotel-text-primary">Solo reservas con saldo pendiente</span>
        </label>
        <Button variant="gold" size="md" onclick={cargar}>
            <span class="flex items-center gap-1.5">
                <Icon name="search" class="w-4 h-4" /> Actualizar
            </span>
        </Button>
    </div>

    {#if cargando}
        <Loading type="dashboard" message="Cargando estado de cuenta por empresa..." />
    {:else if error}
        <div class="text-center p-8 bg-hotel-error/5 border border-hotel-error/20 rounded-2xl">
            <p class="text-hotel-error-light font-bold uppercase tracking-widest text-xs mb-4">{error}</p>
            <Button variant="gold" size="md" onclick={cargar}>Reintentar</Button>
        </div>
    {:else if datos}
        <div class="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div class="p-4 rounded-2xl bg-hotel-surface border border-hotel-border text-center shadow-sm">
                <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-1">Reservas</p>
                <p class="text-xl font-bold text-hotel-text-primary">{datos.totales.cantidad_reservas}</p>
            </div>
            <div class="p-4 rounded-2xl bg-hotel-surface border border-hotel-border text-center shadow-sm">
                <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-1">Total facturado</p>
                <p class="text-xl font-bold text-hotel-text-primary">${formatNumber(datos.totales.monto_total_final)}</p>
            </div>
            <div class="p-4 rounded-2xl bg-hotel-surface border border-hotel-border text-center shadow-sm">
                <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-1">Pagado</p>
                <p class="text-xl font-bold text-hotel-success-light">${formatNumber(datos.totales.monto_pagado)}</p>
            </div>
            <div class="p-4 rounded-2xl bg-hotel-surface border border-hotel-border text-center shadow-sm">
                <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary mb-1">Saldo pendiente</p>
                <p class="text-xl font-bold text-hotel-gold">${formatNumber(datos.totales.saldo_pendiente)}</p>
            </div>
        </div>

        {#if datos.empresas.length === 0}
            <div class="p-10 text-center rounded-2xl bg-hotel-surface border border-hotel-border text-hotel-text-tertiary uppercase tracking-widest text-xs">
                No hay reservas para mostrar con los filtros actuales.
            </div>
        {:else}
            <div class="space-y-4">
                {#each datos.empresas as grupo (grupo.id_empresa ?? `${grupo.nombre}-${grupo.rif}`)}
                    <div class="bg-hotel-surface rounded-2xl border border-hotel-border shadow-hotel-sm overflow-hidden">
                        <div class="p-4 border-b border-hotel-border/50 bg-hotel-bg/20 flex flex-col md:flex-row md:items-center justify-between gap-3">
                            <div>
                                <h3 class="font-display text-lg text-hotel-text-primary italic">
                                    {grupo.nombre}
                                </h3>
                                <p class="text-xs text-hotel-text-tertiary">
                                    {grupo.rif || 'Sin RIF'}
                                    {#if grupo.id_empresa !== null}
                                        · ID empresa #{grupo.id_empresa}
                                    {/if}
                                </p>
                            </div>
                            <div class="flex flex-wrap gap-4 text-sm">
                                <div>
                                    <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">Reservas</p>
                                    <p class="font-bold text-hotel-text-primary">{grupo.cantidad_reservas}</p>
                                </div>
                                <div>
                                    <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">Total</p>
                                    <p class="font-bold text-hotel-text-primary">${formatNumber(grupo.monto_total_final)}</p>
                                </div>
                                <div>
                                    <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">Pagado</p>
                                    <p class="font-bold text-hotel-success-light">${formatNumber(grupo.monto_pagado)}</p>
                                </div>
                                <div>
                                    <p class="text-[10px] uppercase tracking-wider text-hotel-text-tertiary">Saldo</p>
                                    <p class="font-bold text-hotel-gold">${formatNumber(grupo.saldo_pendiente)}</p>
                                </div>
                            </div>
                        </div>
                        <div class="overflow-x-auto">
                            <table class="w-full text-sm">
                                <thead>
                                    <tr class="border-b border-hotel-border text-[10px] uppercase tracking-widest text-hotel-text-tertiary text-left bg-hotel-bg/10">
                                        <th class="p-3 font-bold">Reserva</th>
                                        <th class="p-3 font-bold hidden md:table-cell">Huésped</th>
                                        <th class="p-3 font-bold">Estado</th>
                                        <th class="p-3 font-bold hidden sm:table-cell">Entrada</th>
                                        <th class="p-3 font-bold hidden sm:table-cell">Salida</th>
                                        <th class="p-3 font-bold text-right">Total</th>
                                        <th class="p-3 font-bold text-right">Pagado</th>
                                        <th class="p-3 font-bold text-right">Saldo</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {#each grupo.reservas as r (r.id)}
                                        <tr class="border-b border-hotel-border/30 hover:bg-hotel-surface-hover transition-colors">
                                            <td class="p-3">
                                                <a href="/reservaciones/{r.id}" class="text-hotel-gold hover:underline font-bold">#{r.id}</a>
                                            </td>
                                            <td class="p-3 text-hotel-text-primary hidden md:table-cell text-xs">{r.huesped}</td>
                                            <td class="p-3">
                                                <span class="px-2 py-0.5 rounded-md bg-hotel-bg border border-hotel-border text-[10px] font-medium text-hotel-text-secondary">
                                                    {r.estado}
                                                </span>
                                            </td>
                                            <td class="p-3 text-hotel-text-secondary hidden sm:table-cell text-xs">{r.fecha_entrada}</td>
                                            <td class="p-3 text-hotel-text-secondary hidden sm:table-cell text-xs">{r.fecha_salida}</td>
                                            <td class="p-3 text-right text-hotel-text-primary">${formatNumber(r.monto_total_final)}</td>
                                            <td class="p-3 text-right text-hotel-success-light">${formatNumber(r.monto_pagado)}</td>
                                            <td class="p-3 text-right font-bold text-hotel-gold">${formatNumber(r.saldo_pendiente)}</td>
                                        </tr>
                                    {/each}
                                </tbody>
                            </table>
                        </div>
                    </div>
                {/each}
            </div>
        {/if}
    {/if}
</div>
