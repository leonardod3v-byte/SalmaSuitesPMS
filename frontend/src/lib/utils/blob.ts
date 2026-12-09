/**
 * Utilidades para el ciclo de vida de URLs de objetos (`blob:`).
 *
 * Revocar la URL inmediatamente después de `window.open()` o `a.click()`
 * deja al visor o a la descarga apuntando a un recurso ya liberado
 * (`ERR_FILE_NOT_FOUND` / `net::ERR_FAILED`). Por eso:
 *  - Al abrir un PDF, la URL se mantiene viva mientras la pestaña exista y se
 *    revoca recién cuando esa pestaña se cierra.
 *  - Al descargar, se revoca con un margen amplio para que el navegador
 *    termine de leer el blob (incluido el diálogo "Guardar como").
 */

/** Margen para descargas: cubre el diálogo "Guardar como" y la escritura en disco. */
const RETRASO_REVOCACION_DESCARGA_MS = 5 * 60 * 1000;

/**
 * Abre un blob en una pestaña nueva y gestiona la vida de su URL.
 * Devuelve la ventana abierta o `null` si el navegador bloqueó el popup
 * (en ese caso la URL ya fue liberada).
 */
export function abrirBlobEnPestana(blob: Blob): Window | null {
    if (typeof window === "undefined") return null;

    const url = URL.createObjectURL(blob);
    const ventana = window.open(url, "_blank");

    if (!ventana) {
        URL.revokeObjectURL(url);
        return null;
    }

    mantenerUrlHastaCerrarVentana(ventana, url);
    return ventana;
}

/**
 * Mantiene viva la URL del blob hasta que la pestaña que lo muestra se cierre.
 *
 * Se usa sondeo de `closed` en lugar de `pagehide`/`beforeunload` porque esos
 * eventos también se disparan sobre el `about:blank` inicial cuando el popup
 * navega a la URL `blob:`, lo que revocaría la URL antes de tiempo.
 */
function mantenerUrlHastaCerrarVentana(ventana: Window, url: string): void {
    const intervalo = setInterval(() => {
        if (!ventana.closed) return;

        clearInterval(intervalo);

        // Margen extra: al cerrar la pestaña el navegador todavía puede estar
        // terminando de procesar una impresión o una descarga en curso.
        setTimeout(() => URL.revokeObjectURL(url), 2000);
    }, 1000);
}

/**
 * Descarga un blob mediante un enlace temporal y revoca su URL con retraso,
 * una vez que el navegador ya tuvo tiempo de leerlo.
 */
export function descargarBlob(blob: Blob, nombreArchivo: string): void {
    if (typeof document === "undefined") return;

    const url = URL.createObjectURL(blob);
    const enlace = document.createElement("a");

    enlace.href = url;
    enlace.download = nombreArchivo;
    enlace.rel = "noopener";
    enlace.style.display = "none";

    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();

    // No revocar de inmediato: algunos navegadores aún no terminaron de leer
    // el blob cuando el clic retorna (la descarga es asíncrona).
    setTimeout(() => URL.revokeObjectURL(url), RETRASO_REVOCACION_DESCARGA_MS);
}
