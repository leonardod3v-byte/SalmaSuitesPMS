<script lang="ts">
    import { onMount } from 'svelte';
    import { goto } from '$app/navigation';
    import PageHeader from '$components/ui/PageHeader.svelte';
    import Button from '$components/ui/Button.svelte';
    import Modal from '$components/ui/Modal.svelte';
    import Loading from '$components/ui/Loading.svelte';
    import Tabs from '$components/ui/Tabs.svelte';
    import DatePicker from '$components/ui/DatePicker.svelte';
    import Input from '$components/ui/Input.svelte';
    import Select from '$components/ui/Select.svelte';
    import Icon from '$components/ui/Icons.svelte';
    import BookingCalendar from '$components/reservaciones/BookingCalendar.svelte';
    import ReservaForm from '$components/reservaciones/ReservaForm.svelte';
    import { fetchReservaciones, fetchReservasCalendario } from '$lib/services/reservaciones';
    import { fetchHabitaciones } from '$lib/services/habitaciones';
    import { toast } from '$lib/stores/toast';
    import type { Reservacion } from '$lib/types/reservacion';
    import type { Habitacion } from '$lib/types/habitacion';
    import { abrirBlobEnPestana } from '$utils/blob';

    let reservaciones = $state<Reservacion[]>([]);
    let habitaciones = $state<Habitacion[]>([]);
    let cargando = $state(true);
    let error = $state('');
    let vista = $state<'calendario' | 'lista'>('calendario');
    let semanaInicio = $state(getLunes());

    let fechaDesde = $state('');
    let fechaHasta = $state('');
    let filtroEstado = $state<string>('todas');
    let filtroHabitacion = $state<string>('todas');
    let busqueda = $state('');

    let mostrarForm = $state(false);

    const ESTADOS = ['Confirmada', 'EnCurso', 'Finalizada', 'Cancelada', 'NoShow'];

    const pad = (n: number) => String(n).padStart(2, '0');

    /** Fecha YYYY-MM-DD en calendario LOCAL (toISOString() usa UTC y desplaza días). */
    function fechaISO(d: Date): string {
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    }

    function getLunes(base: Date = new Date()): Date {
        const dia = base.getDay();
        const diff = dia === 0 ? -6 : 1 - dia;
        const lunes = new Date(base.getFullYear(), base.getMonth(), base.getDate());
        lunes.setDate(lunes.getDate() + diff);
        return lunes;
    }

    function fechaSemanaFin(inicio: Date): string {
        const fin = new Date(inicio.getFullYear(), inicio.getMonth(), inicio.getDate() + 6);
        return fechaISO(fin);
    }

    async function cargarReservaciones() {
        cargando = true;
        error = '';
        try {
            // Calendario: solo la semana visible (evita traer todo el histórico).
            // Lista: todo el histórico o el rango de fechas elegido por el usuario.
            let peticionReservas: Promise<Reservacion[]>;
            if (vista === 'calendario') {
                peticionReservas = fetchReservasCalendario(
                    fechaISO(semanaInicio),
                    fechaSemanaFin(semanaInicio)
                );
            } else {
                const params = new URLSearchParams();
                if (fechaDesde) params.set('desde', fechaDesde);
                if (fechaHasta) params.set('hasta', fechaHasta);
                const query = params.toString();
                peticionReservas = fetchReservaciones(query || undefined);
            }

            const [r, h] = await Promise.all([
                peticionReservas,
                fetchHabitaciones(),
            ]);
            reservaciones = r;
            habitaciones = h;
        } catch (e: unknown) {
            error = e instanceof Error ? e.message : 'Error al cargar reservaciones';
        } finally {
            cargando = false;
        }
    }

    onMount(() => {
        cargarReservaciones();
    });

    async function cambiarVista(nuevaVista: string) {
        vista = nuevaVista as 'calendario' | 'lista';
        await cargarReservaciones();
    }

    // ── Navegación del calendario ───────────────────────────────────────────
    // OJO: las instancias de Date no son proxies reactivos en Svelte 5.
    // Hay que REASIGNAR una fecha nueva; mutar con setDate() no invalida
    // el $state y la vista no se actualizaría.
    function cambiarSemana(deltaSemanas: number) {
        semanaInicio = new Date(
            semanaInicio.getFullYear(),
            semanaInicio.getMonth(),
            semanaInicio.getDate() + deltaSemanas * 7
        );
        if (vista === 'calendario') cargarReservaciones();
    }

    function irAHoy() {
        semanaInicio = getLunes();
        if (vista === 'calendario') cargarReservaciones();
    }

    /** Lleva la semana visible a la que contiene la fecha indicada (YYYY-MM-DD). */
    function irASemanaDe(fecha: string) {
        const [y, m, d] = fecha.split('-').map(Number);
        if (!y || !m || !d) return;
        semanaInicio = getLunes(new Date(y, m - 1, d));
    }

    /** Al cambiar un extremo del rango, salta a la semana donde empieza el filtro. */
    function onCambioRango() {
        const referencia = fechaDesde || fechaHasta;
        if (referencia) irASemanaDe(referencia);
        cargarReservaciones();
    }

    function limpiarFiltros() {
        fechaDesde = '';
        fechaHasta = '';
        filtroEstado = 'todas';
        filtroHabitacion = 'todas';
        busqueda = '';
        semanaInicio = getLunes();
        cargarReservaciones();
    }

    async function refrescar() {
        await cargarReservaciones();
    }

    function onCeldaClick(_habNum: string, _fecha: string, reservaId: number | null) {
        if (reservaId !== null) {
            goto(`/reservaciones/${reservaId}`);
        }
    }

    async function descargarRegistroSemanal() {
        try {
            const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';
            const fecha = fechaISO(semanaInicio);

            const res = await fetch(`${apiUrl}/reportes/registro-reservaciones/?fecha=${fecha}`, {
                credentials: 'include'
            });

            if (!res.ok) {
                throw new Error('Error al generar el reporte');
            }

            const blob = await res.blob();
            if (!abrirBlobEnPestana(blob)) {
                throw new Error('El navegador bloqueó la pestaña del PDF. Habilita las ventanas emergentes e inténtalo de nuevo.');
            }
        } catch (err: any) {
            toast.error(err.message || 'Error al abrir el PDF');
        }
    }

    // ── Filtros (una sola fuente de verdad para calendario y lista) ────────
    let filtradas = $derived.by(() => {
        const texto = busqueda.trim().toLowerCase();

        return reservaciones.filter(r => {
            if (filtroEstado !== 'todas' && r.estado !== filtroEstado) return false;

            if (filtroHabitacion !== 'todas' && r.habitacion_numero !== filtroHabitacion) return false;

            // Solapamiento por rango: la reserva ocupa [entrada, salida).
            if (fechaDesde && r.fecha_salida < fechaDesde) return false;
            if (fechaHasta && r.fecha_entrada > fechaHasta) return false;

            if (texto) {
                const buscable = [
                    r.huesped_nombre,
                    r.huesped_documento,
                    r.habitacion_numero,
                    r.empresa_nombre,
                    `#${r.id}`,
                ]
                    .filter((v): v is string => Boolean(v))
                    .join(' ')
                    .toLowerCase();

                if (!buscable.includes(texto)) return false;
            }

            return true;
        });
    });

    let tieneFiltros = $derived(
        filtroEstado !== 'todas' ||
        filtroHabitacion !== 'todas' ||
        busqueda.trim() !== '' ||
        fechaDesde !== '' ||
        fechaHasta !== ''
    );

    const opcionesEstado = $derived([
        { value: 'todas', label: 'Todos los estados' },
        ...ESTADOS.map(e => ({ value: e, label: e === 'EnCurso' ? 'En Curso' : e })),
    ]);

    const opcionesHabitacion = $derived([
        { value: 'todas', label: 'Todas las habitaciones' },
        ...habitaciones
            .slice()
            .sort((a, b) => a.numero.localeCompare(b.numero, 'es', { numeric: true }))
            .map(h => ({ value: h.numero, label: `Hab. ${h.numero} — ${h.categoria_tipo}` })),
    ]);

    // Estructura estable para el calendario: al filtrar por habitación,
    // el calendario muestra únicamente esa fila (no solo sus reservas).
    const habitacionesCalendario = $derived(
        habitaciones
            .filter(h => filtroHabitacion === 'todas' || h.numero === filtroHabitacion)
            .map(h => ({
                numero: h.numero,
                tipo_nombre: h.categoria_tipo,
                piso: h.piso,
            }))
    );

    const rangoSemana = $derived.by(() => {
        const fin = new Date(
            semanaInicio.getFullYear(),
            semanaInicio.getMonth(),
            semanaInicio.getDate() + 6
        );
        const fmt = (d: Date) =>
            d.toLocaleDateString('es-VE', { day: '2-digit', month: 'short', year: 'numeric' });
        return `${fmt(semanaInicio)} — ${fmt(fin)}`;
    });

    // Colores para el badge del estado
    const estadoClases: Record<string, string> = {
        'Confirmada': 'bg-hotel-info/10 text-hotel-info-light border-hotel-info/30',
        'EnCurso': 'bg-hotel-gold/10 text-hotel-gold-light border-hotel-gold/30',
        'Finalizada': 'bg-hotel-success/10 text-hotel-success-light border-hotel-success/30',
        'Cancelada': 'bg-hotel-error/10 text-hotel-error-light border-hotel-error/30',
        'NoShow': 'bg-hotel-text-tertiary/10 text-hotel-text-tertiary border-hotel-text-tertiary/30',
    };

    function formatFecha(fecha: string) {
        const d = new Date(fecha + 'T12:00:00');
        return d.toLocaleDateString('es-VE', { day: '2-digit', month: 'short', year: 'numeric' });
    }
</script>

<svelte:head>
    <title>Reservaciones | SalmaSuitesPMS</title>
</svelte:head>

<PageHeader title="Reservaciones" subtitle="{filtradas.length} de {reservaciones.length} reservas">
    <div class="flex items-center gap-2">
        <Button variant="secondary" size="md" onclick={descargarRegistroSemanal}>
            <span class="flex items-center gap-1.5">
                <Icon name="file" class="w-4 h-4" />
                Registro semanal
            </span>
        </Button>

        <Button variant="gold" size="md" onclick={() => mostrarForm = true}>
            <span class="flex items-center gap-1.5">
                <Icon name="plus" class="w-4 h-4" />
                Nueva reservación
            </span>
        </Button>
    </div>
</PageHeader>

{#if cargando}
    <Loading type="dashboard" message="Cargando reservaciones..." />
{:else if error}
    <div class="text-center p-8 bg-hotel-error/5 border border-hotel-error/20 rounded-2xl">
        <p class="text-hotel-error-light font-bold uppercase tracking-widest text-xs mb-4">{error}</p>
        <Button variant="gold" size="sm" onclick={cargarReservaciones}>Reintentar</Button>
    </div>
{:else}
    <div class="space-y-6">

        <!-- Barra de Filtros (afecta al calendario y a la lista) -->
        <div class="space-y-3 p-4 rounded-2xl bg-hotel-surface/40 border border-hotel-border">
            <div class="flex flex-col xl:flex-row xl:items-end gap-3">
                <div class="w-full xl:flex-1">
                    <Input
                        type="search"
                        placeholder="Buscar huésped, documento, habitación, empresa o #reserva..."
                        bind:value={busqueda}
                    />
                </div>

                <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full xl:w-auto">
                    <div class="min-w-48">
                        <Select label="Estado" bind:value={filtroEstado} options={opcionesEstado} placeholder="" />
                    </div>
                    <div class="min-w-52">
                        <Select label="Habitación" bind:value={filtroHabitacion} options={opcionesHabitacion} placeholder="" />
                    </div>
                </div>
            </div>

            <div class="flex flex-col md:flex-row md:items-end md:justify-between gap-3">
                <div class="flex flex-wrap items-end gap-3">
                    <div class="w-full sm:w-44">
                        <DatePicker label="Desde" bind:value={fechaDesde} onchange={onCambioRango} />
                    </div>
                    <div class="w-full sm:w-44">
                        <DatePicker label="Hasta" bind:value={fechaHasta} onchange={onCambioRango} />
                    </div>
                    <Button variant="gold" size="md" onclick={onCambioRango}>
                        <span class="flex items-center gap-1.5">
                            <Icon name="search" class="w-4 h-4" />
                            <span class="hidden sm:inline">Aplicar</span>
                        </span>
                    </Button>
                    {#if tieneFiltros}
                        <Button variant="ghost" size="md" onclick={limpiarFiltros}>Limpiar</Button>
                    {/if}
                </div>

                <div class="flex items-center gap-2">
                    <Tabs
                        tabs={[{ key: 'calendario', label: 'Calendario' }, { key: 'lista', label: 'Lista' }]}
                        active={vista}
                        onchange={cambiarVista}
                    />
                </div>
            </div>
        </div>

        {#if vista === 'calendario'}
            <!-- Navegación de semanas -->
            <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 px-2">
                <div class="flex items-center gap-2">
                    <Button variant="secondary" size="sm" onclick={() => cambiarSemana(-1)}>
                        <span class="flex items-center gap-1">
                            <Icon name="chevron-left" class="w-4 h-4" />
                            <span class="hidden sm:inline">Anterior</span>
                        </span>
                    </Button>
                    <Button variant="ghost" size="sm" onclick={irAHoy}>Hoy</Button>
                    <Button variant="secondary" size="sm" onclick={() => cambiarSemana(1)}>
                        <span class="flex items-center gap-1">
                            <span class="hidden sm:inline">Siguiente</span>
                            <Icon name="chevron-right" class="w-4 h-4" />
                        </span>
                    </Button>
                    <p class="ml-1 text-[10px] font-black uppercase tracking-widest text-hotel-text-tertiary">{rangoSemana}</p>
                </div>

                <p class="text-[10px] font-bold uppercase tracking-widest text-hotel-text-tertiary">
                    {filtradas.length} {filtradas.length === 1 ? 'reserva' : 'reservas'} tras los filtros
                </p>
            </div>

            {#if filtradas.length === 0 && tieneFiltros}
                <div class="px-4 py-3 rounded-xl bg-hotel-surface border border-hotel-border text-center">
                    <p class="text-[11px] font-bold uppercase tracking-widest text-hotel-text-tertiary">
                        Ninguna reserva coincide con los filtros aplicados
                    </p>
                </div>
            {/if}

            <BookingCalendar
                reservas={filtradas}
                habitaciones={habitacionesCalendario}
                semanaInicio={semanaInicio}
                onCeldaClick={onCeldaClick}
            />
        {:else}
            <!-- Vista de Lista -->
            <div class="bg-hotel-surface rounded-2xl border border-hotel-border shadow-hotel-sm overflow-hidden">

                <!-- Filtros rápidos por estado -->
                <div class="p-4 border-b border-hotel-border/50 flex flex-wrap gap-2 bg-hotel-bg/20">
                    <button
                        onclick={() => filtroEstado = 'todas'}
                        class="px-3 py-1.5 rounded-lg text-[10px] font-bold uppercase tracking-wider transition-all border
                        {filtroEstado === 'todas' ? 'bg-hotel-gold text-hotel-bg border-hotel-gold' : 'bg-transparent border-transparent text-hotel-text-tertiary hover:text-hotel-text-secondary'}"
                    >
                        Todas ({reservaciones.length})
                    </button>
                    {#each ESTADOS as estado}
                        {@const count = reservaciones.filter(r => r.estado === estado).length}
                        {#if count > 0}
                            <button
                                onclick={() => filtroEstado = estado}
                                class="px-3 py-1.5 rounded-lg text-[10px] font-bold uppercase tracking-wider transition-all border
                                {filtroEstado === estado ? 'bg-hotel-surface text-hotel-text-primary border-hotel-border shadow-sm' : 'bg-transparent border-transparent text-hotel-text-tertiary hover:text-hotel-text-secondary'}"
                            >
                                {estado === 'EnCurso' ? 'En Curso' : estado} ({count})
                            </button>
                        {/if}
                    {/each}
                </div>

                <div class="overflow-x-auto">
                    <table class="w-full text-sm">
                        <thead>
                            <tr class="border-b border-hotel-border text-[10px] uppercase tracking-widest text-hotel-text-tertiary text-left bg-hotel-bg/10">
                                <th class="p-4 font-bold">Reserva</th>
                                <th class="p-4 font-bold">Huésped</th>
                                <th class="p-4 font-bold">Habitación</th>
                                <th class="p-4 font-bold hidden md:table-cell">Estadía</th>
                                <th class="p-4 font-bold text-right">Total</th>
                                <th class="p-4 font-bold text-center">Estado</th>
                                <th class="p-4 font-bold text-right">Acciones</th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each filtradas as r (r.id)}
                                <tr class="border-b border-hotel-border/30 hover:bg-hotel-surface-hover transition-colors group">

                                    <!-- ID y Factura -->
                                    <td class="p-4">
                                        <p class="font-display font-bold italic text-base text-hotel-text-primary group-hover:text-hotel-gold transition-colors">
                                            #{r.id}
                                        </p>
                                        {#if r.requiere_factura}
                                            <span class="inline-block mt-1 px-1.5 py-0.5 rounded text-[8px] font-black uppercase bg-hotel-vip/20 text-hotel-vip-light border border-hotel-vip/30">
                                                Factura
                                            </span>
                                        {/if}
                                    </td>

                                    <!-- Huésped -->
                                    <td class="p-4">
                                        <div class="flex items-center gap-1.5">
                                            <p class="font-bold text-hotel-text-primary text-sm">{r.huesped_nombre}</p>
                                            {#if r.empresa_nombre}
                                                <span class="px-1 py-0.5 rounded text-[8px] font-black uppercase bg-hotel-vip/20 text-hotel-vip-light border border-hotel-vip/30" title={r.empresa_nombre}>
                                                    Empresa
                                                </span>
                                            {/if}
                                        </div>
                                        <p class="text-[10px] text-hotel-text-tertiary">{r.huesped_documento}</p>
                                    </td>

                                    <!-- Habitación -->
                                    <td class="p-4">
                                        <span class="text-hotel-text-primary font-bold text-sm">
                                            Hab. <span class="text-hotel-gold">{r.habitacion_numero}</span>
                                        </span>
                                    </td>

                                    <!-- Fechas -->
                                    <td class="p-4 hidden md:table-cell">
                                        <p class="text-xs text-hotel-text-secondary">{formatFecha(r.fecha_entrada)}</p>
                                        <p class="text-[10px] text-hotel-text-tertiary my-0.5">al {formatFecha(r.fecha_salida)}</p>
                                        <p class="text-[9px] font-bold text-hotel-gold uppercase tracking-wider">{r.numero_noches} noches</p>
                                    </td>

                                    <!-- Total -->
                                    <td class="p-4 text-right">
                                        <p class="font-bold text-hotel-text-primary text-sm">${r.monto_total_final}</p>
                                        {#if parseFloat(r.saldo_pendiente) > 0}
                                            <p class="text-[10px] font-bold text-hotel-error-light mt-1">Saldo: ${r.saldo_pendiente}</p>
                                        {:else}
                                            <p class="text-[10px] font-bold text-hotel-success-light mt-1">Saldado</p>
                                        {/if}
                                    </td>

                                    <!-- Estado -->
                                    <td class="p-4 text-center">
                                        <span class="inline-block px-2.5 py-1 rounded-full text-[9px] font-black uppercase tracking-wider border {estadoClases[r.estado] || ''}">
                                            {r.estado === 'EnCurso' ? 'En Curso' : r.estado}
                                        </span>
                                    </td>

                                    <!-- Acciones -->
                                    <td class="p-4 text-right">
                                        <Button variant="ghost" size="sm" onclick={() => goto(`/reservaciones/${r.id}`)}>
                                            Ver Detalle →
                                        </Button>
                                    </td>
                                </tr>
                            {:else}
                                <tr>
                                    <td colspan="7" class="p-10 text-center">
                                        <p class="text-hotel-text-tertiary text-xs uppercase tracking-widest mb-2">
                                            No hay reservas {filtroEstado !== 'todas' ? `en estado "${filtroEstado}"` : 'con los filtros aplicados'}
                                        </p>
                                        {#if tieneFiltros}
                                            <Button variant="ghost" size="sm" onclick={limpiarFiltros}>Ver todas</Button>
                                        {/if}
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                </div>
            </div>
        {/if}
    </div>
{/if}

{#if mostrarForm}
    <Modal title="Nueva Reservación" onclose={() => { mostrarForm = false; refrescar(); }}>
        <ReservaForm onclose={() => { mostrarForm = false; refrescar(); }} />
    </Modal>
{/if}
