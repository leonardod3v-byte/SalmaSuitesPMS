import { apiFetch } from '$lib/services/api';
import { goto, invalidateAll } from '$app/navigation';

export interface User {
    id: number;
    username: string;
    email: string;
    role: 'admin' | 'recepcionista';
    nombre_completo: string;
}

let user = $state<User | null>(null);
let loading = $state<boolean>(true);

export const auth = {
    init(serverUser: User | null) {
        user = serverUser;
        loading = false;
    },

    async hydrate(): Promise<void> {
        if (user) return;

        try {
            const profile = await apiFetch<User>('/auth/profile/');
            user = profile;
        } catch {
            user = null;
        } finally {
            loading = false;
        }
    },

    async login(username: string, password: string): Promise<User> {
        loading = true;
        try {
            // El backend deja la sesión en una cookie HttpOnly; el token
            // nunca viaja en el JSON ni se guarda en localStorage.
            const data = await apiFetch<{ user: User }>('/auth/login/', {
                method: 'POST',
                body: JSON.stringify({ username, password }),
            });

            user = data.user;
            return data.user;
        } finally {
            loading = false;
        }
    },

    async logout() {
        try {
            await apiFetch('/auth/logout/', { method: 'POST' });
        } catch {
        }

        user = null;

        await invalidateAll();
        await goto('/login', { replaceState: true });
    },

    get user() { return user; },
    get loading() { return loading; },
    get isAuthenticated() { return !!user; },
    get isAdmin() { return user?.role === 'admin'; },
};
