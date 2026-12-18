<script lang="ts">
  import '../app.css';
  import { onMount } from 'svelte';
  import { page as pageStore } from '$app/stores';
  import { goto, afterNavigate } from '$app/navigation';
  import Sidebar from '$components/ui/Sidebar.svelte';
  import Header from '$components/ui/Header.svelte';
  import Toast from '$components/ui/Toast.svelte';
  import { auth } from '$stores/auth.svelte';

  let { children, data } = $props();

  const PUBLIC_ROUTES = ['/login', '/recuperar'];

  let isPublicPage = $derived(
    PUBLIC_ROUTES.some(r => $pageStore.url.pathname.startsWith(r))
  );

  function redirigirAlLogin() {
    if (typeof window !== 'undefined') {
      const pathname = $pageStore.url.pathname;

      const destino = pathname === '/' ? '/dashboard' : pathname;
      sessionStorage.setItem('redirect_to', destino);
    }
    goto('/login', { replaceState: true });
  }

  async function sincronizarSesion() {
    // La sesión ya viene resuelta desde +layout.server.ts (cookie HttpOnly →
    // /auth/profile). Se reutiliza data.user y no se repite la petición.
    if (data?.user) {
      if (!auth.user || auth.user.id !== data.user.id) {
        auth.init(data.user);
      }
      return;
    }

    if (isPublicPage) {
      if (!auth.user) auth.init(null);
      return;
    }

    // En rutas privadas sin data.user (ej. recarga F5 con cookie válida
    // pero SSR falló o no hubo token en la petición servidor), intentamos
    // rehidratar la sesión llamando a /auth/profile desde el cliente antes
    // de redirigir al login.
    if (!auth.user) {
      await auth.hydrate();
      if (!auth.user) {
        auth.init(null);
        redirigirAlLogin();
      }
    }
  }

  onMount(sincronizarSesion);

  afterNavigate(sincronizarSesion);
</script>

<Toast />

{#if isPublicPage}
  <main class="min-h-screen bg-hotel-bg">
    {@render children()}
  </main>
{:else}
  <div class="flex min-h-screen bg-hotel-bg text-hotel-text-primary overflow-hidden">
    <div class="z-50 shrink-0">
      <Sidebar />
    </div>

    <div class="flex-1 flex flex-col min-w-0 relative">
      <div class="lg:ml-18 transition-all duration-300 z-40">
        <Header />
      </div>

      <main class="flex-1 min-w-0 overflow-y-auto overflow-x-hidden">
        <div class="p-3 sm:p-4 lg:p-6 lg:ml-18 mt-12 lg:mt-2 transition-all duration-300">
          <div class="max-w-full mx-auto">
            {@render children()}
          </div>
        </div>
      </main>
    </div>
  </div>
{/if}
