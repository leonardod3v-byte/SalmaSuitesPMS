const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS', 'TRACE']);

// Token de autenticación en memoria (no en localStorage) para adjuntar
// Authorization: Token en peticiones y evitar depender solo de cookies cross-site.
let authToken: string | null = null;

export function setAuthToken(token: string | null): void {
    authToken = token;
}

export function getAuthToken(): string | null {
    return authToken;
}

/**
 * El backend expone un token CSRF en la cookie `csrftoken` (no HttpOnly).
 * El patrón double-submit exige enviarlo de vuelta en `X-CSRFToken` para
 * peticiones mutables autenticadas por cookie.
 */
export function getCsrfToken(): string | null {
    if (typeof document === 'undefined') return null;

    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : null;
}

/**
 * Genera una clave para el header `Idempotency-Key` (P0-6). Se reutiliza en
 * los reintentos de una misma operación de pago; el backend devuelve el pago
 * original en lugar de duplicarlo.
 */
export function nuevoIdempotencyKey(): string {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        return crypto.randomUUID();
    }
    return `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export async function apiFetch<T = unknown>(
    path: string,
    options: {
        method?: string;
        headers?: Record<string, string>;
        body?: BodyInit | null;
    } = {}
): Promise<T> {
    const url = `${API_URL}${path}`;
    const method = (options.method ?? 'GET').toUpperCase();

    const headers: Record<string, string> = {};

    if (!(options.body instanceof FormData)) {
        headers['Content-Type'] = 'application/json';
    }

    // Adjuntar Authorization: Token si está disponible (evita CSRF en backend
    // cuando la autenticación viene por header en lugar de cookie).
    if (authToken) {
        headers['Authorization'] = `Token ${authToken}`;
    }

    if (!SAFE_METHODS.has(method)) {
        const csrfToken = getCsrfToken();
        if (csrfToken) {
            headers['X-CSRFToken'] = csrfToken;
        }
    }

    if (options.headers) {
        Object.assign(headers, options.headers);
    }

    const config: RequestInit = {
        method,
        headers,
        // La sesión vive en una cookie HttpOnly; nunca se lee desde JS.
        credentials: 'include',
        body: options.body ?? undefined,
    };

    const res = await fetch(url, config);

    if (res.status === 401) {
        const error = await res.json().catch(() => ({}));
        const msg = error.detail || 'Tu sesión expiró. Inicia sesión de nuevo.';
        throw new Error(msg);
    }

    if (!res.ok) {
        const error = await res.json().catch(() => ({ detail: 'Error desconocido' }));

        let message = 'Error en la petición';
        if (typeof error.detail === 'string') {
            message = error.detail;
        } else if (typeof error.error === 'string') {
            message = error.error;
        } else if (error.non_field_errors && Array.isArray(error.non_field_errors)) {
            message = error.non_field_errors[0];
        } else if (Array.isArray(error)) {
            message = error[0];
        } else if (typeof error === 'object') {
            const firstKey = Object.keys(error)[0];
            if (firstKey && Array.isArray(error[firstKey])) {
                message = `${error[firstKey][0]}`;
            }
        }

        throw new Error(message);
    }

    if (res.status === 204) return undefined as T;
    return res.json();
}
