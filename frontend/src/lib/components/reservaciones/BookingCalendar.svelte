<script lang="ts">
  import type { ReservaListItem } from '$lib/types/reservacion';
  import Icon from '$components/ui/Icons.svelte';

  type HabitacionCalendario = { numero: string; tipo_nombre: string; piso: number };

  let { reservas, habitaciones, semanaInicio, onCeldaClick }: {
    reservas:      ReservaListItem[];
    habitaciones:  HabitacionCalendario[];
    semanaInicio:  Date;
    onCeldaClick:  (hab: string, fecha: string, reservaId: number | null) => void;
  } = $props();

  const DIAS_ES = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'];

  const pad = (n: number) => String(n).padStart(2, '0');

  /**
   * Fecha en formato YYYY-MM-DD usando el calendario LOCAL.
   * No usamos toISOString(): convierte a UTC y desplaza el día en husos
   * horarios distintos de UTC (las celdas y las claves del mapa dejaban de
   * coincidir con las fechas devueltas por el backend).
   */
  const toISO = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

  const hoyISO = toISO(new Date());

  /** Parsea 'YYYY-MM-DD' a medianoche local sin pasar por UTC. */
  const parseFecha = (value: string): Date | null => {
    const [y, m, d] = value.split('-').map(Number);
    if (!y || !m || !d) return null;
    const date = new Date(y, m - 1, d);
    return Number.isNaN(date.getTime()) ? null : date;
  };

  const diasSemana = $derived.by(() => {
    // Copia normalizada a medianoche local para evitar mutar el prop.
    const base = new Date(semanaInicio.getFullYear(), semanaInicio.getMonth(), semanaInicio.getDate());

    return Array.from({ length: 7 }, (_, i) => {
      const date = new Date(base);
      date.setDate(base.getDate() + i);
      const fecha = toISO(date);

      return {
        date,
        fecha,
        etiqueta: DIAS_ES[i],
        cabecera: date.toLocaleDateString('es-VE', { day: '2-digit', month: '2-digit' }),
        isToday: fecha === hoyISO,
        isWeekend: date.getDay() === 0 || date.getDay() === 6,
      };
    });
  });

  /**
   * Índice `${numero_habitacion}-${fecha}` -> reserva.
   * Se recalcula por completo cada vez que cambia el arreglo `reservas`
   * (filtros nuevos = nuevo arreglo -> nuevo Map -> nuevas celdas).
   */
  const mapaReservas = $derived.by(() => {
    const map = new Map<string, ReservaListItem>();

    for (const r of reservas) {
      if (!r.habitacion_numero) continue;
      if (!r.fecha_entrada || !r.fecha_salida) continue;

      const current = parseFecha(r.fecha_entrada);
      const end = parseFecha(r.fecha_salida);
      if (!current || !end) continue;

      // Guarda contra datos corruptos (salida <= entrada) para no colgar el render.
      let guard = 0;
      while (current < end && guard < 1000) {
        map.set(`${r.habitacion_numero}-${toISO(current)}`, r);
        current.setDate(current.getDate() + 1);
        guard++;
      }
    }

    return map;
  });

  const mananaISO = (date: Date) => {
    const next = new Date(date);
    next.setDate(next.getDate() + 1);
    return toISO(next);
  };

  /**
   * Modelo de vista único: pisos -> habitaciones -> celdas.
   * Todo lo que pinta la tabla sale de este derivado, así que cualquier
   * cambio en `reservas`, `habitaciones` o `semanaInicio` reconstruye las
   * celdas y Svelte las vuelve a pintar (no depende de leer un Map dentro de
   * bloques each sin key).
   */
  const filas = $derived.by(() => {
    const mapa = mapaReservas;
    const dias = diasSemana;

    const porPiso = new Map<number, HabitacionCalendario[]>();
    for (const hab of habitaciones) {
      const lista = porPiso.get(hab.piso) ?? [];
      lista.push(hab);
      porPiso.set(hab.piso, lista);
    }

    return [...porPiso.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([piso, habs]) => ({
        piso,
        habitaciones: habs
          .slice()
          .sort((a, b) => a.numero.localeCompare(b.numero, 'es', { numeric: true }))
          .map((hab) => {
            const celdas = dias.map((dia) => {
              const reserva = mapa.get(`${hab.numero}-${dia.fecha}`) ?? null;

              return {
                fecha: dia.fecha,
                date: dia.date,
                reserva,
                isToday: dia.isToday,
                isWeekend: dia.isWeekend,
                isStart: reserva ? reserva.fecha_entrada === dia.fecha : false,
                isEnd: reserva ? reserva.fecha_salida === mananaISO(dia.date) : false,
              };
            });

            const pReserva = celdas.find((c) => c.reserva)?.reserva ?? null;
            return { hab, celdas, pReserva };
          }),
      }));
  });

  const getEstadoBadge = (estado: string) => {
    switch (estado) {
      case 'Confirmada': return 'bg-hotel-info/10 text-hotel-info-light border-hotel-info/30';
      case 'EnCurso': return 'bg-hotel-gold/10 text-hotel-gold-light border-hotel-gold/30';
      case 'Finalizada': return 'bg-hotel-success/10 text-hotel-success-light border-hotel-success/30';
      case 'Cancelada': return 'bg-hotel-error/10 text-hotel-error-light border-hotel-error/30';
      case 'NoShow': return 'bg-hotel-text-tertiary/10 text-hotel-text-tertiary border-hotel-text-tertiary/30';
      default: return 'bg-hotel-surface border-hotel-border text-hotel-text-secondary';
    }
  };

  const leyenda = $derived.by(() => {
    const map = new Map<string, string>();
    reservas.forEach(r => {
      if (r.ocupacion_nombre && r.ocupacion_color) {
        map.set(r.ocupacion_nombre, r.ocupacion_color);
      }
    });
    return Array.from(map.entries()).map(([nombre, color]) => ({ nombre, color }));
  });
</script>

<div class="overflow-hidden rounded-2xl border border-hotel-border bg-hotel-surface shadow-hotel-lg">
  <div class="overflow-x-auto custom-scrollbar">
    <table class="w-full border-collapse text-xs min-w-225">
      <thead>
        <tr class="bg-hotel-bg/50 backdrop-blur-sm">
          <th class="sticky left-0 z-20 bg-hotel-bg border-b border-r border-hotel-border px-4 py-4 text-left w-32 shadow-[4px_0_10px_-5px_rgba(0,0,0,0.1)]">
            <div class="space-y-1">
              <p class="text-[10px] font-black uppercase tracking-[0.2em] text-hotel-gold">Hab.</p>
              <p class="text-[9px] font-medium text-hotel-text-tertiary">Nivel</p>
            </div>
          </th>

          {#each diasSemana as dia (dia.fecha)}
            <th class="border-b border-r border-hotel-border/50 px-2 py-4 text-center min-w-22.5 transition-colors
              {dia.isToday ? 'bg-hotel-gold/15' : dia.isWeekend ? 'bg-hotel-bg/40' : ''}">
              <p class="font-black uppercase tracking-widest {dia.isToday ? 'text-hotel-gold' : 'text-hotel-text-secondary'}">{dia.etiqueta}</p>
              <p class="text-hotel-text-tertiary font-mono text-[10px]">{dia.cabecera}</p>
            </th>
          {/each}

          <th class="border-b border-l border-hotel-border px-4 py-4 text-left min-w-45 bg-hotel-bg/30">
            <p class="text-[10px] font-black uppercase tracking-[0.2em] text-hotel-text-tertiary">Huésped Titular</p>
          </th>
          <th class="border-b border-l border-hotel-border px-4 py-4 text-center w-28 bg-hotel-bg/30">
            <p class="text-[10px] font-black uppercase tracking-[0.2em] text-hotel-text-tertiary leading-tight">Estado</p>
          </th>
        </tr>
      </thead>

      <tbody>
        {#each filas as fila (fila.piso)}
          <tr class="select-none">
            <td colspan="10" class="bg-hotel-bg/80 px-4 py-1.5 text-[9px] font-black uppercase tracking-[0.3em] text-hotel-gold/70 border-y border-hotel-border/50">
              Piso {fila.piso} — {fila.piso === 1 ? 'Planta Principal' : 'Planta Superior'}
            </td>
          </tr>

          {#each fila.habitaciones as item (item.hab.numero)}
            <tr class="group hover:bg-hotel-surface-hover/60 transition-colors border-b border-hotel-border/20">
              <td class="sticky left-0 z-10 bg-hotel-surface group-hover:bg-hotel-bg border-r border-hotel-border px-4 py-3 shadow-[4px_0_10px_-5px_rgba(0,0,0,0.1)] transition-colors">
                <p class="font-display font-black italic text-base text-hotel-text-primary group-hover:text-hotel-gold transition-colors">
                  {item.hab.numero}
                </p>
                <p class="text-[9px] font-bold text-hotel-text-tertiary uppercase truncate leading-none mt-1">{item.hab.tipo_nombre}</p>
              </td>

              {#each item.celdas as celda (celda.fecha)}
                <td
                  class="border-r border-hotel-border/20 p-1 text-center cursor-pointer relative transition-all duration-200
                    {celda.isToday ? 'bg-hotel-gold/5' : celda.isWeekend ? 'bg-hotel-bg/20' : ''}
                    {!celda.reserva ? 'hover:bg-hotel-gold/10' : 'hover:bg-black/5'}"
                  onclick={() => onCeldaClick(item.hab.numero, celda.fecha, celda.reserva?.id ?? null)}
                >
                  <div class="flex items-center justify-center h-10">
                    {#if celda.reserva}
                      <div
                          class="w-8 h-8 rounded-full border-2 flex items-center justify-center transition-transform hover:scale-110 shadow-md relative group/tooltip"
                          style="background: {celda.reserva.ocupacion_color || '#9E9E9E'}15; border-color: {celda.reserva.ocupacion_color || '#9E9E9E'}; color: {celda.reserva.ocupacion_color || '#9E9E9E'}"
                      >
                        {#if celda.isStart}
                          <Icon name="arrow-right" class="w-4 h-4" />
                        {:else if celda.isEnd}
                          <Icon name="check" class="w-4 h-4" />
                        {:else}
                          <div class="w-2.5 h-2.5 rounded-full" style="background: {celda.reserva.ocupacion_color || '#9E9E9E'}"></div>
                        {/if}

                        <!-- Tooltip con nombre y empresa -->
                        <div class="absolute bottom-full mb-1 hidden group-hover/tooltip:block bg-hotel-bg border border-hotel-border text-white text-[9px] px-2 py-1 rounded shadow-lg whitespace-nowrap z-50 pointer-events-none">
                          {celda.reserva.huesped_nombre}
                          {#if celda.reserva.empresa_nombre}
                            <span class="block text-[8px] text-hotel-vip-light mt-0.5">🏢 {celda.reserva.empresa_nombre}</span>
                          {/if}
                        </div>
                      </div>
                    {:else}
                      <div class="w-8 h-8 rounded-full border-2 border-dashed border-hotel-border/40 opacity-0 group-hover:opacity-100 hover:border-hotel-gold/50 transition-all"></div>
                    {/if}
                  </div>
                </td>
              {/each}

              <td class="border-l border-hotel-border/40 px-4 py-2 bg-hotel-bg/10">
                {#if item.pReserva}
                  <div class="flex items-center gap-1.5">
                    <p class="text-[11px] font-black text-hotel-text-primary truncate max-w-40 uppercase" title="{item.pReserva.huesped_nombre}">
                      {item.pReserva.huesped_nombre}
                    </p>
                    {#if item.pReserva.empresa_nombre}
                      <span class="shrink-0 px-1 py-0.5 rounded text-[8px] font-black uppercase bg-hotel-vip/20 text-hotel-vip-light border border-hotel-vip/30" title="{item.pReserva.empresa_nombre}">
                        Empresa
                      </span>
                    {/if}
                  </div>
                  <p class="text-[9px] font-mono text-hotel-text-tertiary">{item.pReserva.huesped_documento}</p>
                {/if}
              </td>

              <td class="border-l border-hotel-border/40 px-4 py-2 text-center bg-hotel-bg/10">
                {#if item.pReserva}
                  <span class="inline-block px-2 py-0.5 rounded-md border text-[9px] font-black uppercase tracking-tighter {getEstadoBadge(item.pReserva.estado)}">
                    {item.pReserva.estado === 'EnCurso' ? 'En Curso' : item.pReserva.estado}
                  </span>
                {/if}
              </td>
            </tr>
          {/each}
        {/each}
      </tbody>
    </table>
  </div>
</div>

<div class="flex flex-wrap items-center gap-4 mt-6 px-2">
  <span class="text-[9px] font-black uppercase tracking-[0.2em] text-hotel-text-tertiary mr-2 border-r border-hotel-border pr-4">Simbología:</span>
  {#each leyenda as cfg (cfg.nombre)}
    <div class="flex items-center gap-2 px-3 py-1.5 rounded-2xl bg-hotel-surface border border-hotel-border shadow-sm">
      <div class="w-3 h-3 rounded-full shadow-inner" style="background: {cfg.color}"></div>
      <span class="text-[10px] font-bold text-hotel-text-secondary uppercase tracking-tight">{cfg.nombre}</span>
    </div>
  {/each}
</div>
