"""Validación de imágenes subidas para habitaciones (P2-5)."""

from pathlib import Path

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_IMAGEN_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGEN_DIMENSION = 6000

# MIME declarado -> formato real esperado por Pillow + extensiones admitidas.
FORMATOS_PERMITIDOS = {
    'image/jpeg': ('JPEG', {'.jpg', '.jpeg'}),
    'image/png': ('PNG', {'.png'}),
    'image/webp': ('WEBP', {'.webp'}),
}


def validar_imagen_habitacion(archivo):
    """Valida tamaño, MIME declarado, extensión y contenido real de la imagen.

    Se apoya en Pillow para no confiar únicamente en el ``Content-Type`` que
    envía el cliente. Deja el puntero del archivo al inicio para que Django
    pueda guardarlo después.
    """
    if not archivo:
        return

    tamano = getattr(archivo, 'size', 0) or 0
    if tamano > MAX_IMAGEN_BYTES:
        raise ValidationError(
            'La imagen supera el tamaño máximo permitido de 5 MB.'
        )

    content_type = (getattr(archivo, 'content_type', '') or '').strip().lower()
    if content_type not in FORMATOS_PERMITIDOS:
        raise ValidationError(
            'Formato no permitido. Usa una imagen JPG, PNG o WebP.'
        )

    formato_esperado, extensiones = FORMATOS_PERMITIDOS[content_type]
    extension = Path(getattr(archivo, 'name', '') or '').suffix.lower()
    if extension not in extensiones:
        raise ValidationError(
            'La extensión del archivo no coincide con el formato declarado '
            '(JPG, PNG o WebP).'
        )

    try:
        if hasattr(archivo, 'seek'):
            archivo.seek(0)
        with Image.open(archivo) as imagen:
            formato_real = (imagen.format or '').upper()
            ancho, alto = imagen.size
            imagen.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError('El archivo no es una imagen válida.')
    finally:
        if hasattr(archivo, 'seek'):
            try:
                archivo.seek(0)
            except (OSError, ValueError):
                pass

    if formato_real != formato_esperado:
        raise ValidationError(
            'El contenido del archivo no coincide con el tipo MIME declarado.'
        )
    if (
        ancho < 1
        or alto < 1
        or ancho > MAX_IMAGEN_DIMENSION
        or alto > MAX_IMAGEN_DIMENSION
    ):
        raise ValidationError(
            f'Las dimensiones de la imagen no pueden superar '
            f'{MAX_IMAGEN_DIMENSION}x{MAX_IMAGEN_DIMENSION} píxeles.'
        )
