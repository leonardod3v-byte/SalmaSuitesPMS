import { apiFetch } from './api';
import type {
    ResumenDiario,
    IngresoPeriodo,
    EstadoCuentaEmpresas,
} from '$lib/types/reporte';

export function fetchDiario(fecha: string): Promise<ResumenDiario> {
    return apiFetch<ResumenDiario>(`/reportes/diario/?fecha=${fecha}`);
}

export function fetchIngresos(inicio: string, fin: string, metodo?: string): Promise<IngresoPeriodo[]> {
    let url = `/reportes/ingresos/?inicio=${inicio}&fin=${fin}`;
    if (metodo) url += `&metodo=${metodo}`;
    return apiFetch<IngresoPeriodo[]>(url);
}

export function confirmarCierre(fecha: string): Promise<any> {
    return apiFetch('/bitacora/cierres/', {
        method: 'POST',
        body: JSON.stringify({ fecha }),
    });
}

export function reabrirCaja(fecha: string, motivo: string): Promise<any> {
    return apiFetch(`/bitacora/cierres/${encodeURIComponent(fecha)}/reabrir/`, {
        method: 'POST',
        body: JSON.stringify({ motivo }),
    });
}

export function fetchEstadoCuentaEmpresas(opciones: {
    soloConSaldo?: boolean;
    idEmpresa?: number;
} = {}): Promise<EstadoCuentaEmpresas> {
    const params = new URLSearchParams();
    if (opciones.soloConSaldo !== undefined) {
        params.set('solo_con_saldo', opciones.soloConSaldo ? '1' : '0');
    }
    if (opciones.idEmpresa !== undefined) {
        params.set('id_empresa', String(opciones.idEmpresa));
    }
    const query = params.toString();
    return apiFetch<EstadoCuentaEmpresas>(
        `/reportes/estado-cuenta-empresas/${query ? `?${query}` : ''}`
    );
}