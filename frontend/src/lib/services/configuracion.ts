import { apiFetch } from './api';
import type { ConfiguracionGeneral } from '$lib/types/configuracion';

export function saveConfiguracion(data: ConfiguracionGeneral): Promise<{ message: string }> {
    return apiFetch<{ message: string }>('/configuracion/configuracion-general/', {
        method: 'POST',
        body: JSON.stringify(data),
    });
}
