[1mdiff --git a/frontend/src/lib/components/habitaciones/RoomForm.svelte b/frontend/src/lib/components/habitaciones/RoomForm.svelte[m
[1mindex a33d569..e2e13ca 100644[m
[1m--- a/frontend/src/lib/components/habitaciones/RoomForm.svelte[m
[1m+++ b/frontend/src/lib/components/habitaciones/RoomForm.svelte[m
[36m@@ -5,6 +5,7 @@[m
     import InputHotel from '$components/ui/Input.svelte';[m
     import Select from '$components/ui/Select.svelte';[m
     import Button from '$components/ui/Button.svelte';[m
[32m+[m[32m    import { getCsrfToken } from '$lib/services/api';[m
     import { fetchHabitacion } from '$lib/services/habitaciones';[m
     import type { Habitacion } from '$lib/types/habitacion';[m
 [m
[36m@@ -111,10 +112,10 @@[m
             const url = id ? `/habitaciones/${id}/` : '/habitaciones/';[m
             const method = id ? 'PATCH' : 'POST';[m
 [m
[31m-            const token = typeof window !== 'undefined' ? localStorage.getItem('auth_token') : null;[m
[32m+[m[32m            const csrfToken = getCsrfToken();[m
             const res = await fetch(`${import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api'}${url}`, {[m
                 method,[m
[31m-                headers: token ? { 'Authorization': `Token ${token}` } : {},[m
[32m+[m[32m                headers: csrfToken ? { 'X-CSRFToken': csrfToken } : {},[m
                 body: formData,[m
                 credentials: 'include',[m
             });[m
[1mdiff --git a/frontend/src/lib/components/reportes/CierreCaja.svelte b/frontend/src/lib/components/reportes/CierreCaja.svelte[m
[1mindex 8598858..2c09c6a 100644[m
[1m--- a/frontend/src/lib/components/reportes/CierreCaja.svelte[m
[1m+++ b/frontend/src/lib/components/reportes/CierreCaja.svelte[m
[36m@@ -44,10 +44,9 @@[m
     async function abrirPDF() {[m
         try {[m
             const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';[m
[31m-            const token = localStorage.getItem('auth_token');[m
 [m
             const res = await fetch(`${apiUrl}/reportes/cierre-caja-pdf/?fecha=${fecha}`, {[m
[31m-                headers: { 'Authorization': `Token ${token}` }[m
[32m+[m[32m                credentials: 'include'[m
             });[m
 [m
             if (!res.ok) throw new Error('Error al generar el PDF');[m
[1mdiff --git a/frontend/src/routes/reservaciones/+page.svelte b/frontend/src/routes/reservaciones/+page.svelte[m
[1mindex da9e8db..14246dc 100644[m
[1m--- a/frontend/src/routes/reservaciones/+page.svelte[m
[1m+++ b/frontend/src/routes/reservaciones/+page.svelte[m
[36m@@ -96,13 +96,10 @@[m
     async function descargarRegistroSemanal() {[m
         try {[m
             const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';[m
[31m-            const token = localStorage.getItem('auth_token');[m
             const fecha = semanaInicio.toISOString().split('T')[0];[m
 [m
             const res = await fetch(`${apiUrl}/reportes/registro-reservaciones/?fecha=${fecha}`, {[m
[31m-                headers: {[m
[31m-                    'Authorization': `Token ${token}`[m
[31m-                }[m
[32m+[m[32m                credentials: 'include'[m
             });[m
 [m
             if (!res.ok) {[m
[1mdiff --git a/frontend/src/routes/reservaciones/[id]/+page.svelte b/frontend/src/routes/reservaciones/[id]/+page.svelte[m
[1mindex a0b1a17..28af9ac 100644[m
[1m--- a/frontend/src/routes/reservaciones/[id]/+page.svelte[m
[1m+++ b/frontend/src/routes/reservaciones/[id]/+page.svelte[m
[36m@@ -92,10 +92,9 @@[m
         if (!reservacion) return;[m
         try {[m
             const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api';[m
[31m-            const token = localStorage.getItem('auth_token');[m
 [m
             const res = await fetch(`${apiUrl}/reportes/hoja-huesped/${reservacion.id}/`, {[m
[31m-                headers: { 'Authorization': `Token ${token}` }[m
[32m+[m[32m                credentials: 'include'[m
             });[m
 [m
             if (!res.ok) throw new Error('Error al generar la hoja');[m
