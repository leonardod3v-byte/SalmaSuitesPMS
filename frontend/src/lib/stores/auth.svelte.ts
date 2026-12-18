import { apiFetch, setAuthToken, getAuthToken } from '$lib/services/api';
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
            const profile = await apiFetch<User & { token?: string }>('/auth/profile/');
            if (profile.token) {
                setAuthToken(profile.token);
            }
            // Eliminar token del objeto user antes de guardarlo
            const { token, ...userData } = profile;
            user = userData as User;
        } catch {
            user = null;
            setAuthToken(null);
        } finally {
            loading = false;
        }
    },

    async login(username: string, password: string): Promise<User> {
        loading = true;
        try {
            const data = await apiFetch<{ user: User; token: string }>('/auth/login/', {
                method: 'POST',
                body: JSON.stringify({ username, password }),
            });

            user = data.user;
            setAuthToken(data.token);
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
        setAuthToken(null);

        await invalidateAll();
        await goto('/login', { replaceState: true });
    },

    get user() { return user; },
    get loading() { return loading; },
    get isAuthenticated() { return !!user; },
    get isAdmin() { return user?.role === 'admin'; },
    get token() { return getAuthToken(); },
};
