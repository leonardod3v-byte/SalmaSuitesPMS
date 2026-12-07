import { type Handle, redirect } from '@sveltejs/kit';
import { dev } from '$app/environment';

const PUBLIC_ROUTES = ['/login', '/recuperar'];

export const handle: Handle = async ({ event, resolve }) => {
    const response = await resolve(event);

    // Los assets de SvelteKit en /_app/immutable/ llevan un hash en el nombre:
    // se pueden cachear de forma indefinida. El resto (HTML, datos y API) no.
    if (!dev && event.url.pathname.startsWith('/_app/immutable/')) {
        response.headers.set('Cache-Control', 'public, max-age=31536000, immutable');
        return response;
    }

    response.headers.set('Cache-Control', 'no-store, must-revalidate, max-age=0');
    response.headers.set('Pragma', 'no-cache');
    response.headers.set('Expires', '0');

    return response;
};
