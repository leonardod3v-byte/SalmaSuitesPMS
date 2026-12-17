const MEDIA_BASE = (import.meta.env.VITE_MEDIA_URL ?? 'http://localhost:8000').replace(/\/+$/, '');

/**
 * Resuelve URLs de media.
 * - Las URLs absolutas (S3/Supabase Storage, data:, blob:) se devuelven tal cual.
 * - Las rutas relativas locales (/media/...) se prefijan con VITE_MEDIA_URL.
 */
export function resolverMediaUrl(url: string | null | undefined): string | null {
    if (!url) return null;
    if (/^(https?:)?\/\//i.test(url) || url.startsWith('data:') || url.startsWith('blob:')) {
        return url;
    }
    return `${MEDIA_BASE}${url.startsWith('/') ? url : `/${url}`}`;
}
